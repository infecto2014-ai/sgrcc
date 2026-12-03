"""Local landing server and SMTP inquiry endpoint; Python standard library only."""

import argparse
from collections import OrderedDict
from email.message import EmailMessage
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import smtplib
import ssl
import threading
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
RECIPIENT = "sgrcc@bk.ru"
MAX_BODY = 16 * 1024
DEFAULT_ORIGIN = "http://127.0.0.1:4173"


def load_config(path=ROOT / ".env"):
    config = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            config[key.strip()] = value
    config.update(os.environ)
    return config


class RateLimiter:
    # shortcut: process-local limit; use a shared limit before running multiple workers.
    def __init__(self, limit=5, window=600, capacity=1024):
        self.limit, self.window, self.capacity = limit, window, capacity
        self.entries = OrderedDict()
        self.lock = threading.Lock()

    def allow(self, address):
        now = time.monotonic()
        with self.lock:
            while self.entries and next(iter(self.entries.values()))[0] <= now - self.window:
                self.entries.popitem(last=False)
            start, count = self.entries.get(address, (now, 0))
            if count >= self.limit:
                return False
            if address not in self.entries and len(self.entries) >= self.capacity:
                return False
            self.entries[address] = (start, count + 1)
            return True


def origin_allowed(origin, expected, remote_address):
    if not origin:
        return False
    expected = expected.rstrip("/")
    if origin == expected:
        return True
    try:
        actual, configured = urlsplit(origin), urlsplit(expected)
        loopback_names = {"localhost", "127.0.0.1", "::1"}
        return (
            ipaddress.ip_address(remote_address).is_loopback
            and actual.scheme == configured.scheme == "http"
            and actual.hostname in loopback_names
            and configured.hostname in loopback_names
            and actual.port == configured.port
            and not any((actual.username, actual.password, actual.path, actual.query, actual.fragment))
        )
    except ValueError:
        return False


def process_inquiry(data, config):
    if not isinstance(data, dict):
        return 400, "Проверьте данные формы."
    name, phone, description = (data.get(key) for key in ("name", "phone", "description"))
    if not all(isinstance(value, str) for value in (name, phone, description)):
        return 400, "Заполните имя, телефон и описание задачи."
    name, phone, description = name.strip(), phone.strip(), description.strip()
    if not 2 <= len(name) <= 80 or any(ord(char) < 32 for char in name):
        return 400, "Укажите имя длиной от 2 до 80 символов."
    if not re.fullmatch(r"\+?[0-9 ()\-.]+", phone) or not 10 <= len(re.sub(r"\D", "", phone)) <= 15:
        return 400, "Укажите телефон, содержащий от 10 до 15 цифр."
    if not 10 <= len(description) <= 3000:
        return 400, "Опишите задачу: от 10 до 3000 символов."
    if data.get("consent") is not True:
        return 400, "Подтвердите согласие на обработку персональных данных."
    if data.get("website", "") != "":
        return 400, "Не удалось отправить форму. Позвоните эксперту."

    user, password = config.get("SMTP_USER", ""), config.get("SMTP_PASSWORD", "")
    sender = config.get("SMTP_FROM") or user
    try:
        port = int(config.get("SMTP_PORT", "465"))
    except (ValueError, TypeError):
        port = 0
    if not user or not password or port != 465:
        return 503, "Отправка заявок пока не настроена. Позвоните эксперту или напишите на sgrcc@bk.ru."
    message = EmailMessage()
    accepted = False
    try:
        message["From"], message["To"] = sender, RECIPIENT
        message["Subject"] = "Заявка на строительную экспертизу"
        message.set_content(
            f"Имя: {name}\nТелефон: {phone}\n\nЗадача:\n{description}\n\n"
            "Согласие на обработку персональных данных: получено в форме.\n"
        )
        with smtplib.SMTP_SSL(
            config.get("SMTP_HOST") or "smtp.mail.ru", port,
            timeout=15, context=ssl.create_default_context(),
        ) as smtp:
            smtp.login(user, password)
            refused = smtp.send_message(message, from_addr=sender, to_addrs=[RECIPIENT])
            if refused:
                return 502, "Почтовый сервер не принял заявку. Попробуйте позже или позвоните эксперту."
            accepted = True
    except (OSError, smtplib.SMTPException, ValueError):
        # A failed QUIT must not invite a duplicate after SMTP accepted the message.
        if not accepted:
            return 502, "Не удалось отправить заявку. Попробуйте позже или позвоните эксперту."
    return 200, "Заявка отправлена эксперту. Он свяжется с вами по указанному телефону."


class Handler(SimpleHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, format, *args):
        # URLs and form data must not enter access/error logs.
        pass

    def list_directory(self, path):
        self.send_error(404)
        return None

    def respond(self, status, message):
        body = json.dumps({"ok": status == 200, "message": message}, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        if status == 429:
            self.send_header("Retry-After", "600")
        self.end_headers()
        self.close_connection = True
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/api/inquiries":
            return self.respond(404, "Адрес отправки не найден.")
        expected = self.server.config.get("SITE_ORIGIN") or DEFAULT_ORIGIN
        if not origin_allowed(self.headers.get("Origin"), expected, self.client_address[0]):
            return self.respond(403, "Отправьте заявку через форму на сайте.")
        if not self.server.limiter.allow(self.client_address[0]):
            return self.respond(429, "Слишком много попыток. Попробуйте через 10 минут или позвоните эксперту.")
        if self.headers.get_content_type() != "application/json":
            return self.respond(415, "Форма должна быть отправлена в формате JSON.")
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not lengths[0].isdigit():
            return self.respond(400, "Не удалось прочитать данные формы.")
        if len(lengths[0]) > 5:
            return self.respond(413, "Данные формы слишком большие.")
        length = int(lengths[0])
        if length > MAX_BODY:
            return self.respond(413, "Данные формы слишком большие.")
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                return self.respond(400, "Данные формы получены не полностью.")
            data = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            return self.respond(400, "Не удалось прочитать данные формы.")
        except TimeoutError:
            return self.respond(408, "Время отправки истекло. Попробуйте ещё раз.")
        return self.respond(*process_inquiry(data, self.server.config))


def make_server(host="127.0.0.1", port=4173, config=None):
    server = ThreadingHTTPServer((host, port), partial(Handler, directory=str(ROOT / "dist")))
    server.config = load_config() if config is None else config
    server.limiter = RateLimiter()
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=4173)
    args = parser.parse_args()
    with make_server(port=args.port) as server:
        print(f"Local site: http://127.0.0.1:{args.port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

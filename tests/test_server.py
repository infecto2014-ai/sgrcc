import http.client
import json
from pathlib import Path
import smtplib
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server

VALID = {"name": "Анна", "phone": "+7 (900) 000-00-00", "description": "Нужна приёмка квартиры", "consent": True, "website": ""}
CONFIG = {"SMTP_USER": "sender@example.test", "SMTP_PASSWORD": "test-only-password"}


class InquiryTests(unittest.TestCase):
    def setUp(self):
        self.patch = patch("server.smtplib.SMTP_SSL")
        self.smtp_class = self.patch.start()
        self.addCleanup(self.patch.stop)
        self.smtp = self.smtp_class.return_value.__enter__.return_value
        self.smtp.send_message.return_value = {}

    def test_validation_rejects_bad_fields_without_smtp(self):
        for field, value in [
            ("name", "А"), ("name", "А" * 81), ("name", "Анна\nК"),
            ("phone", "123"), ("phone", "+79000000000<script>"),
            ("phone", "1" * 16), ("description", "коротко"),
            ("description", "а" * 3001), ("consent", 1),
            ("consent", "true"), ("website", "spam.example"),
        ]:
            with self.subTest(field=field, value=value[:20] if isinstance(value, str) else value):
                self.assertEqual(server.process_inquiry({**VALID, field: value}, CONFIG)[0], 400)
        self.assertEqual(server.process_inquiry([], CONFIG)[0], 400)
        self.assertEqual(server.process_inquiry({**VALID, "phone": None}, CONFIG)[0], 400)
        self.smtp_class.assert_not_called()

    def test_missing_config_is_503(self):
        for config in ({}, {"SMTP_USER": "sender@example.test"}, {**CONFIG, "SMTP_PORT": "587"}):
            self.assertEqual(server.process_inquiry(VALID, config)[0], 503)
        self.smtp_class.assert_not_called()

    def test_success_only_after_smtp_acceptance(self):
        self.assertEqual(server.process_inquiry(VALID, CONFIG)[0], 200)
        self.smtp_class.assert_called_once()
        self.assertEqual(self.smtp_class.call_args.args, ("smtp.mail.ru", 465))
        self.smtp.login.assert_called_once_with(CONFIG["SMTP_USER"], CONFIG["SMTP_PASSWORD"])
        args, kwargs = self.smtp.send_message.call_args
        self.assertEqual(kwargs["to_addrs"], ["sgrcc@bk.ru"])
        self.assertEqual(args[0]["To"], "sgrcc@bk.ru")
        self.assertIn(VALID["phone"], args[0].get_content())

    def test_smtp_failure_is_502(self):
        self.smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"refused")
        self.assertEqual(server.process_inquiry(VALID, CONFIG)[0], 502)
        self.smtp.send_message.assert_not_called()

    def test_refused_recipient_is_502(self):
        self.smtp.send_message.return_value = {server.RECIPIENT: (550, b"refused")}
        self.assertEqual(server.process_inquiry(VALID, CONFIG)[0], 502)

    def test_quit_failure_after_acceptance_is_still_success(self):
        self.smtp_class.return_value.__exit__.side_effect = smtplib.SMTPResponseException(500, b"QUIT failed")
        self.assertEqual(server.process_inquiry(VALID, CONFIG)[0], 200)
        self.smtp.send_message.assert_called_once()

    def test_origin_local_alternate_only_locally(self):
        self.assertTrue(server.origin_allowed("http://localhost:4173", server.DEFAULT_ORIGIN, "127.0.0.1"))
        self.assertFalse(server.origin_allowed("http://localhost:4173", server.DEFAULT_ORIGIN, "192.0.2.1"))
        for origin in (None, "null", "https://evil.example", "http://localhost:4174", "http://localhost:4173/evil"):
            self.assertFalse(server.origin_allowed(origin, server.DEFAULT_ORIGIN, "127.0.0.1"))

    def test_rate_limit_has_bounded_memory_and_expires(self):
        limiter = server.RateLimiter(limit=2, window=10, capacity=2)
        with patch("server.time.monotonic", return_value=0):
            self.assertTrue(limiter.allow("a"))
            self.assertTrue(limiter.allow("a"))
            self.assertFalse(limiter.allow("a"))
            self.assertTrue(limiter.allow("b"))
            self.assertFalse(limiter.allow("c"))
            self.assertEqual(len(limiter.entries), 2)
        with patch("server.time.monotonic", return_value=11):
            self.assertTrue(limiter.allow("c"))
            self.assertEqual(len(limiter.entries), 1)

    def test_dotenv_and_environment_precedence(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict("server.os.environ", {"SMTP_USER": "env@example.test"}, clear=True):
            path = Path(temporary) / ".env"
            path.write_text('# example\nSMTP_USER=file@example.test\nSMTP_PASSWORD="test-only"\n', encoding="utf-8")
            config = server.load_config(path)
            self.assertEqual(config["SMTP_USER"], "env@example.test")
            self.assertEqual(config["SMTP_PASSWORD"], "test-only")


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.server = server.make_server(port=0, config={})
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.smtp_patch = patch("server.smtplib.SMTP_SSL")
        self.smtp_class = self.smtp_patch.start()
        self.addCleanup(self.smtp_patch.stop)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, body=None, headers=None, path="/api/inquiries"):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request("POST", path, body if body is not None else json.dumps(VALID), headers or {
                "Origin": server.DEFAULT_ORIGIN, "Content-Type": "application/json",
            })
            response = connection.getresponse()
            data = json.loads(response.read())
            self.assertEqual(set(data), {"ok", "message"})
            self.assertIs(data["ok"], response.status == 200)
            return response.status
        finally:
            connection.close()

    def test_valid_request_without_config_is_503_and_never_sends(self):
        self.assertEqual(self.request(), 503)
        self.smtp_class.assert_not_called()

    def test_http_errors_always_json(self):
        self.assertEqual(self.request(path="/other"), 404)
        self.assertEqual(self.request(headers={"Content-Type": "application/json"}), 403)
        self.assertEqual(self.request(headers={"Origin": server.DEFAULT_ORIGIN, "Content-Type": "text/plain"}), 415)
        self.assertEqual(self.request(body="{"), 400)
        self.assertEqual(self.request(body="x" * (server.MAX_BODY + 1)), 413)
        self.smtp_class.assert_not_called()

    def test_static_root_does_not_expose_config(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request("GET", "/.env.example")
            response = connection.getresponse()
            self.assertEqual(response.status, 404)
            response.read()
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()

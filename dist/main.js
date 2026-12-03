document.documentElement.classList.add('js');
const toggle = document.querySelector('.menu-toggle');
const navigation = document.querySelector('#navigation');
toggle.hidden = false;
function closeMenu() {
  toggle.setAttribute('aria-expanded', 'false');
  navigation.classList.remove('is-open');
}
toggle.addEventListener('click', () => {
  const isOpen = toggle.getAttribute('aria-expanded') !== 'true';
  toggle.setAttribute('aria-expanded', String(isOpen));
  navigation.classList.toggle('is-open', isOpen);
});
navigation.addEventListener('click', (event) => {
  if (event.target.closest('a')) closeMenu();
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && toggle.getAttribute('aria-expanded') === 'true') {
    closeMenu();
    toggle.focus();
  }
});
matchMedia('(max-width: 1000px)').addEventListener('change', closeMenu);
document.querySelector('#year').textContent = new Date().getFullYear();

const qualifications = document.querySelector('.qualification-disclosure');
function revealQualifications() {
  if (location.hash === '#qualifications') qualifications.open = true;
}
document.querySelectorAll('a[href="#qualifications"]').forEach(link => {
  link.addEventListener('click', () => { qualifications.open = true; });
});
addEventListener('hashchange', revealQualifications);
revealQualifications();

const form = document.querySelector('#inquiry-form');
const submit = form.querySelector('button[type="submit"]');
const fields = form.querySelector('fieldset');
const status = document.querySelector('#form-status');
const phone = form.elements.phone;
const emailDelivery = form.dataset.delivery === 'email';
submit.hidden = false;
if (emailDelivery) submit.textContent = 'Открыть письмо';
phone.addEventListener('input', () => phone.setCustomValidity(''));
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (fields.disabled) return;
  const phoneValue = phone.value.trim();
  const digits = phoneValue.replace(/\D/g, '');
  if (!/^\+?[0-9 ()\-.]+$/.test(phoneValue) || digits.length < 10 || digits.length > 15) {
    phone.setCustomValidity('Укажите телефон, содержащий от 10 до 15 цифр.');
    phone.reportValidity();
    return;
  }
  const data = Object.fromEntries(new FormData(form));
  data.consent = form.elements.consent.checked;
  if (emailDelivery) {
    if (data.website) return;
    const body = `Имя: ${data.name}\nТелефон: ${data.phone}\n\nЗадача:\n${data.description}\n\nСогласие на обработку данных для ответа: предоставлено.`;
    const email = `mailto:sgrcc@bk.ru?subject=${encodeURIComponent('Заявка на строительную экспертизу')}&body=${encodeURIComponent(body)}`;
    status.replaceChildren(document.createTextNode('Проверьте письмо в почтовой программе и нажмите «Отправить». Если окно не открылось, '));
    const link = document.createElement('a');
    link.href = email;
    link.textContent = 'откройте письмо по ссылке';
    status.append(link, document.createTextNode(' или позвоните эксперту.'));
    status.focus({ preventScroll: true });
    location.href = email;
    return;
  }
  fields.disabled = true;
  form.setAttribute('aria-busy', 'true');
  submit.textContent = 'Отправляем…';
  status.textContent = '';
  status.className = 'form-status';
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 25000);
  try {
    const response = await fetch(form.action, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
      signal: controller.signal,
    });
    let result;
    try { result = await response.json(); } catch { throw new Error('Не удалось отправить заявку. Позвоните эксперту или напишите на sgrcc@bk.ru.'); }
    if (!response.ok || result.ok !== true) throw new Error(result.message || 'Не удалось отправить заявку. Попробуйте позже.');
    status.textContent = result.message;
    status.classList.add('is-success');
    form.reset();
  } catch (error) {
    status.textContent = error.name === 'AbortError'
      ? 'Ответ задерживается. Чтобы уточнить получение заявки, позвоните эксперту.'
      : error instanceof TypeError
        ? 'Нет связи с сервером. Проверьте подключение или позвоните эксперту.'
        : error.message;
    status.classList.add('is-error');
  } finally {
    clearTimeout(timeout);
    fields.disabled = false;
    form.removeAttribute('aria-busy');
    submit.innerHTML = 'Отправить заявку <span aria-hidden="true">↗</span>';
    status.focus({ preventScroll: true });
  }
});

document.querySelector('.consent a').addEventListener('click', () => {
  document.querySelector('#data-details').open = true;
});

const dialog = document.querySelector('#image-dialog');
const dialogImage = document.querySelector('#dialog-image');
document.querySelectorAll('[data-gallery]').forEach((link) => {
  link.addEventListener('click', (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || !dialog.showModal) return;
    event.preventDefault();
    const title = link.dataset.gallery;
    document.querySelector('#image-dialog-title').textContent = title;
    dialogImage.src = link.href;
    dialogImage.alt = title;
    document.querySelector('#dialog-original').href = link.href;
    dialog.showModal();
    document.body.classList.add('dialog-open');
  });
});
dialog.querySelector('.dialog-close').addEventListener('click', () => dialog.close());
dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
dialog.addEventListener('close', () => {
  document.body.classList.remove('dialog-open');
  dialogImage.removeAttribute('src');
});

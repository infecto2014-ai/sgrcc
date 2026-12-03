import { cp, mkdir, readFile, writeFile } from 'node:fs/promises';
import assert from 'node:assert/strict';

const source = new URL('../dist/', import.meta.url);
const destination = new URL('../_site/', import.meta.url);
await mkdir(destination, { recursive: true });
await cp(source, destination, { recursive: true });
let html = await readFile(new URL('index.html', destination), 'utf8');
assert(html.includes('action="/api/inquiries"'), 'Expected inquiry form');
html = html.replace('action="/api/inquiries"', 'action="mailto:sgrcc@bk.ru" data-delivery="email"');
html = html.replace('Имя, телефон и несколько слов о задаче.', 'Заполните данные — откроется почтовая программа. Проверьте письмо и отправьте его.');
html = html.replace('Отправить заявку <span aria-hidden="true">↗</span>', 'Открыть письмо <span aria-hidden="true">↗</span>');
html = html.replace('</head>', '  <link rel="canonical" href="https://infecto2014-ai.github.io/sgrcc/">\n</head>');
assert(!html.includes('action="/api/inquiries"'));
assert(html.includes('data-delivery="email"'));
assert(!html.includes('class="header-cta"'));
await writeFile(new URL('index.html', destination), html);
await writeFile(new URL('.nojekyll', destination), '');
console.log('GitHub Pages artifact built in _site/; email composer mode enabled.');

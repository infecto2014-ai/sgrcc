import { readFile, access, stat } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';

const root = fileURLToPath(new URL('../dist/', import.meta.url));
const html = await readFile(path.join(root, 'index.html'), 'utf8');
const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
assert.equal(new Set(ids).size, ids.length, 'Duplicate element ids');
assert.equal((html.match(/<h1\b/g) || []).length, 1, 'Expected exactly one H1');
assert.equal((html.match(/<main\b/g) || []).length, 1, 'Expected exactly one main landmark');
assert.match(html, /<html lang="ru">/, 'Russian document language');
const files = new Set();
for (const [, value] of html.matchAll(/(?:src|href)="([^"]+)"/g)) {
  if (value.startsWith('#')) {
    if (value.length > 1) assert(ids.includes(value.slice(1)), `Missing anchor ${value}`);
  } else if (!/^(?:https?:|tel:|mailto:)/.test(value)) files.add(value);
}
for (const [, value] of html.matchAll(/srcset="([^"]+)"/g)) files.add(value);
for (const file of files) await access(path.join(root, file));
const fonts = await readFile(path.join(root, 'assets/fonts/font-face.css'), 'utf8');
for (const [, value] of fonts.matchAll(/url\(['"]?([^'"()]+)['"]?\)/g)) {
  await access(path.join(root, 'assets/fonts', value));
}
const js = await readFile(path.join(root, 'main.js'), 'utf8');
assert(Buffer.byteLength(js) < 15000, 'JS exceeds agreed budget');
const css = await readFile(path.join(root, 'styles.css'), 'utf8');
assert(css.includes('prefers-reduced-motion'), 'Reduced motion support');
assert(css.includes(':focus-visible'), 'Keyboard focus styling');
const hero = await stat(path.join(root, 'assets/images/architecture.jpg'));
assert(hero.size < 450000, 'Hero image exceeds budget');
console.log(`Passed: ${ids.length} unique ids, ${files.size} local resources, font paths, semantic landmarks, focus/motion rules, JS and image budgets.`);

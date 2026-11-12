/**
 * Every value placed into the dashboard's HTML must be escaped, unless it is markup built in the same file.
 * Model answers, evidence passages and patient records are untrusted text, and text read as HTML can run script.
 * Mark a helper's parameter that receives markup from its callers with ${/* html *\/ name}.
 */

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { htmlInterpolations, classify, markupNames, lineOf } from './html-templates.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const SRC = path.join(ROOT, 'frontend', 'apps', 'dashboard', 'src');

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((d) => (d.isDirectory() ? walk(path.join(dir, d.name)) : d.name.endsWith('.js') ? [path.join(dir, d.name)] : []));
}

export async function run() {
  console.log('  Running html-escaping.test.js...');

  // The scanner itself: data is caught, markup and escaped values are not.
  const sample = "const cellHtml = (v) => `<td>${v}</td>`;\nconst page = `<div>${name}${escapeHtml(x)}${cellHtml(y)}${items.map(i => `<p>${i}</p>`).join('')}</div>`;";
  const names = markupNames(sample);
  const kinds = htmlInterpolations(sample).map((i) => [i.expr.trim(), classify(i.expr, names)]);
  assert.deepStrictEqual(kinds.filter(([, k]) => k === 'data').map(([e]) => e).sort(), ['i', 'name', 'v']);
  assert.ok(kinds.some(([e, k]) => e === 'escapeHtml(x)' && k === 'escaped'));
  assert.ok(kinds.some(([e, k]) => e === 'cellHtml(y)' && k === 'markup'));
  assert.strictEqual(htmlInterpolations('const url = `/api/${id}`;').length, 0, 'templates without tags are not HTML');

  const problems = [];
  let checked = 0;
  for (const file of walk(SRC)) {
    const text = fs.readFileSync(file, 'utf8');
    const fileNames = markupNames(text);
    for (const item of htmlInterpolations(text)) {
      checked += 1;
      if (classify(item.expr, fileNames) === 'data') {
        problems.push(`${path.relative(ROOT, file)}:${lineOf(text, item.start)} \${${item.expr.trim().slice(0, 60)}}`);
      }
    }
  }
  assert.ok(checked > 500, `expected to find the dashboard's templates, found ${checked} interpolations`);
  assert.deepStrictEqual(problems, [], `unescaped values in HTML:\n${problems.join('\n')}`);

  console.log(`  ✔ html-escaping.test.js passed (${checked} interpolations checked)`);
}

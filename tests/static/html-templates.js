/**
 * Finds every ${...} interpolation inside template literals that build HTML, so that text can be checked for
 * escaping. A template builds HTML when its own text contains a tag, or when it sits inside one that does.
 *
 * classify() sorts an interpolation into:
 *   escaped  - already passed through an escaping function
 *   markup   - HTML built elsewhere: a nested template, a string containing a tag, a joined list of templates,
 *              or a function or variable that markupNames() found building HTML in the same file
 *   data     - anything else, which must be escaped
 */

const ESCAPERS = /^(escapeHtml|escapeText|esc|safeUrl|percentOrDash|encodeURIComponent)\(/;
const TAG = /<[a-zA-Z/!]/;
// A template or quoted string that contains a tag.
const BUILDS_HTML = /`[^`]*<[a-zA-Z/!]|'[^'\n]*<[a-zA-Z/!][^'\n]*'|"[^"\n]*<[a-zA-Z/!][^"\n]*"|\.join\(\s*(''|"")\s*\)|\.innerHTML\b/;
const KEYWORDS = new Set(['if', 'for', 'while', 'switch', 'catch', 'return', 'typeof', 'function', 'new']);

function skipString(src, i, quote) {
  for (i += 1; i < src.length; i += 1) {
    if (src[i] === '\\') { i += 1; continue; }
    if (src[i] === quote) return i + 1;
    if (src[i] === '\n') return i + 1;
  }
  return i;
}

function regexAllowedAfter(src, i) {
  let j = i - 1;
  while (j >= 0 && /\s/.test(src[j])) j -= 1;
  if (j < 0) return true;
  if (/[(,=:[!&|?{};+\-*%<>~^]/.test(src[j])) return true;
  const word = src.slice(Math.max(0, j - 6), j + 1);
  return /(return|typeof|case|void|in|of)$/.test(word);
}

function skipRegex(src, i) {
  let inClass = false;
  for (i += 1; i < src.length; i += 1) {
    const ch = src[i];
    if (ch === '\\') { i += 1; continue; }
    if (ch === '\n') return i;
    if (inClass) { if (ch === ']') inClass = false; continue; }
    if (ch === '[') inClass = true;
    else if (ch === '/') {
      i += 1;
      while (i < src.length && /[a-z]/i.test(src[i])) i += 1;
      return i;
    }
  }
  return i;
}

// Reads code from i until the brace that closes the current ${, returning that index.
function readExpression(src, i, found, htmlContext) {
  let depth = 0;
  while (i < src.length) {
    const ch = src[i];
    if (ch === "'" || ch === '"') { i = skipString(src, i, ch); continue; }
    if (ch === '`') { i = readTemplate(src, i, found, htmlContext); continue; }
    if (ch === '/' && src[i + 1] === '/') { while (i < src.length && src[i] !== '\n') i += 1; continue; }
    if (ch === '/' && src[i + 1] === '*') { i = src.indexOf('*/', i + 2) + 2; continue; }
    if (ch === '/' && regexAllowedAfter(src, i)) { i = skipRegex(src, i); continue; }
    if (ch === '{') depth += 1;
    if (ch === '}') {
      if (depth === 0) return i;
      depth -= 1;
    }
    i += 1;
  }
  return i;
}

// Reads the template starting at the backtick at i and returns the index after its closing backtick.
function readTemplate(src, i, found, parentHtml) {
  const start = i;
  const pieces = [];
  const own = [];
  let text = '';
  i += 1;
  while (i < src.length && src[i] !== '`') {
    if (src[i] === '\\') { text += src.slice(i, i + 2); i += 2; continue; }
    if (src[i] === '$' && src[i + 1] === '{') {
      const exprStart = i + 2;
      // Literal text so far decides whether this template is HTML; nested templates learn it from here.
      const isHtml = parentHtml || /<[a-zA-Z/!]/.test(text + src.slice(i, src.indexOf('`', i)));
      const nested = [];
      const end = readExpression(src, exprStart, nested, isHtml);
      own.push({ start: exprStart, end, expr: src.slice(exprStart, end) });
      pieces.push(...nested);
      i = end + 1;
      continue;
    }
    text += src[i];
    i += 1;
  }
  const html = parentHtml || /<[a-zA-Z/!]/.test(text);
  if (html) for (const item of own) found.push({ ...item, template: start });
  found.push(...pieces);
  return i + 1;
}

/** Every interpolation in an HTML template in this source, in source order. */
export function htmlInterpolations(src) {
  const found = [];
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (ch === "'" || ch === '"') { i = skipString(src, i, ch); continue; }
    if (ch === '/' && src[i + 1] === '/') { while (i < src.length && src[i] !== '\n') i += 1; continue; }
    if (ch === '/' && src[i + 1] === '*') { i = src.indexOf('*/', i + 2) + 2; continue; }
    if (ch === '/' && regexAllowedAfter(src, i)) { i = skipRegex(src, i); continue; }
    if (ch === '`') { i = readTemplate(src, i, found, false); continue; }
    i += 1;
  }
  return found.sort((a, b) => a.start - b.start);
}

// The text of a statement or block starting at i: a braced block, or an expression up to a depth-0 ; or line end.
function statementAt(src, i) {
  while (i < src.length && /\s/.test(src[i])) i += 1;
  if (src[i] === '{') {
    const end = readExpression(src, i + 1, [], false);
    return src.slice(i, end + 1);
  }
  let depth = 0;
  const start = i;
  for (; i < src.length; i += 1) {
    const ch = src[i];
    if (ch === "'" || ch === '"') { i = skipString(src, i, ch) - 1; continue; }
    if (ch === '`') { i = readTemplate(src, i, [], false) - 1; continue; }
    if ('([{'.includes(ch)) depth += 1;
    if (')]}'.includes(ch)) { if (depth === 0) break; depth -= 1; }
    if (depth === 0 && (ch === ';' || ch === ',')) break;
    if (depth === 0 && ch === '\n') {
      const rest = src.slice(i + 1).trimStart();
      if (!/^[.?:+|&]/.test(rest)) break;
    }
  }
  return src.slice(start, i);
}

/**
 * Names in this source whose value is HTML: functions whose body builds or returns HTML, and variables assigned
 * HTML anywhere. Repeated until nothing changes, so a helper that returns another helper's markup counts.
 */
export function markupNames(src) {
  const functions = [];
  const assignments = [];
  for (const m of src.matchAll(/\bfunction\s+([A-Za-z_$][\w$]*)\s*\(/g)) {
    const open = src.indexOf('{', src.indexOf(')', m.index));
    functions.push([m[1], statementAt(src, open)]);
  }
  for (const m of src.matchAll(/\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(\([^()]*\)|[A-Za-z_$][\w$]*)\s*=>/g)) {
    functions.push([m[1], statementAt(src, m.index + m[0].length)]);
  }
  for (const m of src.matchAll(/(?:\b(?:const|let|var)\s+|[;{}\n]\s*)([A-Za-z_$][\w$]*)\s*(\+?=)(?!=|>)/g)) {
    assignments.push([m[1], statementAt(src, m.index + m[0].length)]);
  }
  const names = new Set();
  const usesMarkup = (text) => BUILDS_HTML.test(text) || [...text.matchAll(/([A-Za-z_$][\w$]*)\s*\(/g)].some((c) => names.has(c[1]) && !KEYWORDS.has(c[1]))
    || [...text.matchAll(/(?<![.\w$])([A-Za-z_$][\w$]*)(?![\w$(])/g)].some((c) => names.has(c[1]));
  let changed = true;
  while (changed) {
    changed = false;
    for (const [name, body] of [...functions, ...assignments]) {
      if (!names.has(name) && usesMarkup(body)) { names.add(name); changed = true; }
    }
  }
  return names;
}

export function classify(expr, names = new Set()) {
  const e = expr.trim();
  if (ESCAPERS.test(e)) return 'escaped';
  // An explicit mark for a helper's parameter that receives markup from its callers, e.g. ${/* html */ cells}.
  if (e.startsWith('/* html */')) return 'markup';
  if (e.includes('`') || BUILDS_HTML.test(e)) return 'markup';
  const called = [...e.matchAll(/([A-Za-z_$][\w$]*)\s*\(/g)].map((m) => m[1]);
  if (called.some((n) => names.has(n))) return 'markup';
  // A value, or a choice between values, every one of which is markup or empty.
  const parts = e.split(/\?|:|\|\||&&/).map((p) => p.trim()).filter((p) => p && p !== "''" && p !== '""');
  const isMarkup = (p) => /^[A-Za-z_$][\w$]*$/.test(p) && names.has(p);
  // A branch of markup next to a quoted constant is still markup; escaping it would print the tags.
  if (isMarkup(e) || (parts.length > 1 && parts.slice(1).some(isMarkup))) return 'markup';
  return 'data';
}

// Kept for older callers: a template is HTML when its text contains a tag.
export const containsTag = (text) => TAG.test(text);

export function lineOf(src, index) {
  return src.slice(0, index).split('\n').length;
}

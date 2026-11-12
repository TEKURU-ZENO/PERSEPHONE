/**
 * Text from the server, a source or a language model must never be read as HTML: evidence passages and model
 * answers are untrusted, and a prompt injected into a source could otherwise run script in the dashboard.
 */

const ENTITIES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;', '`': '&#96;' };

/** Escapes text for use inside HTML, including inside quoted attributes. */
export function escapeHtml(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(/[&<>"'`]/g, (ch) => ENTITIES[ch]);
}

/** Returns the URL only if it is http or https, escaped for an attribute; otherwise '#'. */
export function safeUrl(value) {
  try {
    const url = new URL(String(value), window.location.origin);
    return url.protocol === 'http:' || url.protocol === 'https:' ? escapeHtml(url.href) : '#';
  } catch (err) {
    return '#';
  }
}

/** A share between 0 and 1 as a percentage, or a dash when nothing was measured. */
export function percentOrDash(value) {
  return typeof value === 'number' && Number.isFinite(value) ? `${Math.round(value * 100)}%` : 'not measured';
}

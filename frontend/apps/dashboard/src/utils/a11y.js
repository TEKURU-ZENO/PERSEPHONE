/**
 * Accessibility for markup the panels build as HTML strings.
 *
 * - Tab bars: every group of buttons whose class ends in "-tab" or "tab-btn" becomes an ARIA tablist. The selected
 *   tab follows the "active" class the panels already toggle, and the arrow keys, Home and End move between tabs.
 * - Icons: Lucide's decorative SVGs are hidden from screen readers.
 * One observer applies this to everything the panels render, now and later, so no panel has to change.
 */

const TAB_CLASS = /(^|\s)[a-z-]*(-tab|tab-btn)(\s|$)/;

function isTab(el) {
  return el instanceof HTMLButtonElement && TAB_CLASS.test(el.className);
}

function tabsIn(list) {
  return [...list.children].filter(isTab);
}

function syncTab(tab) {
  const selected = tab.classList.contains('active');
  tab.setAttribute('aria-selected', selected ? 'true' : 'false');
  tab.tabIndex = selected ? 0 : -1;
}

function enhanceTablist(list) {
  const tabs = tabsIn(list);
  if (tabs.length < 2) return;
  if (!list.hasAttribute('role')) list.setAttribute('role', 'tablist');
  tabs.forEach((tab) => {
    tab.setAttribute('role', 'tab');
    syncTab(tab);
  });
  // If none is marked active, the first stays reachable by keyboard.
  if (!tabs.some((t) => t.tabIndex === 0)) tabs[0].tabIndex = 0;
  if (list.dataset.a11yTabs) return;
  list.dataset.a11yTabs = '1';
  list.addEventListener('keydown', (event) => {
    const current = tabsIn(list);
    const index = current.indexOf(document.activeElement);
    if (index < 0) return;
    const moves = { ArrowRight: index + 1, ArrowDown: index + 1, ArrowLeft: index - 1, ArrowUp: index - 1, Home: 0, End: current.length - 1 };
    if (!(event.key in moves)) return;
    event.preventDefault();
    const next = current[(moves[event.key] + current.length) % current.length];
    next.focus();
    next.click();
  });
}

function enhance(root) {
  if (!(root instanceof Element)) return;
  const lists = new Set();
  if (isTab(root) && root.parentElement) lists.add(root.parentElement);
  root.querySelectorAll('button').forEach((b) => { if (isTab(b) && b.parentElement) lists.add(b.parentElement); });
  lists.forEach(enhanceTablist);
  root.querySelectorAll('svg.lucide, i[data-lucide]').forEach((icon) => icon.setAttribute('aria-hidden', 'true'));
  if (root.matches && root.matches('svg.lucide, i[data-lucide]')) root.setAttribute('aria-hidden', 'true');
}

export function startAccessibility(root = document.body) {
  enhance(root);
  new MutationObserver((mutations) => {
    for (const m of mutations) {
      if (m.type === 'attributes' && isTab(m.target)) syncTab(m.target);
      m.addedNodes.forEach(enhance);
    }
  }).observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ['class'] });
}

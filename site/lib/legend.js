// The legend popover behind the header's "?" button. The shell wires it once per page load.
import { ICONS, MOVES, LANCES, TAGS, SEATS, iconSVG } from './icons.js';
import { esc } from './format.js';
import { kbd } from './ui.js';

const KEYS = [['← →', 'Previous / next move'], ['⇧ ← →', 'Previous / next lance'], ['Space', 'Play / pause'], ['?', 'Show or hide this legend']];
const row = key => `<li><span class="legend-icon is-${ICONS[key].group}" aria-hidden="true">${iconSVG(key)}</span><span><span class="name">${esc(ICONS[key].name)}</span><span class="tip">${esc(ICONS[key].tip)}</span></span></li>`;
const group = (title, keys) => `<h3>${title}</h3><ul>${keys.map(row).join('')}</ul>`;

export const legendHTML = ({ keys = false } = {}) => `<h2 id="legend-title">Legend</h2>
  <div class="legend-grid">
    <div>${group('Moves', MOVES)}</div>
    <div>${group('Lances', LANCES)}${keys ? `<h3>Keys</h3><ul class="keys">${KEYS.map(([k, t]) => `<li>${kbd(k)}<span>${esc(t)}</span></li>`).join('')}</ul>` : ''}</div>
    <div>${group('Tags', TAGS)}${group('Seat', SEATS)}</div>
  </div>`;

let showKeys = false, pop, button;
const typing = el => el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));

export function setLegendKeys(on) { showKeys = !!on; if (pop && !pop.hidden) pop.innerHTML = legendHTML({ keys: showKeys }); }
export function toggleLegend(open = pop.hidden) {
  if (open) pop.innerHTML = legendHTML({ keys: showKeys });
  pop.hidden = !open;
  button.setAttribute('aria-expanded', String(open));
  if (open) pop.focus(); else if (pop.contains(document.activeElement) || document.activeElement === document.body) button.focus();
}

export function initLegend(btn, popover) {
  button = btn; pop = popover;
  button.addEventListener('click', () => toggleLegend());
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !pop.hidden) { toggleLegend(false); return; }
    if (e.key === '?' && !e.ctrlKey && !e.metaKey && !e.altKey && !typing(e.target)) { e.preventDefault(); toggleLegend(); }
  });
  document.addEventListener('click', e => { if (!pop.hidden && !pop.contains(e.target) && !button.contains(e.target)) toggleLegend(false); });
}

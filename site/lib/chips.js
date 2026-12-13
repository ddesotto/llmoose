// Tag chips (square cream badges, round 3) and the toggle buttons that filter by them.
import { ICONS, iconSVG, iconTip } from './icons.js';
import { esc } from './format.js';

// label: false gives the icon-only badge used in table rows.
export function tagChip(key, { label = true, dark = false } = {}) {
  const tip = iconTip(key);
  return `<span class="tag-chip${dark ? ' dark' : ''}${label ? '' : ' bare'}" role="img" title="${esc(tip)}" aria-label="${esc(tip)}">${iconSVG(key)}${label ? esc(ICONS[key].name) : ''}</span>`;
}
export const tagChips = (keys, opts) => keys.map(k => tagChip(k, opts)).join('');

// A <button aria-pressed>; data-tag carries the key for the page's click handler.
export function filterChip(key, { pressed = false, count = null, label = ICONS[key].short || ICONS[key].name } = {}) {
  return `<button type="button" class="filter-chip" data-tag="${esc(key)}" aria-pressed="${pressed}" title="${esc(iconTip(key))}">${iconSVG(key)}${esc(label)}${count === null ? '' : `<span class="count">${count}</span>`}</button>`;
}

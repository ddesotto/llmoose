// Layout helpers shared by every page. All return HTML strings; content arguments are trusted HTML,
// plain-text arguments (titles, labels) are escaped here.
import { esc, rankText, pct, ci } from './format.js';

// cls: '' | 'flush' (no padding, for tables) | 'gold' | 'deep' | 'scroll' (horizontal overflow), space-separated.
export const panel = (html, { cls = '', tag = 'div', attrs = '' } = {}) => `<${tag} class="panel ${cls}" ${attrs}>${html}</${tag}>`;

// The "h2 + link →" row above a panel.
export function sectionTitle(title, { href = '', link = '', level = 2, id = '' } = {}) {
  return `<div class="section-title"><h${level}${id ? ` id="${esc(id)}"` : ''}>${esc(title)}</h${level}>${href ? `<a href="${esc(href)}">${esc(link)} →</a>` : ''}</div>`;
}
export const section = (title, html, opts = {}) => `<section class="section">${sectionTitle(title, opts)}${html}</section>`;

// Breadcrumb eyebrow + h1. crumbs: [[text, href], …, [text]]; title is HTML (so pages can colour names).
export function pageHead({ crumbs = [], title = '', size = 'l', aside = '' } = {}) {
  const trail = crumbs.map(([text, href]) => href ? `<a href="${esc(href)}">${esc(text)}</a>` : esc(text)).join(' / ');
  return `<div class="page-head"><div class="page-title">${trail ? `<div class="crumbs">${trail}</div>` : ''}<h1 class="h1-${size}">${title}</h1></div>${aside ? `<div class="page-aside">${aside}</div>` : ''}</div>`;
}

export const statTile = ({ label, value, sub = '', gold = false }) =>
  `<div class="panel stat-tile${gold ? ' gold-edge' : ''}"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div>${sub ? `<div class="sub">${esc(sub)}</div>` : ''}</div>`;

// Gold when the rank interval includes 1.
export const rankBadge = rank => `<span class="rank-badge${rank && (Array.isArray(rank) ? rank[0] : rank) === 1 ? ' top' : ''}">${rankText(rank)}</span>`;

// Win-rate point on a 0–100% track with its 95% interval; text: false hides the trailing "55–95".
export function ciBar(value, interval, { text = true } = {}) {
  const at = x => `${Math.max(0, Math.min(100, x * 100))}%`;
  const band = interval ? `<span class="band" style="left:${at(interval[0])};width:calc(${at(interval[1])} - ${at(interval[0])})"></span>` : '';
  return `<span class="ci-bar"><span class="num">${pct(value)}</span><span class="track" aria-hidden="true">${band}${value === null || value === undefined ? '' : `<span class="dot" style="left:${at(value)}"></span>`}</span>${text ? `<span class="mute">${ci(interval)}</span>` : ''}</span>`;
}

// Segmented links, e.g. the competition switch. items: [{ label, href, current }].
export const segmented = (items, { label = '' } = {}) =>
  `<nav class="segmented" aria-label="${esc(label)}">${items.map(i => `<a href="${esc(i.href)}"${i.current ? ' aria-current="page"' : ''}>${esc(i.label)}</a>`).join('')}</nav>`;

export const kbd = keys => `<kbd>${esc(keys)}</kbd>`;
export const loading = (text = 'Shuffling…') => `<p class="loading">${esc(text)}</p>`;
export const errorPanel = (title, detail = '') =>
  `<div class="panel error-panel"><h1>${esc(title)}</h1>${detail ? `<p class="mute">${esc(detail)}</p>` : ''}<button class="btn" type="button" data-reload>Try again</button></div>`;

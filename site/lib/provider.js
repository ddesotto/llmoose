// Provider logo tile: a monogram on the provider's colour until real logos exist (pass src).
import { esc, modelName } from './format.js';

const ORG = {
  openai: '#5fd0b8', thinkingmachines: '#b9a2ff', minimax: '#ffb4d0', anthropic: '#f2a77a',
  google: '#8cc8ff', qwen: '#c6a6ff', deepseek: '#7fa8ff', mistralai: '#ffcf5a',
};
const FALLBACK = ['#9fe0a8', '#ffd0a0', '#a0e6ff', '#e6b8ff', '#ffe08a'];
// "openai/gpt-6.1-terra" -> "openai"; bare names fall back to a stable colour from the name.
export const providerOf = m => typeof m === 'string' ? (m.includes('/') ? m.split('/')[0] : '') : String(m.model || '').split('/')[0];
export function providerColor(m) {
  const org = providerOf(m);
  if (ORG[org]) return ORG[org];
  const key = org || modelName(m);
  return FALLBACK[[...key].reduce((n, c) => n + c.charCodeAt(0), 0) % FALLBACK.length];
}

// m: a results.json model row, a manifest model, or a model name.
export function providerLogo(m, { size = 28, src = '', label = modelName(m) } = {}) {
  const mono = modelName(m).replace(/[^a-z0-9]/gi, '').charAt(0).toUpperCase() || '?';
  const style = `width:${size}px;height:${size}px;font-size:${Math.round(size * 0.78)}px;background:${providerColor(m)}`;
  const body = src ? `<img src="${esc(src)}" alt="">` : mono;
  return `<span class="provider-logo" role="img" title="${esc(label)}" aria-label="${esc(label)}" style="${style}">${body}</span>`;
}

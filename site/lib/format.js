// Escaping and small formatters. Every helper returns a plain string.
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// Must agree with slug() in scripts/build_site.py.
export const slug = name => String(name).toLowerCase().replace(/[^a-z0-9.]+/g, '-').replace(/^-+|-+$/g, '');
export const modelSlug = m => typeof m === 'string' ? slug(m) : m.slug || slug(m.name);
export const modelName = m => typeof m === 'string' ? m : m.name;
export const modelHref = m => `/models/${encodeURIComponent(modelSlug(m))}/`;

export const competitionHref = comp => `/c/${encodeURIComponent(comp)}/`;
export const gamesHref = comp => `/c/${encodeURIComponent(comp)}/games/`;
export const labHref = '/lab/';
export const labGameHref = (id, step) => `/lab/games/${encodeURIComponent(id)}/${step ? `?step=${step}` : ''}`;
// Training-lab players are not roster models.
export const labName = name => name === 'rules-bot' ? 'Rules bot' : name;
export const gameHref = (comp, id, step) => `/c/${encodeURIComponent(comp)}/games/${encodeURIComponent(id)}/${step ? `?step=${step}` : ''}`;

const missing = x => x === null || x === undefined || Number.isNaN(x);
export const pct = x => missing(x) ? '—' : `${Math.round(x * 100)}%`;
// 95% interval as bare percentages, the mockups' "55–95"
export const ci = c => c ? `${Math.round(c[0] * 100)}–${Math.round(c[1] * 100)}` : '—';
export const ciPct = c => c ? `${pct(c[0])}–${pct(c[1])}` : '—';
export const rankText = r => !r ? '—' : Array.isArray(r) ? (r[0] === r[1] ? `${r[0]}` : `${r[0]}–${r[1]}`) : `${r}`;
export const money = x => missing(x) ? '—' : `$${x < 1 ? x.toFixed(3) : x.toFixed(2)}`;
export const kilo = x => missing(x) ? '—' : x >= 1e6 ? `${(x / 1e6).toFixed(1)}M` : x >= 1e3 ? `${Math.round(x / 1e3)}k` : `${x}`;
export const seconds = x => missing(x) ? '—' : `${x < 10 ? x.toFixed(1) : Math.round(x)} s`;
export const signed = x => missing(x) ? '—' : `${x > 0 ? '+' : x < 0 ? '−' : ''}${Math.abs(x)}`;
export const score = scores => scores.join(' : ');
export const record = (wins, losses) => `${wins}–${losses}`;
export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
export const date = iso => iso ? String(iso).slice(0, 10) : '—';

export const SEATS = ['North', 'East', 'South', 'West'];
export const teamTag = team => team === 0 ? 'N/S' : 'E/W';
export const teamClass = team => team === 0 ? 'ns' : 'ew';

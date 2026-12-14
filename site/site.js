// Shell and router: maps location.pathname to one page module in /assets/pages/.
// Every route is a real static file (the build writes the shell at each), so links are plain page loads.
import * as data from './lib/data.js';
import { esc } from './lib/format.js';
import { errorPanel } from './lib/ui.js';
import { initLegend, setLegendKeys } from './lib/legend.js';

const ROUTES = [
  { page: 'home', path: [] },
  { page: 'standings', path: ['c', ':competition'], nav: 'standings' },
  { page: 'matches', path: ['c', ':competition', 'games'], nav: 'matches' },
  { page: 'match', path: ['c', ':competition', 'games', ':game'], nav: 'matches', keys: true },
  { page: 'lab', path: ['lab'], nav: 'lab' },
  { page: 'match', path: ['lab', 'games', ':game'], nav: 'lab', keys: true, lab: true },
  { page: 'roster', path: ['models'], nav: 'roster' },
  { page: 'model', path: ['models', ':model'], nav: 'roster' },
];

const app = document.querySelector('#app');
const segments = pathname => pathname.replace(/index\.html$/, '').split('/').filter(Boolean).map(decodeURIComponent);

function match(parts) {
  for (const route of ROUTES) {
    if (route.path.length !== parts.length) continue;
    const params = {};
    if (route.path.every((p, i) => p.startsWith(':') ? (params[p.slice(1)] = parts[i], true) : p === parts[i])) return { route, params };
  }
  return null;
}

// Old links: /benchmark/ and /game/?id=…&step=… (Cloudflare's _redirects also covers /benchmark/ and /c/latest/).
function legacy(parts, manifest) {
  const q = new URLSearchParams(location.search);
  if (parts[0] === 'benchmark' && parts.length === 1) return `/c/${manifest.latest}/`;
  if (parts[0] === 'game' && parts.length === 1) {
    const base = `/c/${manifest.legacy_competition}/games/`, id = q.get('id');
    return id ? `${base}${encodeURIComponent(id)}/${q.get('step') ? `?step=${encodeURIComponent(q.get('step'))}` : ''}` : base;
  }
  if (parts[0] === 'c' && parts[1] === 'latest') return `/${['c', manifest.latest, ...parts.slice(2)].map(encodeURIComponent).join('/')}/${location.search}`;
  return null;
}

const styled = new Set();
function pageCSS(page) {
  if (styled.has(page)) return Promise.resolve();
  styled.add(page);
  return new Promise(resolve => {
    const link = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: `/assets/pages/${page}.css` });
    link.onload = link.onerror = resolve;
    document.head.append(link);
  });
}

export function setNav(key) {
  document.querySelectorAll('.nav-main a').forEach(a => {
    if (a.dataset.nav === key) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
}
export const setTitle = text => { document.title = text ? `${text} · llmoose` : 'llmoose · Can LLMs Mus?'; };

// Point Standings, Matches and the results download at the competition being viewed.
function scopeLinks(competition) {
  const enc = encodeURIComponent(competition);
  document.querySelector('[data-nav="standings"]').href = `/c/${enc}/`;
  document.querySelector('[data-nav="matches"]').href = `/c/${enc}/games/`;
  document.querySelector('[data-footer="results"]').href = data.resultsHref(competition);
}

function notFound() {
  setTitle('Not found');
  app.innerHTML = `<div class="panel error-panel"><h1>No such table.</h1><p class="mute">Nothing lives at <code>${esc(location.pathname)}</code>.</p><a class="btn" href="/">Home</a></div>`;
}

async function boot() {
  initLegend(document.querySelector('.legend-btn'), document.querySelector('#legend'));
  app.addEventListener('click', e => { if (e.target.closest('[data-reload]')) location.reload(); });
  const manifest = await data.loadManifest(), parts = segments(location.pathname);
  const forward = legacy(parts, manifest);
  if (forward) { location.replace(forward); return; }
  const found = match(parts);
  if (!found) { notFound(); return; }
  const { route, params } = found;
  if (params.competition && !manifest.competitions.some(c => c.slug === params.competition)) { notFound(); return; }
  const competition = params.competition || manifest.latest;
  scopeLinks(competition);
  setNav(route.nav || null);
  setLegendKeys(!!route.keys);
  document.body.dataset.page = route.page;
  const [module] = await Promise.all([import(`./pages/${route.page}.js`), pageCSS(route.page)]);
  await module.render({
    app, page: route.page, params, lab: !!route.lab, query: new URLSearchParams(location.search), path: location.pathname,
    competition, manifest, data, setTitle, setNav, setLegendKeys,
  });
}

boot().catch(error => {
  console.error(error);
  setTitle('Error');
  app.innerHTML = errorPanel('The table could not load.', error.message);
});

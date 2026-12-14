// Fetch-and-cache for the static JSON: the build manifest, results.json and game files.
import { modelSlug } from './format.js';

const cache = new Map();
export function loadJSON(path) {
  if (!cache.has(path)) {
    const pending = fetch(path).then(r => {
      if (!r.ok) throw Object.assign(new Error(`Could not load ${path} (${r.status})`), { status: r.status });
      return r.json();
    });
    pending.catch(() => cache.delete(path));
    cache.set(path, pending);
  }
  return cache.get(path);
}
// Resolves null when the file does not exist (for exports that may not have it yet).
export const loadOptional = path => loadJSON(path).catch(e => { if (e.status === 404) return null; throw e; });

export const dataPath = comp => `/data/${encodeURIComponent(comp)}`;
export const resultsHref = comp => `${dataPath(comp)}/results.json`;
// { latest, legacy_competition, competitions: [{slug, id, generated_at, games}], models: [{slug, name, model, provider, competitions}] }
export const loadManifest = () => loadJSON('/assets/manifest.json');
export const loadResults = comp => loadJSON(resultsHref(comp));
// Training lab (/data/lab): student checkpoints on development deals, kept apart from competitions.
export const loadLab = () => loadJSON('/data/lab/results.json');
export const loadLabGame = id => loadJSON(`/data/lab/games/${encodeURIComponent(id)}.json`);
export const loadGame = (comp, id) => loadJSON(`${dataPath(comp)}/games/${encodeURIComponent(id)}.json`);
// Per-model export (/data/<comp>/models/<slug>.json); null when the competition has none.
export const loadModelFile = (comp, slug) => loadOptional(`${dataPath(comp)}/models/${encodeURIComponent(slug)}.json`);

export async function latestCompetition() { return (await loadManifest()).latest; }
export async function competitionExists(comp) { return (await loadManifest()).competitions.some(c => c.slug === comp); }

// One model across every competition it played: [{ competition, row, results }], newest competition first.
export async function loadModelEntries(slug) {
  const manifest = await loadManifest(), model = manifest.models.find(m => m.slug === slug);
  if (!model) return [];
  const order = manifest.competitions.map(c => c.slug).filter(c => model.competitions.includes(c));
  return Promise.all(order.map(async competition => {
    const results = await loadResults(competition);
    return { competition, row: results.models.find(m => modelSlug(m) === slug), results };
  }));
}
export const findModel = (results, slug) => results.models.find(m => modelSlug(m) === slug) || null;
export const findGame = (results, id) => results.games.find(g => g.id === id) || null;

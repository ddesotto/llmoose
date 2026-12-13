// Roster: every model in any competition, linking to its scouting report.
import { esc, modelHref, competitionHref } from '../lib/format.js';
import { pageHead, panel } from '../lib/ui.js';
import { providerLogo } from '../lib/provider.js';

export async function render(ctx) {
  ctx.setTitle('Roster');
  const models = ctx.manifest.models;
  ctx.app.innerHTML = `<div class="page roster">
    ${pageHead({ crumbs: [['Roster']], title: `${models.length} players` })}
    ${panel(`<table><thead><tr><th scope="col">Player</th><th scope="col">Model</th><th scope="col">Competitions</th></tr></thead><tbody>${models.map(m => `<tr><th scope="row"><a class="player" href="${modelHref(m)}">${providerLogo(m)}${esc(m.name)}</a></th><td class="mute">${esc(m.model)}</td><td>${m.competitions.map(c => `<a href="${competitionHref(c)}">${esc(c)}</a>`).join(', ')}</td></tr>`).join('')}</tbody></table>`, { cls: 'flush scroll' })}
  </div>`;
}

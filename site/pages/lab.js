// Training lab: fine-tuned student checkpoints on development deals, kept apart from the competitions.
import { esc, labGameHref, labName, competitionHref, teamClass, teamTag } from '../lib/format.js';
import { pageHead, panel, section, statTile } from '../lib/ui.js';

const ALL = 'all';
const opponentText = (s, base) => s.opponent === base ? `${base} (base)` : labName(s.opponent);
const margin = x => x === null || x === undefined ? '—' : `${x > 0 ? '+' : x < 0 ? '−' : ''}${Math.abs(x).toFixed(1)}`;
// Best student against the rules bot: most wins, then widest margin.
const bestOf = students => students.filter(s => s.opponent === 'rules-bot').sort((a, b) => b.wins - a.wins || b.mean_margin - a.mean_margin)[0];

const meter = (wins, games) => `<span class="meter" aria-hidden="true">${Array.from({ length: games }, (_, i) => `<i${i < wins ? ' class="on"' : ''}></i>`).join('')}</span>`;

function studentsTable(students, best, base) {
  const most = Math.max(1, ...students.map(s => s.ordagos));
  const rows = students.map(s => `<tr${s === best ? ' class="best"' : ''}>
    <th scope="row"><span class="name">${esc(s.name)}</span>${s === best ? ' <span class="chip gold best-chip">Best</span>' : ''}</th>
    <td><span class="stage">${esc(s.stage)}</span></td>
    <td>${esc(opponentText(s, base))}</td>
    <td class="wins"><span>${s.wins} / ${s.games}</span>${meter(s.wins, s.games)}</td>
    <td class="num">${margin(s.mean_margin)}</td>
    <td class="ordagos"><span>${s.ordagos} <small class="mute">opp. ${s.opponent_ordagos}</small></span><span class="bar" aria-hidden="true"><i style="width:${(s.ordagos / most) * 100}%"></i></span></td>
    <td class="method">${esc(s.method)}</td>
    <td class="go"><a href="#games=${encodeURIComponent(s.name)}" data-pick="${esc(s.name)}" aria-label="Games of ${esc(s.name)}">Games</a></td>
  </tr>`).join('');
  return panel(`<table class="students"><caption class="visually-hidden">Students</caption>
    <thead><tr><th scope="col">Student</th><th scope="col">Stage</th><th scope="col">Opponent</th><th scope="col">Wins</th><th scope="col">Margin / game</th><th scope="col">Órdagos</th><th scope="col">How it was trained</th><th scope="col"><span class="visually-hidden">Games</span></th></tr></thead>
    <tbody>${rows}</tbody></table>`, { cls: 'flush scroll' });
}

function gameRow(g) {
  const won = g.winner === g.student_team, names = g.names.map(labName);
  const score = g.scores.map((s, i) => `<span class="${g.winner === i ? `${teamClass(i)}-text won` : 'mute'}">${s}</span>`).join('<span class="mute"> : </span>');
  return `<tr>
    <td>${g.seed}</td>
    <td><span class="chip ns">${esc(names[0])}</span></td>
    <td><span class="chip ew">${esc(names[1])}</span></td>
    <td class="score"><span class="visually-hidden">${teamTag(0)} </span>${score}</td>
    <td>${won ? '<span class="won-text">Won</span>' : '<span class="mute">Lost</span>'}</td>
    <td class="${g.ordagos.some(Boolean) ? '' : 'mute'}">${g.ordagos.join(' : ')}</td>
    <td class="go"><a class="watch" href="${labGameHref(g.id)}" aria-label="Watch seed ${g.seed}: ${esc(names[0])} vs ${esc(names[1])}">Watch</a></td>
  </tr>`;
}

export async function render(ctx) {
  ctx.setTitle('Training lab');
  const lab = await ctx.data.loadLab(), { students, games, base_model: base } = lab;
  const best = bestOf(students);
  const aside = best ? statTile({ label: 'Best student so far', value: `${best.wins}/${best.games}`, sub: `${best.name} · ${margin(best.mean_margin)} stones per game`, gold: true }) : '';
  ctx.app.innerHTML = `<div class="page lab">
    ${pageHead({ title: 'Training lab', aside })}
    <p class="intro dim">Small students fine-tuned from ${esc(base)}, played on development deals against the engine's rules bot. These are experiments, not competition entries: see <a href="${competitionHref(ctx.competition)}">Standings</a> for the benchmark.</p>
    ${section('Students', studentsTable(students, best, base))}
    <section class="section" id="games">
      <div class="section-title"><h2>Every game</h2></div>
      <div class="lab-picks" role="group" aria-label="Show games of">${students.map(s => `<button type="button" class="filter-chip" data-pick="${esc(s.name)}" aria-pressed="false">${esc(s.name)}<span class="count">${s.games}</span></button>`).join('')}<button type="button" class="filter-chip" data-pick="${ALL}" aria-pressed="false">All<span class="count">${games.length}</span></button></div>
      <p class="lab-summary mute" role="status"></p>
      ${panel(`<table class="lab-games"><caption class="visually-hidden">Games</caption>
        <thead><tr><th scope="col">Seed</th><th scope="col">N/S</th><th scope="col">E/W</th><th scope="col">Score</th><th scope="col">Student</th><th scope="col">Órdagos</th><th scope="col"><span class="visually-hidden">Watch</span></th></tr></thead>
        <tbody></tbody></table>`, { cls: 'flush scroll' })}
    </section>
  </div>`;

  const root = ctx.app.querySelector('.lab'), body = root.querySelector('.lab-games tbody'), summary = root.querySelector('.lab-summary');
  const chosen = () => {
    const key = decodeURIComponent(location.hash.replace(/^#games=/, ''));
    return key === ALL || students.some(s => s.name === key) ? key : best?.name || ALL;
  };
  function draw() {
    const key = chosen(), s = students.find(x => x.name === key);
    root.querySelectorAll('.lab-picks [data-pick]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.pick === key)));
    const shown = key === ALL ? games : games.filter(g => g.student === key);
    summary.textContent = s ? `${s.name} · ${s.stage} · against ${opponentText(s, base)} · won ${s.wins} of ${s.games} · ${margin(s.mean_margin)} stones per game` : `All ${games.length} games`;
    body.innerHTML = shown.map((g, i) => gameRow(g).replace('<tr>', `<tr class="${Math.floor(i / 2) % 2 ? 'band' : ''}">`)).join('');
  }
  root.addEventListener('click', e => {
    const pick = e.target.closest('[data-pick]');
    if (!pick) return;
    e.preventDefault();
    history.replaceState(null, '', `#games=${encodeURIComponent(pick.dataset.pick)}`);
    draw();
    if (pick.tagName === 'A') root.querySelector('#games').scrollIntoView({ block: 'start' });
  });
  window.addEventListener('hashchange', draw);
  draw();
}

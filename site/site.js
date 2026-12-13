'use strict';
const app = document.querySelector('#app');
const SEATS = ['North', 'East', 'South', 'West'];
const SEAT_CLASS = ['north', 'east', 'south', 'west'];
const SUIT = { coins: 'coins', cups: 'cups', swords: 'swords', batons: 'batons' };
const FIGURE = { 10: 'Jack', 11: 'Knight', 12: 'King' };
const LANCE = { grande: 'Grande', chica: 'Chica', pares: 'Pares', juego: 'Juego', punto: 'Punto' };
const PHASE = {
  mus_vote: 'Mus', discard: 'Discard', grande: 'Grande', chica: 'Chica', declare_pares: 'Pares?',
  pares: 'Pares', declare_juego: 'Juego?', juego_or_punto: 'Juego', showdown: 'Showdown', complete: 'Game over',
};
const REASON = { fold: 'folded', fold_intrinsic: 'folded', passed: 'showdown', uncontested: 'uncontested' };
const SPEEDS = [[1800, '0.5x'], [900, '1x'], [450, '2x']];
const TRI = dir => `<svg viewBox="0 0 10 10" aria-hidden="true"><path d="${dir < 0 ? 'M9 0v10L0 5z' : 'M1 0v10l9-5z'}"/></svg>`;
const esc = value => String(value).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// --- pixel sprites (16x16) -------------------------------------------------
// Each sprite is a bitmap; letters index the palette, '.' is transparent.
const SPRITES = {
  coins: { pal: { G: '#8a5a00', Y: '#f2c230', D: '#b47d0c' }, rows: [
    '.....GGGGGG.....', '...GGYYYYYYGG...', '..GYYYYYYYYYYG..', '.GYYYYDDDDYYYYG.', '.GYYYDYYYYDYYYG.', 'GYYYDYYYYYYDYYYG',
    'GYYYDYYDDYYDYYYG', 'GYYYDYYDDYYDYYYG', 'GYYYDYYYYYYDYYYG', 'GYYYYDYYYYDYYYYG', '.GYYYYDDDDYYYYG.', '.GYYYYYYYYYYYYG.',
    '..GYYYYYYYYYYG..', '...GGYYYYYYGG...', '.....GGGGGG.....', '................'] },
  cups: { pal: { R: '#d6372b', P: '#f28b80', K: '#7a1710' }, rows: [
    '.RRRRRRRRRRRRRR.', 'RPPPPPPPPPPPPPPR', 'RPRRRRRRRRRRRRPR', 'RRRRRRRRRRRRRRRR', 'RRRRRRRRRRRRRRRR', '.RRRRRRRRRRRRRR.',
    '..RRRRRRRRRRRR..', '...RRRRRRRRRR...', '.....RRRRRR.....', '.......KK.......', '.......KK.......', '.......KK.......',
    '......KKKK......', '....RRRRRRRR....', '..RRRRRRRRRRRR..', '..KKKKKKKKKKKK..'] },
  swords: { pal: { B: '#2f6fd0', L: '#a9c8ff', G: '#d9a21b', H: '#7a4a1e' }, rows: [
    '.......BB.......', '......BLLB......', '......BLBB......', '......BLBB......', '......BLBB......', '......BLBB......',
    '......BLBB......', '......BLBB......', '......BLBB......', '......BLBB......', '...GGGGGGGGGG...', '...GGGGGGGGGG...',
    '......HHHH......', '......HHHH......', '......HHHH......', '.....GGGGGG.....'] },
  batons: { pal: { B: '#8b5a2b', L: '#c08a4e', K: '#3b2314', G: '#4e9a3f' }, rows: [
    '......KKK.......', '.....KBLBK......', '....KBLLBBK.....', '..G.KBLBBBK.....', '.GG.KBLBBBK.G...', '..G.KBLBBBK.GG..',
    '.....KBLBBK..G..', '.....KBLBBK.....', '.....KBLBBK.....', '.....KBLBK......', '......KBLBK.....', '......KBLBK.....',
    '......KBBK......', '.....KBBBBK.....', '.....KBBBBK.....', '......KKKK......'] },
  king: { pal: { Y: '#f2c230', D: '#8a5a00', R: '#d6372b', B: '#2f6fd0' }, rows: [
    '................', '................', '..D..........D..', '..DY...DD...YD..', '..DYY..DD..YYD..', '..DYYY.DD.YYYD..',
    '..DYYYYDDYYYYD..', '..DYYYYYYYYYYD..', '..DYRRYYBBYYRRD.', '..DYRRYYBBYYRRD.', '..DYYYYYYYYYYD..', '..DDDDDDDDDDDD..',
    '..DYYYYYYYYYYD..', '..DDDDDDDDDDDD..', '................', '................'] },
  knight: { pal: { B: '#8b5a2b', K: '#3b2314', W: '#f4efe0', M: '#d6372b' }, rows: [
    '................', '.......KK.......', '......KBBK......', '.....KBBBBK.....', '....KBBBBBBKK...', '....KBWBBBBBBK..',
    '....KBBBBBBBBK..', '.....KBBBBBBBK..', '......KKBBBBK...', '........KBBBK...', '........KBBBK...', '........KBBBK...',
    '.......KMMMMMK..', '.......KMMMMMK..', '.......KKKKKKK..', '................'] },
  jack: { pal: { K: '#3b2314', R: '#d6372b', S: '#f1c7a3', W: '#2a2622', B: '#2f6fd0', Y: '#f2c230' }, rows: [
    '................', '......KKKK......', '.....KRRRRK.....', '....KRRRRRRK....', '...YKRRRRRRK....', '.....KSSSSK.....',
    '.....KSWSWK.....', '.....KSSSSK.....', '......KSSK......', '....KKBBBBKK....', '...KBBBBBBBBK...', '...KBBBBBBBBK...',
    '...KBBKBBKBBK...', '....KKKKKKKK....', '................', '................'] },
};
function installSprites() {
  const symbols = Object.entries(SPRITES).map(([name, { pal, rows }]) => {
    const rects = [];
    rows.forEach((row, y) => { if (row.length !== 16) throw new Error(`sprite ${name} row ${y}`); [...row].forEach((ch, x) => { if (pal[ch]) rects.push(`<rect x="${x}" y="${y}" width="1" height="1" fill="${pal[ch]}"/>`); }); });
    return `<symbol id="s-${name}" viewBox="0 0 16 16">${rects.join('')}</symbol>`;
  });
  document.body.insertAdjacentHTML('afterbegin', `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>${symbols.join('')}</defs></svg>`);
}
const use = name => `<svg><use href="#s-${name}"/></svg>`;

let data, game, step = 0, timer = null, speed = 900;

// --- vocabulary -----------------------------------------------------------
function callText(label) {
  // Engine labels: "bet 2", "declare no pares", "discard · cards 1, 3" …
  const [head, cards] = label.split(' · ');
  const m = head.match(/^(.*?)(?:\s(\d+))?$/), kind = m[1], amount = m[2];
  switch (kind) {
    case 'Cards dealt': return 'Deal';
    case 'mus': return 'Mus';
    case 'no mus': return 'No mus';
    case 'pass': return 'Pass';
    case 'bet': return `Bet ${amount}`;
    case 'raise': return `Raise ${amount}`;
    case 'call': return 'Call';
    case 'fold': return 'Fold';
    case 'ordago': return 'Ordago!';
    case 'declare pares': return 'Pares';
    case 'declare no pares': return 'No pares';
    case 'declare juego': return 'Juego';
    case 'declare no juego': return 'No juego';
    case 'discard': return cards ? `Discard ${cards.replace('cards ', '')}` : 'Discard';
    default: return label;
  }
}
const teamName = team => team === game.candidate_team ? data.candidate : data.opponent;
const teamTag = team => team === 0 ? 'N/S' : 'E/W';
const cardName = token => { const [rank, suit] = token.split(':'); return `${FIGURE[rank] || rank} of ${SUIT[suit] || suit}`; };
function sentence(e) {
  const who = e.actor === null ? null : SEATS[e.actor], d = e.detail;
  switch (e.kind) {
    case 'mus_vote': return d.action === 'mus' ? `${who} asks for mus.` : `${who} cuts the mus.`;
    case 'lance_started': return `${LANCE[d.lance]} opens.`;
    case 'pass': return `${who} passes on ${LANCE[d.lance]}.`;
    case 'bid': return d.action === 'ordago' ? `${who} calls ordago on ${LANCE[d.lance]}!`
      : `${who} ${d.action === 'raise' ? 'raises to' : 'bets'} ${d.stake} on ${LANCE[d.lance]}.`;
    case 'call': return `${who} calls on ${LANCE[d.lance]}.`;
    case 'fold': return `${who} folds ${LANCE[d.lance]}.`;
    case 'lance_resolved': return null; // score_awarded carries the same information
    case 'score_awarded': return { cls: 'score-line', text: `${teamTag(+d.team)} take ${d.points} for ${LANCE[d.lance]} (${REASON[d.reason] || d.reason}).` };
    case 'lance_pending': return `${LANCE[d.lance]} ${d.reason === 'passed' ? 'goes to showdown' : 'is uncontested'}${+d.stake ? ` for ${d.stake}` : ''}.`;
    case 'declaration': return `${who} declares ${d.value.replace('declare_', '').replace('_', ' ')}.`;
    case 'cards_revealed': return { cls: 'show-line', text: `${who} shows ${d.cards.split(',').map(cardName).join(', ')}.` };
    case 'dealt': return `Hand ${+d.hand_number + 1} dealt.`;
    case 'discard': return `${who} swaps ${d.count} card${+d.count === 1 ? '' : 's'}.`;
    default: return `${e.kind.replaceAll('_', ' ')}${Object.keys(d).length ? ': ' + Object.entries(d).map(([k, v]) => `${k} ${v}`).join(', ') : ''}`;
  }
}

// --- pieces -----------------------------------------------------------------
function cardHTML(c, pick) {
  const fig = FIGURE[c.rank];
  const body = fig
    ? `<span class="fig">${use(fig.toLowerCase())}<b>${fig}</b></span>`
    : `<span class="pips" data-n="${c.rank}">${use(c.suit).repeat(c.rank)}</span>`;
  const label = `${fig || c.rank} of ${SUIT[c.suit]}`;
  if (pick) return `<button type="button" class="card ${c.suit} pick ${pick.selected ? 'selected' : ''}" data-card="${pick.index}" aria-pressed="${pick.selected}" aria-label="${label}"><span class="idx">${c.rank}</span>${body}<span class="idx b">${c.rank}</span></button>`;
  return `<div class="card ${c.suit}" role="img" aria-label="${label}"><span class="idx">${c.rank}</span>${body}<span class="idx b">${c.rank}</span></div>`;
}
function stonesHTML(score) {
  const amarracos = Math.floor(score / 5), piedras = score % 5;
  return `<div class="stones" aria-hidden="true">${'<span class="stone amarraco">5</span>'.repeat(amarracos)}${'<span class="stone"></span>'.repeat(piedras)}</div>`;
}
const backHTML = () => '<div class="card back" role="img" aria-label="face-down card"></div>';
// ctx: how to draw the table — names per seat, who is speaking, which cards are selectable
function seatHTML(f, i, ctx) {
  const team = i % 2, active = f.next_actor === i && f.phase !== 'complete' && f.phase !== 'showdown';
  const speaking = f.actor === i && ctx.speaking, call = speaking ? callText(f.action) : '';
  const hand = f.hands[i];
  const cards = hand === null ? backHTML().repeat(4)
    : hand.map((c, k) => cardHTML(c, ctx.selectable === i ? { index: k, selected: ctx.selected.has(k) } : null)).join('');
  const you = ctx.you === i;
  return `<div class="seat ${SEAT_CLASS[i]} ${team ? 'ew' : 'ns'} ${active ? 'active' : ''} ${you ? 'you' : ''}">
    <div class="plaque">${SEATS[i]}<small>${esc(ctx.names[i])}</small>${f.mano === i ? '<span class="token mano">Mano</span>' : ''}${f.dealer === i ? '<span class="token">Dealer</span>' : ''}</div>
    <div class="hand"><div class="fan">${cards}</div></div>
    ${speaking ? `<div class="bubble ${call.includes('Ordago') ? 'hot' : ''}">${esc(call)}</div>` : ''}
  </div>`;
}
function centreHTML(f, ctx) {
  let note = '';
  if (f.phase === 'complete') { const w = f.scores[0] >= f.scores[1] ? 0 : 1; note = `${teamTag(w)} ${esc(ctx.names[w])} + ${esc(ctx.names[w + 2])} win`; }
  else if (f.phase === 'showdown') note = 'cards on the table';
  else if (f.phase === 'mus_vote') note = 'mus or no mus?';
  else if (f.stake) note = `${f.stake} on the table`;
  const pot = f.stake ? `<div class="pot">${'<span class="stone"></span>'.repeat(Math.min(f.stake, 12))}</div>` : '';
  return `<div class="centre"><div class="hand-no">Hand ${f.hand}</div><div class="phase">${PHASE[f.phase] || esc(f.phase)}</div><div class="note">${note}</div>${pot}</div>`;
}

const tableHTML = (f, ctx) => `<div class="table ${f.phase}" aria-label="Mus table">${[0, 1, 2, 3].map(i => seatHTML(f, i, ctx)).join('')}${centreHTML(f, ctx)}</div>`;
// names live on the plaques; the score panel only carries the tag, the count and the stones
const scoreHTML = (f, target) => `<div class="panel score" aria-label="Score">
      <div class="panel ns team"><small>N/S</small><strong>${f.scores[0]}</strong>${stonesHTML(f.scores[0])}</div>
      <div class="panel ew team"><small>E/W</small><strong>${f.scores[1]}</strong>${stonesHTML(f.scores[1])}</div>
      <div class="target">first to ${target}</div>
    </div>`;
// one layout for replays and live tables: side column, table with a strip under it, log
const roomHTML = (side, table, under, log) => `<div class="room"><aside class="side">${side}</aside><div class="table-wrap">${table}${under}</div><aside class="panel flush log">${log}</aside></div>`;
function logHeadHTML(f, index, names) {
  const lines = f.events.map(sentence).filter(Boolean).map(s => typeof s === 'string' ? { cls: '', text: s } : s);
  const note = f.note;
  const quote = note ? `<blockquote class="quote ${note.status}"><span class="eyebrow">${esc(note.model || 'model')}${note.latency ? ` · ${note.latency}s` : ''}${note.status && note.status !== 'chosen' ? ` · ${esc(note.status.replace('_', ' '))}` : ''}</span>${note.text ? `<p>${esc(note.text)}</p>` : ''}${note.error && !note.text ? `<p>${esc(note.error)}</p>` : ''}</blockquote>` : '';
  return `<div class="log-head">
      <div class="eyebrow">${index ? `${SEATS[f.actor]} · ${esc(names[f.actor])}` : 'Opening'}</div>
      <div class="call">${index ? esc(callText(f.action)) : 'Cards dealt'}</div>
      <ul>${lines.length ? lines.map(l => `<li class="${l.cls}">${esc(l.text)}</li>`).join('') : '<li>Press play, or pick a decision below.</li>'}</ul>${quote}
    </div>`;
}
const feedHTML = (frames, current) => `<div class="feed" aria-label="Decision log">${frames.map((x, i) => `<button class="event ${i === current ? 'selected' : ''} ${x.actor === null ? '' : x.actor % 2 ? 'ew' : 'ns'} ${x.phase === 'showdown' ? 'showdown' : ''}" data-step="${i}" aria-current="${i === current ? 'step' : 'false'}"><span class="n">${String(i).padStart(3, '0')}</span><b>${x.actor === null ? 'Deal' : `<span class="who">${SEATS[x.actor]}</span> ${esc(callText(x.action))}`}</b><small>H${x.hand} · ${PHASE[x.phase] || x.phase} · ${x.scores.join(':')}</small></button>`).join('')}</div>`;
function scrollFeed() {
  const feed = document.querySelector('.feed'), selected = feed && feed.querySelector('.selected');
  if (selected) feed.scrollTop = selected.offsetTop - feed.offsetTop - feed.clientHeight / 2;
}

// --- game room ------------------------------------------------------------
function renderGame() {
  const f = game.frames[step], last = game.frames.length - 1, names = [0, 1, 2, 3].map(i => teamName(i % 2));
  document.title = `Seed ${game.seed} · llmoose`;
  const side = `${scoreHTML(f, data.target)}
    <div class="picker"><label class="eyebrow" for="match">Match · ${esc(data.candidate)} sits</label>
      <select id="match">${data.games.map(g => `<option value="${g.id}" ${g.id === game.id ? 'selected' : ''}>Seed ${g.seed} · ${teamTag(g.candidate_team)}</option>`).join('')}</select></div>`;
  const under = `<div class="panel transport">
      <button class="btn" id="previous" aria-label="Previous" ${step === 0 ? 'disabled' : ''}>${TRI(-1)}</button><button class="btn act" id="play">${timer ? 'Pause' : step === last ? 'Replay' : 'Play'}</button><button class="btn" id="next" aria-label="Next" ${step === last ? 'disabled' : ''}>${TRI(1)}</button>
      <input id="scrub" type="range" min="0" max="${last}" value="${step}" aria-label="Replay position">
      <span class="pos">${step} / ${last}</span><button class="btn quiet" id="speed" aria-label="Playback speed">${SPEEDS.find(s => s[0] === speed)[1]}</button>
    </div>
    <details class="legend"><summary>How to read the table</summary><p>Spectator replay of a recorded baseline game, all four hands open. Mano speaks first, Dealer dealt. The gold plaque is the seat to act next. Each frame shows the table after the selected decision. Five stones make one amarraco.</p></details>`;
  app.innerHTML = roomHTML(side, tableHTML(f, { names, speaking: step > 0, you: null, selectable: null, selected: new Set() }), under, logHeadHTML(f, step, names) + feedHTML(game.frames, step));
  document.querySelector('#match').onchange = e => selectGame(e.target.value);
  document.querySelector('#previous').onclick = () => { stop(); go(step - 1); };
  document.querySelector('#next').onclick = () => { stop(); go(step + 1); };
  document.querySelector('#play').onclick = play;
  document.querySelector('#scrub').oninput = e => { stop(); go(Number(e.target.value)); };
  document.querySelector('#speed').onclick = () => { const i = SPEEDS.findIndex(s => s[0] === speed); speed = SPEEDS[(i + 1) % SPEEDS.length][0]; if (timer) { stop(); play(); } else renderGame(); };
  document.querySelectorAll('[data-step]').forEach(b => b.onclick = () => { stop(); go(Number(b.dataset.step)); });
  scrollFeed();
}
function stop() { clearInterval(timer); timer = null; }
function syncUrl() { history.replaceState(null, '', `/game/?id=${encodeURIComponent(game.id)}${step ? `&step=${step}` : ''}`); }
function go(index) { step = Math.max(0, Math.min(game.frames.length - 1, index)); if (step === game.frames.length - 1) stop(); syncUrl(); renderGame(); }
function play() { if (timer) { stop(); renderGame(); return; } if (step === game.frames.length - 1) step = 0; timer = setInterval(() => go(step + 1), speed); renderGame(); }
function selectGame(id) { stop(); game = data.games.find(g => g.id === id) || data.games[0]; step = 0; syncUrl(); renderGame(); }

// --- results ----------------------------------------------------------------
function renderBenchmark() {
  document.title = 'Results · llmoose';
  const n = data.games.length, wins = data.games.filter(g => g.winner === g.candidate_team).length;
  const actions = Math.round(data.games.reduce((sum, g) => sum + g.actions, 0) / n);
  app.innerHTML = `<div class="results-head">
    <div><h1>${esc(data.candidate)} vs ${esc(data.opponent)}</h1><p class="mute">${n / 2} seeds, both partnerships each. First to ${data.target}, about ${actions} decisions a game.</p></div>
    <div class="panel gold stat"><div class="eyebrow">${esc(data.candidate)} wins</div><strong>${Math.round(wins / n * 100)}<small>%</small></strong><div class="sub">${wins} of ${n} games</div></div>
  </div>
  <div class="panel flush scroll"><table><thead><tr><th>Seed</th><th>${esc(data.candidate)} sits</th><th>N/S : E/W</th><th>Winner</th><th>Decisions</th><th></th></tr></thead><tbody>${data.games.map(g => `<tr><td>${g.seed}</td><td><span class="chip ${g.candidate_team ? 'ew' : 'ns'}">${teamTag(g.candidate_team)}</span></td><td>${g.scores.join(' : ')}</td><td><span class="chip ${g.winner ? 'ew' : 'ns'}">${teamTag(g.winner)} ${esc(g.winner === g.candidate_team ? data.candidate : data.opponent)}</span></td><td>${g.actions}</td><td><a class="watch" href="/game/?id=${g.id}">Watch</a></td></tr>`).join('')}</tbody></table></div>
  <details class="legend"><summary>About this suite</summary><p>${esc(data.description)} Ruleset ${esc(data.ruleset)}. Eight games is a smoke test, not a ranking. No model calls, tokens, or costs are measured here. <a href="/assets/replays.json">Replay data (JSON)</a>.</p></details>`;
}

installSprites();
fetch('/assets/replays.json').then(r => { if (!r.ok) throw new Error('Could not load replay data'); return r.json(); }).then(value => {
  data = value;
  const benchmark = location.pathname.startsWith('/benchmark');
  document.querySelector(`nav a[href="/${benchmark ? 'benchmark' : 'game'}/"]`).classList.add('active');
  if (benchmark) renderBenchmark();
  else { const q = new URLSearchParams(location.search); game = data.games.find(g => g.id === q.get('id')) || data.games[0]; step = Math.max(0, Math.min(game.frames.length - 1, Number(q.get('step')) || 0)); renderGame(); }
}).catch(error => { app.innerHTML = `<div class="panel"><h1>The table could not load.</h1><p class="mute">${esc(error.message)}</p><br><button class="btn" onclick="location.reload()">Try again</button></div>`; });
window.addEventListener('pagehide', stop);

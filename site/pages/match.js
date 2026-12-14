// Match: the replay of one game. Table, transport and box score in the centre; hands on the left; the decision and play-by-play on the right.
import { esc, gameHref, gamesHref, labGameHref, labHref, labName, modelHref, SEATS, teamTag, teamClass } from '../lib/format.js';
import { errorPanel, pageHead } from '../lib/ui.js';
import { ICONS, icon, iconSVG, iconTip } from '../lib/icons.js';
import { tagChip } from '../lib/chips.js';
import { providerLogo } from '../lib/provider.js';

const SEAT_CLASS = ['north', 'east', 'south', 'west'];
const SUIT = { coins: 'coins', cups: 'cups', swords: 'swords', batons: 'batons' };
const FIGURE = { 10: 'Jack', 11: 'Knight', 12: 'King' };
const LANCE = { grande: 'Grande', chica: 'Chica', pares: 'Pares', juego: 'Juego', punto: 'Punto' };
const PHASE = {
  mus_vote: 'Mus', discard: 'Discard', grande: 'Grande', chica: 'Chica', declare_pares: 'Pares?',
  pares: 'Pares', declare_juego: 'Juego?', juego_or_punto: 'Juego', showdown: 'Showdown', complete: 'Game over',
};
// The lance a decision belongs to, from the phase it was taken in.
const PHASE_LANCE = { grande: 'grande', chica: 'chica', declare_pares: 'pares', pares: 'pares', declare_juego: 'juego', juego_or_punto: 'juego' };
const KIND_ICON = { mus: 'mus', no_mus: 'nomus', pass: 'paso', bet: 'envido', raise: 'raise', ordago: 'ordago', call: 'quiero', fold: 'noquiero' };
const KIND_TEXT = { declare_pares: 'Pares', declare_no_pares: 'No pares', declare_juego: 'Juego', declare_no_juego: 'No juego', discard: 'Discard' };
const BETTING = new Set(['pass', 'bet', 'raise', 'ordago', 'call', 'fold']);
const TAG_ICON = { close: 'close', ordago: 'ordago_end', upset: 'upset', blowout: 'blowout', longest: 'longest' };
const VIEWS = [['all', 'All'], ['acting', 'Acting seat'], ['ns', 'N/S'], ['ew', 'E/W']];
const SPEEDS = [[1800, '0.5x'], [900, '1x'], [450, '2x']];
const GLYPH = {
  first: 'M0 0h2v10H0zM10 0v10L3 5z', prev: 'M9 0v10L0 5z', next: 'M1 0v10l9-5z', last: 'M0 0v10l7-5zM8 0h2v10H8z',
};
const glyph = key => `<svg viewBox="0 0 10 10" width="14" height="14" aria-hidden="true"><path fill="currentColor" d="${GLYPH[key]}"/></svg>`;
const MIRROR = '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 8h14l-4-4"/><path d="M20 16H6l4 4"/></svg>';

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
    case 'ordago': return 'Órdago!';
    case 'declare pares': return 'Pares';
    case 'declare no pares': return 'No pares';
    case 'declare juego': return 'Juego';
    case 'declare no juego': return 'No juego';
    case 'discard': return cards ? `Discard ${cards.replace('cards ', '')}` : 'Discard';
    default: return label;
  }
}
const ACTION_ICON = { mus: 'mus', 'no mus': 'nomus', pass: 'paso', bet: 'envido', raise: 'raise', ordago: 'ordago', call: 'quiero', fold: 'noquiero' };
const pad = n => String(n).padStart(3, '0');

// --- state ----------------------------------------------------------------
let ctx, game, step = 0, timer = null, speed = 900, view = 'acting', handOf = [], groupOf = [], models = {};
const last = () => game.frames.length - 1;
const handAt = i => game.hands[handOf[i]] || null;
const winner = () => game.winner ?? (game.scores[0] >= game.scores[1] ? 0 : 1);
const $ = sel => ctx.app.querySelector(sel);

// Frame -> hand from hands[] (showdown frames carry the next hand's dealer and mano), and frame -> lance/phase group.
function index() {
  handOf = game.frames.map(() => 0);
  game.hands.forEach((h, k) => { for (let i = h.first_frame; i <= h.last_frame; i++) handOf[i] = k; });
  groupOf = game.frames.map((f, i) => `${handOf[i]}:${f.actor === null ? 'mus_vote' : game.frames[i - 1]?.phase}`);
}
function decisionLance(i) {
  const f = game.frames[i];
  if (f.actor === null) return null;
  const e = f.events.find(x => x.actor === f.actor && x.detail && x.detail.lance);
  return e ? e.detail.lance : PHASE_LANCE[game.frames[i - 1]?.phase] || null;
}
const groupStart = i => { while (i > 0 && groupOf[i - 1] === groupOf[i]) i--; return i; };
const nextLance = () => { let i = step; while (i < last() && groupOf[i] === groupOf[step]) i++; return i; };
const prevLance = () => { const s = groupStart(step); return s === 0 ? 0 : groupStart(s - 1); };
const prevHand = () => { const h = handOf[step], first = game.hands[h]?.first_frame ?? 0; return step > first ? first : game.hands[h - 1]?.first_frame ?? 0; };
const nextHand = () => game.hands[handOf[step] + 1]?.first_frame ?? last();

// --- table ----------------------------------------------------------------
function cardHTML(c) {
  const fig = FIGURE[c.rank];
  const body = fig
    ? `<span class="fig">${use(fig.toLowerCase())}<b>${fig}</b></span>`
    : `<span class="pips" data-n="${c.rank}">${use(c.suit).repeat(c.rank)}</span>`;
  return `<div class="card ${c.suit}" role="img" aria-label="${fig || c.rank} of ${SUIT[c.suit]}"><span class="idx">${c.rank}</span>${body}<span class="idx b">${c.rank}</span></div>`;
}
const backHTML = () => '<div class="card back" role="img" aria-label="Face-down card"></div>';

function faceUp(f, i) {
  if (f.phase === 'showdown' || f.phase === 'complete' || view === 'all') return true;
  if (view === 'ns' || view === 'ew') return i % 2 === (view === 'ns' ? 0 : 1);
  return i === (f.actor ?? f.next_actor);
}
function seatHTML(f, i, hand) {
  const team = i % 2, acting = f.actor === i, cards = f.hands[i];
  const call = acting ? callText(f.action) : '';
  return `<div class="seat ${SEAT_CLASS[i]} ${teamClass(team)}${acting ? ' acting' : ''}">
    <div class="plaque" title="${esc(game.names[team])}">${SEATS[i]}${hand?.dealer === i ? ' · Dealer' : ''}${hand?.mano === i ? icon('mano', { size: 20 }) : ''}</div>
    <div class="cards">${cards && faceUp(f, i) ? cards.map(cardHTML).join('') : backHTML().repeat(cards ? cards.length : 4)}</div>
    ${call ? `<div class="bubble${f.action === 'ordago' ? ' hot' : ''}">${esc(call)}</div>` : ''}
  </div>`;
}
function centreHTML(f, hand) {
  const note = f.phase === 'complete' ? `${teamTag(winner())} win` : f.phase === 'showdown' ? 'Cards on the table' : f.stake ? `${f.stake} on the table` : '';
  return `<div class="centre"><div class="felt-note">Hand ${hand ? hand.hand : f.hand}</div><div class="phase">${esc(PHASE[f.phase] || f.phase)}</div><div class="felt-note">${note}</div></div>`;
}

// --- decision -------------------------------------------------------------
function reasoningHTML(f) {
  const n = f.note;
  if (!n && ctx.lab && f.actor !== null && game.names[f.actor % 2] === 'rules-bot') return '<p class="reason-empty">Rules bot: no model call</p>';
  if (n && n.text) return `<p class="reason-text" tabindex="0">${esc(n.text)}</p>`;
  const quiet = !n ? 'No decision' : n.status === 'forced' ? 'Forced: one legal move' : n.status === 'chosen' ? 'No reasoning returned' : String(n.status).replaceAll('_', ' ');
  return `<p class="reason-empty">${esc(quiet)}</p>`;
}
const moveChip = (key, text, tip, chosen = false) =>
  `<li class="move${chosen ? ' chosen' : ''}${text ? '' : ' bare'}" title="${esc(tip)}"><span class="visually-hidden">${esc(tip)}${chosen ? ' (chosen)' : ''}</span><span class="move-face" aria-hidden="true">${key ? iconSVG(key) : ''}${text ? esc(text) : ''}</span></li>`;
function movesHTML(f) {
  const legal = f.legal || [], c = f.choice || {};
  if (!legal.length) return '<p class="reason-empty">None</p>';
  const chips = legal.flatMap(l => {
    const key = KIND_ICON[l.kind], name = key ? ICONS[key].name : KIND_TEXT[l.kind] || l.kind, mine = c.kind === l.kind;
    if (l.min === undefined) {
      if (key) return [moveChip(key, '', iconTip(key), mine)];
      const text = l.kind === 'discard' && mine && c.cards ? `Discard ${c.cards.map(n => n + 1).join(', ')}` : name;
      return [moveChip('', text, l.options ? `${name}: ${l.options} options` : name, mine)];
    }
    if (!mine || c.amount === undefined) return [moveChip(key, l.min === l.max ? `${l.min}` : `${l.min}+`, `${name} ${l.min}–${l.max}`)];
    return [
      c.amount > l.min ? moveChip(key, `${l.min}`, `${name} ${l.min}`) : '',
      moveChip(key, `${c.amount}`, `${name} ${c.amount}`, true),
      c.amount < l.max ? moveChip(key, `${c.amount + 1}+`, `${name} ${c.amount + 1}–${l.max}`) : '',
    ];
  });
  return `<ul class="moves">${chips.join('')}</ul>`;
}
function headline(i) {
  const f = game.frames[i], lance = decisionLance(i);
  if (f.actor === null) return 'Deal';
  return `${callText(f.action)}${lance && BETTING.has(f.choice?.kind) ? ` on ${LANCE[lance]}` : ''}`;
}
function decisionHTML(i) {
  const f = game.frames[i], seat = f.actor;
  const who = seat === null ? `Hand ${handAt(i)?.hand ?? f.hand}` : `${SEATS[seat]} · ${game.names[seat % 2]}`;
  return `<div class="who ${seat === null ? '' : `${teamClass(seat % 2)}-text`}">${esc(who)}</div>
    <h2 class="headline">${esc(headline(i))}</h2>
    <div class="reasoning"><h3 class="label">Reasoning</h3>${reasoningHTML(f)}</div>
    <div class="legal"><h3 class="label">Legal moves</h3>${movesHTML(f)}</div>`;
}

// --- play-by-play, hands, box score ---------------------------------------
const hrefOf = (id, i) => ctx.lab ? labGameHref(id, i) : gameHref(ctx.competition, id, i);
const stepHref = i => hrefOf(game.id, i);
function rowHTML(f, i) {
  if (f.actor === null) return `<li><a href="${stepHref(i)}" data-step="${i}" class="deal"><span class="n">${pad(i)}</span><span class="who">Deal</span><span class="mute">Hand ${handAt(i)?.hand ?? f.hand}</span><span></span></a></li>`;
  const head = f.action.split(' · ')[0], amount = (head.match(/\s(\d+)$/) || [])[1], key = ACTION_ICON[head.replace(/\s\d+$/, '')];
  const lance = decisionLance(i), lkey = lance && (lance === 'punto' ? 'juego' : lance);
  const act = key ? `${icon(key)}${amount ? `<span>${amount}</span>` : ''}` : `<span>${esc(callText(f.action))}</span>`;
  return `<li><a href="${stepHref(i)}" data-step="${i}"><span class="n">${pad(i)}</span><span class="who ${teamClass(f.actor % 2)}-text">${SEATS[f.actor]}</span><span class="act${f.action === 'ordago' ? ' hot' : ''}">${act}</span>${lkey ? icon(lkey, { cls: 'lance', label: `${LANCE[lance]}: ${ICONS[lkey].tip}` }) : '<span></span>'}</a></li>`;
}
const handOrdago = h => h.awards.some(a => a.reason === 'ordago');
const handsHTML = () => game.hands.map(h =>
  `<li><a href="${stepHref(h.first_frame)}" data-step="${h.first_frame}">Hand ${h.hand} · ${h.scores[0]} : ${h.scores[1]}${handOrdago(h) ? icon('ordago', { cls: 'hot' }) : ''}</a></li>`).join('');

function boxHTML() {
  const hands = game.hands, n = Math.max(hands.length, 1), target = game.target || 40;
  const top = Math.max(target, ...hands.flatMap(h => h.scores));
  const x = k => +(k / n * 600).toFixed(1), y = s => +(165 - s / top * 160).toFixed(1);
  const pts = t => [[0, 0], ...hands.map((h, k) => [k + 1, h.scores[t]])];
  const line = t => `<polyline class="${teamClass(t)}" points="${pts(t).map(([k, s]) => `${x(k)},${y(s)}`).join(' ')}"/>`;
  const dots = t => pts(t).slice(1).map(([k, s]) => `<path class="dot ${teamClass(t)}" d="M${x(k)} ${y(s)}h0"/>`).join('');
  const done = game.result === 'natural' && game.winner !== null && game.winner !== undefined;
  const label = `Score by hand: N/S ${hands.map(h => h.scores[0]).join(', ')}; E/W ${hands.map(h => h.scores[1]).join(', ')}`;
  return `<div class="box-head"><h2 class="label">Box score</h2><span class="key"><span class="ns-text"><i></i>N/S</span><span class="ew-text"><i></i>E/W</span></span></div>
    <div class="chart">
      <svg viewBox="0 0 600 170" preserveAspectRatio="none" role="img" aria-label="${esc(label)}">
        <line class="target" x1="0" x2="600" y1="${y(target)}" y2="${y(target)}"/>${line(0)}${line(1)}${dots(0)}${dots(1)}
        ${done ? `<path class="end" d="M${x(hands.length)} ${y(game.scores[game.winner])}h0"/>` : ''}
      </svg>
      <nav class="cols" aria-label="Jump to hand" style="grid-template-columns:repeat(${n},minmax(0,1fr))">${hands.map(h =>
        `<a href="${stepHref(h.first_frame)}" data-step="${h.first_frame}" aria-label="Hand ${h.hand} · ${h.scores[0]} : ${h.scores[1]}"><span>${h.hand}</span></a>`).join('')}</nav>
    </div>`;
}

// --- page -----------------------------------------------------------------
function transportHTML() {
  const n = last(), at = p => `calc(7px + (100% - 14px) * ${n ? p / n : 0})`;
  const ticks = game.hands.slice(1).map(h => `<span style="left:${at(h.first_frame)}"></span>`).join('');
  const btn = (go, label, key) => `<button type="button" class="tbtn" data-go="${go}" aria-label="${label}" title="${label}">${glyph(key)}</button>`;
  return `<div class="panel transport">
    ${btn('first', 'Previous hand', 'first')}${btn('prev', 'Previous move', 'prev')}
    <button type="button" class="btn act play" data-go="play">Play</button>
    ${btn('next', 'Next move', 'next')}${btn('last', 'Next hand', 'last')}
    <div class="scrub"><input type="range" min="0" max="${n}" value="${step}" aria-label="Replay position"><div class="ticks" aria-hidden="true">${ticks}</div></div>
    <span class="pos"></span>
    <button type="button" class="tbtn speed" data-go="speed" aria-label="Playback speed" title="Playback speed"></button>
  </div>`;
}
function headHTML() {
  const player = t => {
    const name = game.names[t], row = models[name] || name;
    if (ctx.lab) return `<span class="player ${teamClass(t)}-text">${providerLogo(labName(name), { size: 36 })}<span>${esc(labName(name))}</span></span>`;
    return `<a class="player ${teamClass(t)}-text" href="${modelHref(row)}">${providerLogo(row, { size: 36 })}<span>${esc(name)}</span></a>`;
  };
  const tags = (game.tags || []).filter(t => TAG_ICON[t]).map(t => tagChip(TAG_ICON[t])).join('');
  const forfeit = game.result && game.result !== 'natural' ? `<span class="chip ew" title="${esc(String(game.failure_kind || game.result).replaceAll('_', ' '))}">Forfeit</span>` : '';
  const mirror = game.mirror ? `<a class="mirror" href="${hrefOf(game.mirror)}" aria-label="Mirror game (seats swapped)" title="Mirror game (seats swapped)">${MIRROR}</a>` : '';
  return pageHead({
    crumbs: ctx.lab ? [['Training lab', labHref], [`seed ${game.seed} · development deal`]] : [['Matches', gamesHref(ctx.competition)], [`seed ${game.seed}`]], size: 'm',
    title: `${player(0)} <span class="final">${game.scores[0]} : ${game.scores[1]}</span> ${player(1)}`,
    aside: `${forfeit}${tags}${mirror}`,
  });
}
function shellHTML() {
  return `<div class="page match">
    ${headHTML()}
    <div class="replay">
      <aside class="side">
        <div class="tiles"><div class="panel ns tile"><span>N/S</span><strong data-score="0"></strong></div><div class="panel ew tile"><span>E/W</span><strong data-score="1"></strong></div></div>
        <fieldset class="panel views"><legend class="label">Cards</legend>${VIEWS.map(([v, label]) =>
          `<label><input type="radio" name="view" value="${v}"${v === view ? ' checked' : ''}> ${label}</label>`).join('')}</fieldset>
        <nav class="hands" aria-label="Hands"><h2 class="label">Hands</h2><ol>${handsHTML()}</ol></nav>
      </aside>
      <div class="middle">
        <div class="table-wrap"><div class="table" aria-label="Mus table"></div></div>
        ${transportHTML()}
        <section class="panel box">${boxHTML()}</section>
      </div>
      <aside class="right">
        <section class="panel decision" aria-label="Decision"></section>
        <section class="panel flush pbp" aria-labelledby="pbp-title"><h2 class="label" id="pbp-title">Play-by-play</h2><div class="pbp-body"><ol class="pbp-list">${game.frames.map(rowHTML).join('')}</ol></div></section>
      </aside>
    </div>
    <p class="visually-hidden" aria-live="polite" id="replay-status"></p>
  </div>`;
}

function update(announce = false) {
  const f = game.frames[step], n = last(), h = handOf[step], hand = game.hands[h];
  ctx.app.querySelectorAll('[data-score]').forEach(el => { el.textContent = f.scores[el.dataset.score]; });
  const table = $('.table');
  table.className = `table ${f.phase}`;
  table.innerHTML = [0, 1, 2, 3].map(i => seatHTML(f, i, hand)).join('') + centreHTML(f, hand);
  const atStart = step === 0, atEnd = step === n;
  ctx.app.querySelectorAll('[data-go="first"], [data-go="prev"]').forEach(b => { b.disabled = atStart; });
  ctx.app.querySelectorAll('[data-go="next"], [data-go="last"]').forEach(b => { b.disabled = atEnd; });
  $('[data-go="play"]').textContent = timer ? 'Pause' : atEnd ? 'Replay' : 'Play';
  $('[data-go="speed"]').textContent = SPEEDS.find(s => s[0] === speed)[1];
  const range = $('.scrub input');
  range.value = step;
  range.style.setProperty('--p', `calc(7px + (100% - 14px) * ${n ? step / n : 0})`);
  $('.pos').textContent = `${step} / ${n}`;
  ctx.app.querySelectorAll('.hands a, .cols a').forEach(a => {
    if (handOf[+a.dataset.step] === h) a.setAttribute('aria-current', 'step'); else a.removeAttribute('aria-current');
  });
  $('.decision').innerHTML = decisionHTML(step);
  const list = $('.pbp-list'), old = list.querySelector('[aria-current]'), row = list.querySelector(`[data-step="${step}"]`);
  if (old) old.removeAttribute('aria-current');
  row.setAttribute('aria-current', 'step');
  list.scrollTop = row.parentElement.offsetTop - (list.clientHeight - row.offsetHeight) / 2;
  if (announce && !timer) $('#replay-status').textContent = f.actor === null ? `Hand ${hand ? hand.hand : f.hand}: deal` : `${SEATS[f.actor]}: ${headline(step)}`;
}

function stop() { clearInterval(timer); timer = null; }
function go(i, announce = false) {
  step = Math.max(0, Math.min(last(), i));
  if (step === last()) stop();
  history.replaceState(null, '', stepHref(step));
  update(announce);
}
function play() {
  if (timer) { stop(); update(); return; }
  if (step === last()) step = 0;
  timer = setInterval(() => go(step + 1), speed);
  update();
}
function onClick(e) {
  const link = e.target.closest('a[data-step]');
  if (link && !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button)) { e.preventDefault(); stop(); go(+link.dataset.step, true); return; }
  const btn = e.target.closest('button[data-go]');
  if (!btn) return;
  const action = btn.dataset.go;
  if (action === 'play') { play(); return; }
  if (action === 'speed') {
    speed = SPEEDS[(SPEEDS.findIndex(s => s[0] === speed) + 1) % SPEEDS.length][0];
    if (timer) { stop(); play(); } else update();
    return;
  }
  stop();
  go({ first: prevHand, prev: () => step - 1, next: () => step + 1, last: nextHand }[action](), true);
}
// Arrows step, Shift+arrows jump a lance, space plays; never while a form control has focus.
function onKey(e) {
  if (e.altKey || e.ctrlKey || e.metaKey || e.defaultPrevented) return;
  const t = e.target instanceof Element ? e.target : document.body;
  if (t.closest('input, select, textarea, [contenteditable="true"], .legend-pop')) return;
  if (e.key === ' ') {
    if (t.closest('button, summary')) return;
    e.preventDefault(); play(); return;
  }
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
  e.preventDefault(); stop();
  const forward = e.key === 'ArrowRight';
  go(e.shiftKey ? (forward ? nextLance() : prevLance()) : step + (forward ? 1 : -1), true);
}

export async function render(context) {
  ctx = context;
  const id = ctx.params.game, results = await (ctx.lab ? ctx.data.loadLab() : ctx.data.loadResults(ctx.competition));
  if (!ctx.data.findGame(results, id)) {
    ctx.setTitle('Match not found');
    ctx.app.innerHTML = errorPanel('No such match.', `${id} is not in ${ctx.lab ? 'the training lab' : ctx.competition}.`);
    return;
  }
  game = await (ctx.lab ? ctx.data.loadLabGame(id) : ctx.data.loadGame(ctx.competition, id));
  game.hands = game.hands || [];
  models = Object.fromEntries((results.models || []).map(m => [m.name, m]));
  index();
  const shown = ctx.lab ? labName : n => n;
  ctx.setTitle(`${shown(game.names[0])} vs ${shown(game.names[1])} · seed ${game.seed}`);
  installSprites();
  step = Math.max(0, Math.min(last(), Number(ctx.query.get('step')) || 0));
  ctx.app.innerHTML = shellHTML();
  update();
  ctx.app.addEventListener('click', onClick);
  $('.views').addEventListener('change', e => { view = e.target.value; update(); });
  $('.scrub input').addEventListener('input', e => { stop(); go(+e.target.value); });
  document.addEventListener('keydown', onKey);
  window.addEventListener('pagehide', stop);
}

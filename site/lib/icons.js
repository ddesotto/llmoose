// Pixel icon set: 12x12 bitmaps, '#' is ink. Rendered in currentColor at 2x (24px) by default.
import { esc } from './format.js';

export const ICONS = {
  mus: { group: 'move', name: 'Mus', tip: 'Ask to swap cards for new ones', rows: [
    '............', '.#####......', '.#...#......', '.#...######.', '.#...#....#.', '.#...#....#.', '.#####....#.', '.....#....#.', '.....#....#.', '.....######.', '............', '............'] },
  nomus: { group: 'move', name: 'No mus', tip: 'Cut: play the cards dealt', rows: [
    '............', '...######...', '...#....#...', '...#....#...', '...#....#...', '.##########.', '............', '...#....#...', '...#....#...', '...######...', '............', '............'] },
  paso: { group: 'move', name: 'Paso', tip: 'Pass without betting', rows: [
    '............', '............', '.##...##....', '..##...##...', '...##...##..', '....##...##.', '....##...##.', '...##...##..', '..##...##...', '.##...##....', '............', '............'] },
  envido: { group: 'move', name: 'Envido', tip: 'Bet points on this lance', rows: [
    '............', '....####....', '..##....##..', '..#..##..#..', '.#...##...#.', '.#.######.#.', '.#.######.#.', '.#...##...#.', '..#..##..#..', '..##....##..', '....####....', '............'] },
  raise: { group: 'move', name: 'Raise', tip: 'Bet more on top of a bet', rows: [
    '............', '.....##.....', '....####....', '...##..##...', '..##....##..', '.##..##..##.', '....####....', '...##..##...', '..##....##..', '.##......##.', '............', '............'] },
  ordago: { group: 'move', name: 'Órdago', tip: 'All-in: the game rides on it', rows: [
    '........#.#.', '.......#....', '......#..#..', '....####....', '...######...', '..########..', '..##.#####..', '..#.######..', '..########..', '..########..', '...######...', '....####....'] },
  quiero: { group: 'move', name: 'Quiero', tip: 'Accept the bet', rows: [
    '............', '............', '..........##', '.........##.', '........##..', '.##....##...', '..##..##....', '...####.....', '....##......', '............', '............', '............'] },
  noquiero: { group: 'move', name: 'No quiero', tip: 'Decline the bet', rows: [
    '............', '.##......##.', '..##....##..', '...##..##...', '....####....', '.....##.....', '....####....', '...##..##...', '..##....##..', '.##......##.', '............', '............'] },
  grande: { group: 'lance', name: 'Grande', tip: 'Highest cards win', rows: [
    '............', '.....##.....', '....####....', '...######...', '..########..', '.##########.', '.....##.....', '.....##.....', '.....##.....', '.....##.....', '............', '............'] },
  chica: { group: 'lance', name: 'Chica', tip: 'Lowest cards win', rows: [
    '............', '............', '.....##.....', '.....##.....', '.....##.....', '.....##.....', '.##########.', '..########..', '...######...', '....####....', '.....##.....', '............'] },
  pares: { group: 'lance', name: 'Pares', tip: 'Best pair or better wins', rows: [
    '............', '.####..####.', '.#..#..#..#.', '.#..#..#..#.', '.#..#..#..#.', '.#..#..#..#.', '.#..#..#..#.', '.#..#..#..#.', '.####..####.', '............', '............', '............'] },
  juego: { group: 'lance', name: 'Juego / Punto', tip: '31+ wins; else closest to 30', rows: [
    '.....##.....', '.....##.....', '....####....', '############', '.##########.', '..########..', '...######...', '...######...', '..###..###..', '..##....##..', '.##......##.', '............'] },
  close: { group: 'tag', name: 'Close finish', tip: 'Decided by a few points', short: 'Close', rows: [
    '.#..........', '.###..##....', '.###..##....', '.#..##..##..', '.#..##..##..', '.###..##....', '.###..##....', '.#..........', '.#..........', '.#..........', '.#..........', '.#..........'] },
  ordago_end: { group: 'tag', name: 'Órdago ending', tip: 'Last hand won on an órdago', short: 'Órdago', glyph: 'ordago' },
  upset: { group: 'tag', name: 'Upset', tip: 'Lower-ranked model won', short: 'Upset', rows: [
    '......###...', '.....###....', '....###.....', '...###......', '..#######...', '.....###....', '....###.....', '...###......', '..###.......', '..##........', '.#..........', '............'] },
  blowout: { group: 'tag', name: 'Blowout', tip: 'Won by a wide margin', short: 'Blowout', rows: [
    '............', '.......###..', '.......###..', '.......###..', '.......###..', '.......###..', '.......###..', '.......###..', '..###..###..', '..###..###..', '############', '............'] },
  longest: { group: 'tag', name: 'Longest', tip: 'Most moves in the set', short: 'Longest', rows: [
    '.##########.', '..#......#..', '..#......#..', '...#....#...', '....#..#....', '.....##.....', '.....##.....', '....#..#....', '...#.##.#...', '..#.####.#..', '..########..', '.##########.'] },
  mano: { group: 'seat', name: 'Mano', tip: 'Leads the hand and wins ties', rows: [
    '.....#......', '...#.#.#....', '...#.#.#.#..', '...#.#.#.#..', '...#######..', '#..#######..', '##.#######..', '.#########..', '..########..', '...######...', '...######...', '............'] },
};
export const MOVES = ['mus', 'nomus', 'paso', 'envido', 'raise', 'ordago', 'quiero', 'noquiero'];
export const LANCES = ['grande', 'chica', 'pares', 'juego'];
export const TAGS = ['close', 'ordago_end', 'upset', 'blowout', 'longest'];
export const SEATS = ['mano'];

const paths = new Map();
function iconPath(key) {
  if (!paths.has(key)) {
    const def = ICONS[key];
    if (!def) throw new Error(`unknown icon ${key}`);
    const rows = def.rows || ICONS[def.glyph].rows, d = [];
    rows.forEach((row, y) => {
      for (let x = 0; x < row.length; x++) {
        if (row[x] !== '#') continue;
        const s = x;
        while (row[x + 1] === '#') x++;
        const w = x - s + 1;
        d.push(`M${s} ${y}h${w}v1h-${w}z`);
      }
    });
    paths.set(key, d.join(''));
  }
  return paths.get(key);
}

export const iconTip = key => `${ICONS[key].name}: ${ICONS[key].tip}`;
export const iconSVG = (key, size = 24) =>
  `<svg viewBox="0 0 12 12" width="${size}" height="${size}" shape-rendering="crispEdges" aria-hidden="true" focusable="false"><path fill="currentColor" d="${iconPath(key)}"/></svg>`;

// Labelled by default (title + aria-label); pass decorative when visible text already names it.
export function icon(key, { size = 24, color = '', label = iconTip(key), decorative = false, cls = '' } = {}) {
  const a11y = decorative ? 'aria-hidden="true"' : `role="img" title="${esc(label)}" aria-label="${esc(label)}"`;
  return `<span class="icon ${cls}" ${a11y} style="width:${size}px;height:${size}px${color ? `;color:${color}` : ''}">${iconSVG(key, size)}</span>`;
}

// Engine action labels ("bet 2", "no mus", "declare pares" …) and lance names to icon keys.
const ACTION = { mus: 'mus', 'no mus': 'nomus', pass: 'paso', bet: 'envido', raise: 'raise', ordago: 'ordago', call: 'quiero', fold: 'noquiero' };
export const actionIcon = label => ACTION[String(label).split(' · ')[0].replace(/\s\d+$/, '')] || null;
export const lanceIcon = lance => ({ grande: 'grande', chica: 'chica', pares: 'pares', juego: 'juego', punto: 'juego' })[lance] || null;

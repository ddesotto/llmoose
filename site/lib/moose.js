// The moose mark (26x22 px art) and card badge (32x30), drawn at an integer scale.
import { esc } from './format.js';

const SIZE = { mark: [26, 22], card: [32, 30] };
export function moose({ variant = 'mark', scale = 2, label = '' } = {}) {
  const [w, h] = SIZE[variant] || SIZE.mark, s = Math.max(1, Math.round(scale));
  return `<img class="moose" src="/assets/img/moose-${variant === 'card' ? 'card' : 'mark'}.svg" width="${w * s}" height="${h * s}" alt="${esc(label)}"${label ? '' : ' aria-hidden="true"'}>`;
}

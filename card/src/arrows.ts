// The arrows of the back: one per move worth showing, coloured by Stockfish's verdict, as wide as Maia-3 finds the move
// likely, with the numbers of both on it. Maia-3's moves have an outline.
import { parseSquare } from 'chessops/util';
import type { Color } from 'chessops/types';
import { gameMove, MoveInfo, MoveNode } from './moves';

export type Kind = 'good' | 'bad' | 'neutral';

export interface Arrow {
  uci: string;
  nag: number;
  info: MoveInfo;
  /** Whether Maia-3 expects it. */
  maia: boolean;
  /** Whether it was played in the game: its arrow is dashed. */
  game?: boolean;
  /** Whether it is a threat, whose arrow is striped. */
  threat?: boolean;
}

/** Whose moves are shown. */
export interface Shown {
  sf: boolean;
  maia: boolean;
  /** Also what the side that is not to move threatens. */
  threats: boolean;
}

/** A move of the side that is not to move which would win something now. `expected`: by Maia-3. */
export interface Threat extends LiveMove {
  expected: boolean;
}

/** A move as the add-on's live search reports it. */
export interface LiveMove {
  uci: string;
  san: string;
  nag: number;
  cp: number | null;
  mate: number | null;
  info: MoveInfo;
}

const BAD = [2, 4, 6];
const GOOD = [1, 3, 5, 7];
const GLYPH: Record<number, string> = { 1: '!', 2: '?', 3: '!!', 4: '??', 5: '!?', 6: '?!', 7: '□' };

export function kindOf(nag: number): Kind {
  return GOOD.indexOf(nag) >= 0 ? 'good' : BAD.indexOf(nag) >= 0 ? 'bad' : 'neutral';
}

/** The arrows at `node`: the moves Stockfish finds good and those Maia-3 expects (`replies`, or what the file knows until
 * those arrive), as `shown` says; and always the game's mistake and the moves played during this review. The colour is
 * Stockfish's verdict. On your turn that is the file's for a move it marks, as the front was judged by it. */
export function arrowsAt(
  node: MoveNode,
  mistake: MoveNode,
  played: Set<string>,
  live: LiveMove[],
  replies: LiveMove[] = [],
  shown: Pick<Shown, 'sf' | 'maia'> = { sf: true, maia: true },
): Arrow[] {
  const all = new Map<string, { nag: number; info: MoveInfo; good: boolean; marked: boolean }>();
  const theirs = node.turn !== mistake.parent!.turn;
  const expected = new Set(replies.map(m => m.uci));
  for (const c of node.children) {
    const nag = c.nags.find(n => GLYPH[n]) || 0;
    all.set(c.uci!, { nag, info: c.info, good: kindOf(nag) === 'good', marked: nag !== 0 });
  }
  const merge = (m: LiveMove, searched: boolean) => {
    const known = all.get(m.uci) || { nag: 0, info: {}, good: false, marked: false };
    const filed = !theirs && known.marked;
    // The quick search behind `replies` is no deeper than the file's: its numbers would contradict the file's mark.
    known.info = filed && !searched ? { ...m.info, ...known.info } : { ...known.info, ...m.info };
    if (!filed) {
      known.nag = m.nag;
      if (searched) known.good = kindOf(m.nag) === 'good';
    }
    all.set(m.uci, known);
  };
  for (const m of replies) merge(m, false);
  for (const m of live) merge(m, true); // the deeper search: it has the last word on a move both know
  for (const uci of played) if (!all.has(uci)) all.set(uci, { nag: 0, info: {}, good: false, marked: false });
  const game = gameMove(node)?.uci;
  const out: Arrow[] = [];
  for (const [uci, { nag, info, good }] of all) {
    const maia = shown.maia && (replies.length ? expected.has(uci) : info.maia === 1 || (info.p || 0) >= 0.1);
    const always = played.has(uci) || (node === mistake.parent && uci === mistake.uci);
    if (always || maia || (shown.sf && good)) out.push({ uci, nag, info, maia, ...(uci === game ? { game: true } : {}) });
  }
  return out;
}

/** The arrows of the threats, from the engines whose arrows are shown. They are striped, as they often
 * cross the arrows of the side to move in the same colour. */
export function threatArrows(threats: Threat[], shown: Shown): Arrow[] {
  if (!shown.threats) return [];
  const out: Arrow[] = [];
  for (const { uci, nag, info, mate, expected } of threats) {
    const good = shown.sf && kindOf(nag) === 'good';
    const maia = shown.maia && expected;
    const mates = mate ? { mate: Math.abs(mate) } : {};
    if (good || maia) out.push({ uci, nag, info: { ...info, ...mates }, maia, threat: true });
  }
  return out;
}

/** Stroke width, in squares: nearly in proportion to Maia-3's probability for the move at the mover's rating, so that a
 * move twice as likely looks it, with a little for the rarest and a limit for the most likely. Without a probability (a
 * move not judged yet, or a file without the numbers), one in between: that is not known to be rare. */
export function widthOf(p: number | undefined): number {
  return p === undefined ? 0.13 : Math.min(0.32, 0.05 + 0.43 * p);
}

/** The least width that shows the numbers when pointed at. */
const REACH = 0.24;

/** What a threat wins: a mate, win%, or pawns where the win% hardly moves any more. */
function gained(i: MoveInfo): string {
  if (i.mate) return '#' + i.mate;
  if (i.gain! < 5 && i.pawns) return '+' + i.pawns.toFixed(1) + ' pawns';
  return '+' + (i.gain! < 10 ? i.gain!.toFixed(1) : i.gain!.toFixed(0)) + '%';
}

export function labelLines(a: Arrow): [string, string] {
  const i = a.info;
  const win = (x: number) => (x < 10 ? x.toFixed(1) : x.toFixed(0)) + '%';
  const loss = i.loss === undefined ? '' : ' −' + win(i.loss);
  const p = i.p === undefined ? '' : ' ' + (i.p > 0 && i.p < 0.01 ? '<1' : Math.round(i.p * 100)) + '%';
  return [i.gain !== undefined ? 'SF ' + gained(i) : 'SF' + (i.sf || '–') + loss, 'M' + (i.maia || '–') + p];
}

function ends(uci: string): [number, number] {
  const from = parseSquare(uci.slice(0, 2))!;
  let to = parseSquare(uci.slice(2, 4))!;
  // Castling is written king takes rook; the arrow goes where the king goes.
  if (['e1h1', 'e1a1', 'e8h8', 'e8a8'].indexOf(uci) >= 0) to = from + (to > from ? 2 : -2);
  return [from, to];
}

const NS = 'http://www.w3.org/2000/svg';

function svg(tag: string, attrs: Record<string, string | number>): SVGElement {
  const el = document.createElementNS(NS, tag);
  for (const k of Object.keys(attrs)) el.setAttribute(k, String(attrs[k]));
  return el;
}

/** Stripes of the arrow's colour, at 45° to the arrow (`angle`, in degrees). */
function stripes(id: string, kind: Kind, angle: number): SVGElement {
  const size = 0.12;
  const pattern = svg('pattern', {
    ...{ id, patternUnits: 'userSpaceOnUse', width: size, height: size },
    patternTransform: `rotate(${(angle + 45).toFixed(1)})`,
  });
  pattern.appendChild(svg('rect', { class: 'kr-stripe-gap', width: size, height: size }));
  pattern.appendChild(svg('rect', { class: 'kr-stripe-' + kind, width: 0.07, height: size }));
  return pattern;
}

export function draw(layer: SVGElement, arrows: Arrow[], orientation: Color): void {
  layer.textContent = '';
  const xy = (sq: number): [number, number] => {
    const f = sq & 7;
    const r = sq >> 3;
    return orientation === 'white' ? [f + 0.5, 7.5 - r] : [7.5 - f, r + 0.5];
  };
  const labels = svg('g', {});
  const taken: [number, number][] = [];
  // Long arrows first, then wide ones, so that the others stay visible on top of them.
  const length = (a: Arrow) => {
    const [[x1, y1], [x2, y2]] = ends(a.uci).map(xy);
    return Math.hypot(x2 - x1, y2 - y1);
  };
  const sorted = arrows
    .map(a => ({ a, kind: kindOf(a.nag) }))
    .sort((x, y) => length(y.a) - length(x.a) || widthOf(y.a.info.p) - widthOf(x.a.info.p));
  for (const { a, kind } of sorted) {
    const [from, to] = ends(a.uci);
    const [x1, y1] = xy(from);
    const [x2, y2] = xy(to);
    const len = Math.hypot(x2 - x1, y2 - y1);
    const ux = (x2 - x1) / len;
    const uy = (y2 - y1) / len;
    const w = widthOf(a.info.p);
    /** An arrow of that width, `grow` larger on every side. */
    const shape = (cls: string, width: number, grow = 0) => {
      const head = width * 1.9 + grow * 2.4;
      const tx = x2 + ux * grow * 1.6;
      const ty = y2 + uy * grow * 1.6;
      const bx = tx - ux * head;
      const by = ty - uy * head;
      const sx = x1 + ux * (0.2 - grow);
      const sy = y1 + uy * (0.2 - grow);
      const h = width / 2 + grow;
      const H = width * 1.25 + grow * 1.8;
      const pts = [
        [sx - uy * h, sy + ux * h],
        [bx - uy * h, by + ux * h],
        [bx - uy * H, by + ux * H],
        [tx, ty],
        [bx + uy * H, by - ux * H],
        [bx + uy * h, by - ux * h],
        [sx + uy * h, sy - ux * h],
      ];
      const points = pts.map(p => p[0].toFixed(3) + ',' + p[1].toFixed(3)).join(' ');
      return svg('polygon', { class: 'kr-arrow ' + cls, 'data-uci': a.uci, points });
    };
    const arrow = svg('g', { class: 'kr-arrow-group' });
    if (a.game) {
      // Dashes from the head back to the start, so that the head is always whole.
      const id = 'kr-dashes-' + a.uci;
      const head = w * 1.9;
      const [bx, by] = [x2 - ux * head, y2 - uy * head];
      const mask = svg('mask', { id, maskUnits: 'userSpaceOnUse', x: -1, y: -1, width: 10, height: 10 });
      const line = (to: [number, number], attrs: Record<string, string | number>) =>
        mask.appendChild(svg('line', { x1: bx, y1: by, x2: to[0], y2: to[1], stroke: '#ffffff', ...attrs }));
      line([x1, y1], { 'stroke-width': 1, 'stroke-dasharray': '0 0.09 0.17 0' });
      line([x2 + ux * 0.2, y2 + uy * 0.2], { 'stroke-width': 2 });
      layer.appendChild(mask);
      arrow.setAttribute('mask', `url(#${id})`);
    }
    arrow.appendChild(shape('kr-arrow-reach', Math.max(w, REACH)));
    if (a.maia) arrow.appendChild(shape('kr-arrow-maia', w, 0.03));
    const body = shape('kr-arrow-' + kind, w);
    if (a.threat) {
      const id = 'kr-stripes-' + a.uci;
      arrow.appendChild(stripes(id, kind, (Math.atan2(uy, ux) * 180) / Math.PI));
      body.style.fill = `url(#${id})`;
    }
    arrow.appendChild(body);
    layer.appendChild(arrow);
    const [l1, l2] = labelLines(a);
    const bw = 0.14 + 0.092 * Math.max(l1.length, l2.length);
    const bh = 0.42;
    let cx = 0;
    let cy = 0;
    for (const t of [0.68, 0.45, 0.88, 0.25]) {
      cx = x1 + (x2 - x1) * t;
      cy = y1 + (y2 - y1) * t;
      if (!taken.some(([px, py]) => Math.abs(px - cx) < 0.85 && Math.abs(py - cy) < 0.44)) break;
    }
    cx = Math.min(8 - bw / 2, Math.max(bw / 2, cx));
    cy = Math.min(8 - bh / 2, Math.max(bh / 2, cy));
    taken.push([cx, cy]);
    const g = svg('g', { class: 'kr-arrow-label kr-arrow-label-' + kind, 'data-uci': a.uci });
    g.appendChild(svg('rect', { x: cx - bw / 2, y: cy - bh / 2, width: bw, height: bh, rx: 0.08 }));
    [l1, l2].forEach((text, i) => {
      const el = svg('text', { x: cx, y: cy - 0.035 + i * 0.18, 'text-anchor': 'middle' });
      el.textContent = text;
      g.appendChild(el);
    });
    labels.appendChild(g);
  }
  layer.appendChild(labels);
}

export function newLayer(): SVGElement {
  return svg('svg', { class: 'kr-arrows', viewBox: '0 0 8 8' });
}

/** Show the label of the arrow under the point (client coordinates), and no other. The arrows themselves take no
 *  pointer events, so the pieces under them can still be dragged. */
export function hover(layer: SVGElement, at: { x: number; y: number } | undefined): void {
  const m = at && (layer as SVGSVGElement).getScreenCTM();
  let uci: string | null = null;
  if (at && m) {
    const point = new DOMPoint(at.x, at.y).matrixTransform(m.inverse());
    // The last arrow drawn is the one on top. One that is only near the point counts when none is under it.
    for (const which of ['.kr-arrow-reach', '.kr-arrow:not(.kr-arrow-reach)'])
      layer.querySelectorAll<SVGPolygonElement>(which).forEach(p => {
        if (p.isPointInFill(point)) uci = p.getAttribute('data-uci');
      });
  }
  layer.querySelectorAll('.kr-arrow-label').forEach(l => l.classList.toggle('kr-show', l.getAttribute('data-uci') === uci));
}

// The arrows of the back: one per move worth showing, coloured by verdict, sized by how good or bad the move is, with
// Stockfish's and Maia-3's numbers on it.
import { parseSquare } from 'chessops/util';
import type { Color } from 'chessops/types';
import type { MoveInfo, MoveNode } from './moves';

export type Kind = 'good' | 'bad' | 'neutral';

export interface Arrow {
  uci: string;
  nag: number;
  info: MoveInfo;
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

/** The arrows at `node`, and the moves played during this review. On your turn they are the accepted moves and the
 * game's mistake; on the opponent's they are the moves Maia-3 expects (`replies`, or what the file knows until those
 * arrive). Either way the colour and the width are Stockfish's verdict. */
export function arrowsAt(
  node: MoveNode,
  mistake: MoveNode,
  played: Set<string>,
  live: LiveMove[],
  replies: LiveMove[] = [],
): Arrow[] {
  const out = new Map<string, Arrow>();
  const theirs = node.turn !== mistake.parent!.turn;
  const expected = new Set(replies.map(m => m.uci));
  const wanted = (uci: string, nag: number, info: MoveInfo) => {
    if (played.has(uci)) return true;
    if (!theirs) return kindOf(nag) === 'good';
    return replies.length ? expected.has(uci) : info.maia === 1 || (info.p || 0) >= 0.1;
  };
  for (const c of node.children) {
    const nag = c.nags.find(n => GLYPH[n]) || 0;
    if (c === mistake || wanted(c.uci!, nag, c.info)) out.set(c.uci!, { uci: c.uci!, nag, info: c.info });
  }
  // The live search is the deeper one: it has the last word on a move both know.
  for (const m of [...replies, ...live]) {
    const known = out.get(m.uci);
    if (known) {
      known.info = { ...known.info, ...m.info };
      if (theirs) known.nag = m.nag;
    } else if (wanted(m.uci, m.nag, m.info)) out.set(m.uci, { uci: m.uci, nag: m.nag, info: m.info });
  }
  for (const uci of played) if (!out.has(uci)) out.set(uci, { uci, nag: 0, info: {} });
  return [...out.values()];
}

/** Stroke width, in squares. A mistake grows with what it loses, a good move with how little it loses. */
export function widthOf(kind: Kind, loss: number | undefined): number {
  if (kind === 'neutral' || loss === undefined) return 0.15;
  if (kind === 'bad') return 0.15 + 0.13 * Math.min(loss, 30) / 30;
  return 0.25 - 0.1 * Math.min(loss, 5) / 5;
}

export function labelLines(a: Arrow): [string, string] {
  const i = a.info;
  const loss = i.loss === undefined ? '' : ' −' + (i.loss < 10 ? i.loss.toFixed(1) : i.loss.toFixed(0)) + '%';
  const p = i.p === undefined ? '' : ' ' + (i.p > 0 && i.p < 0.01 ? '<1' : Math.round(i.p * 100)) + '%';
  return ['SF' + (i.sf || '–') + loss, 'M' + (i.maia || '–') + p];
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

export function draw(layer: SVGElement, arrows: Arrow[], orientation: Color): void {
  layer.textContent = '';
  const xy = (sq: number): [number, number] => {
    const f = sq & 7;
    const r = sq >> 3;
    return orientation === 'white' ? [f + 0.5, 7.5 - r] : [7.5 - f, r + 0.5];
  };
  const labels = svg('g', {});
  const taken: [number, number][] = [];
  // Wide arrows first, so the narrow ones stay visible on top of them.
  const sorted = arrows
    .map(a => ({ a, kind: kindOf(a.nag) }))
    .sort((x, y) => widthOf(y.kind, y.a.info.loss) - widthOf(x.kind, x.a.info.loss));
  for (const { a, kind } of sorted) {
    const [from, to] = ends(a.uci);
    const [x1, y1] = xy(from);
    const [x2, y2] = xy(to);
    const len = Math.hypot(x2 - x1, y2 - y1);
    const ux = (x2 - x1) / len;
    const uy = (y2 - y1) / len;
    const w = widthOf(kind, a.info.loss);
    const head = w * 1.9;
    const bx = x2 - ux * head;
    const by = y2 - uy * head;
    const sx = x1 + ux * 0.2;
    const sy = y1 + uy * 0.2;
    const h = w / 2;
    const H = w * 1.25;
    const pts = [
      [sx - uy * h, sy + ux * h],
      [bx - uy * h, by + ux * h],
      [bx - uy * H, by + ux * H],
      [x2, y2],
      [bx + uy * H, by - ux * H],
      [bx + uy * h, by - ux * h],
      [sx + uy * h, sy - ux * h],
    ];
    layer.appendChild(
      svg('polygon', {
        class: 'kr-arrow kr-arrow-' + kind,
        'data-uci': a.uci,
        points: pts.map(p => p[0].toFixed(3) + ',' + p[1].toFixed(3)).join(' '),
      }),
    );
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
    // The last arrow drawn is the one on top.
    layer.querySelectorAll<SVGPolygonElement>('.kr-arrow').forEach(p => {
      if (p.isPointInFill(point)) uci = p.getAttribute('data-uci');
    });
  }
  layer.querySelectorAll('.kr-arrow-label').forEach(l => l.classList.toggle('kr-show', l.getAttribute('data-uci') === uci));
}

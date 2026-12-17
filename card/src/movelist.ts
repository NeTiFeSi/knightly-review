// The annotated game as a move list in the manner of a Lichess study: the game in two columns, its comments and
// variations in blocks between the rows.
import { MoveNode, splitSummaries } from './moves';

const GLYPHS: Record<number, [string, string]> = {
  1: ['!', 'good'],
  2: ['?', 'mistake'],
  3: ['!!', 'brilliant'],
  4: ['??', 'blunder'],
  5: ['!?', 'interesting'],
  6: ['?!', 'dubious'],
  7: ['□', 'singular'],
};

export function glyph(node: MoveNode): [string, string] | undefined {
  for (const n of node.nags) if (GLYPHS[n]) return GLYPHS[n];
  return undefined;
}

export function label(node: MoveNode): string {
  const g = glyph(node);
  return node.san! + (g ? g[0] : '');
}

function h(tag: string, cls: string, text?: string): HTMLElement {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

export function writeMoves(
  into: HTMLElement,
  root: MoveNode,
  mistake: MoveNode,
  links: Map<MoveNode, HTMLElement>,
  format: (node: MoveNode) => string,
  onClick: (node: MoveNode) => void,
): void {
  into.textContent = '';
  links.clear();

  const link = (node: MoveNode, cls: string): HTMLElement => {
    const g = glyph(node);
    const el = h('span', cls + ' kr-move' + (g ? ' kr-nag-' + g[1] : '') + (node === mistake ? ' kr-puzzle-move' : ''));
    const san = h('span', 'kr-san', node.san);
    if (g) san.appendChild(h('span', 'kr-glyph', g[0]));
    el.appendChild(san);
    if (node.eval) el.appendChild(h('span', 'kr-ev', format(node)));
    el.addEventListener('click', () => onClick(node));
    links.set(node, el);
    return el;
  };
  /** A game summary as a box of its own; the move its turning point names is a link to it. */
  const summary = (title: string, items: string[]): HTMLElement => {
    const box = h('div', 'kr-summary');
    box.appendChild(h('div', 'kr-summary-title', title));
    for (const item of items) {
      const line = box.appendChild(h('div', 'kr-summary-item', item));
      const m = /^Turning point: (\d+)(\.\.\.|\.)/.exec(item);
      if (!m) continue;
      const ply = 2 * parseInt(m[1], 10) - (m[2] === '.' ? 1 : 0);
      let target = root.children[0];
      while (target && target.ply < ply) target = target.children[0];
      if (!target || target.ply !== ply) continue;
      const to = target;
      line.classList.add('kr-summary-link');
      line.addEventListener('click', () => onClick(to));
    }
    return box;
  };
  const number = (node: MoveNode) => Math.ceil(node.ply / 2) + (node.turn === 'black' ? '.' : '…');

  /** One variation, starting with `first`: moves in running text, its own side lines as nested blocks. */
  const variation = (first: MoveNode): HTMLElement => {
    const box = h('div', 'kr-var');
    let line = h('div', 'kr-var-line');
    box.appendChild(line);
    let node: MoveNode | undefined = first;
    let siblings: MoveNode[] = [];
    let numbered = true;
    while (node) {
      if (node.turn === 'black' || numbered) line.appendChild(h('span', 'kr-num', number(node)));
      line.appendChild(link(node, 'kr-inline'));
      numbered = false;
      if (node.comment) {
        line.appendChild(h('span', 'kr-comment', node.comment));
        numbered = true;
      }
      if (siblings.length) {
        for (const s of siblings) box.appendChild(variation(s));
        line = h('div', 'kr-var-line');
        box.appendChild(line);
        numbered = true;
      }
      siblings = node.children.slice(1);
      node = node.children[0];
    }
    if (!line.childNodes.length) line.remove();
    return box;
  };

  const opening = splitSummaries(root.comment);
  if (opening.text) into.appendChild(h('div', 'kr-note', opening.text));
  for (const s of opening.summaries) into.appendChild(summary(s.title, s.items));
  let row: HTMLElement | undefined;
  for (let at = root; at.children.length; at = at.children[0]) {
    const [node, ...rest] = at.children;
    const white = node.turn === 'black';
    if (white || !row) {
      row = h('div', 'kr-row');
      row.appendChild(h('span', 'kr-index', String(Math.ceil(node.ply / 2))));
      if (!white) row.appendChild(h('span', 'kr-cell kr-gap', '…'));
      into.appendChild(row);
    }
    row.appendChild(link(node, 'kr-cell'));
    if (node.comment || rest.length) {
      if (white && node.children.length) row.appendChild(h('span', 'kr-cell kr-gap', '…'));
      const aside = h('div', 'kr-aside');
      const said = splitSummaries(node.comment);
      if (said.text) aside.appendChild(h('div', 'kr-note', said.text));
      for (const s of said.summaries) aside.appendChild(summary(s.title, s.items));
      for (const alt of rest) aside.appendChild(variation(alt));
      into.appendChild(aside);
      row = undefined;
    } else if (!white) row = undefined;
  }
}

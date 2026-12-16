// The annotated game as a tree of moves, and what the card asks of it. No DOM.
import { Chess } from 'chessops/chess';
import { makeFen } from 'chessops/fen';
import { Node, PgnNodeData, parseComment, parsePgn, startingPosition } from 'chessops/pgn';
import { makeSanAndPlay, parseSan } from 'chessops/san';
import type { Color, Move } from 'chessops/types';
import { makeUci } from 'chessops/util';
import type { Evaluation } from './eval';

export interface MoveNode {
  /** FEN of the position after the move (the start position for the root). */
  fen: string;
  turn: Color;
  check: boolean;
  /** 1 = White's first move; 0 = the root. */
  ply: number;
  san?: string;
  uci?: string;
  move?: Move;
  nags: number[];
  comment: string;
  eval?: Evaluation;
  info: MoveInfo;
  parent?: MoveNode;
  children: MoveNode[];
}

/** The `[%kr …]` numbers of a move; `wdl` is Maia-3's expected score for White in the position after it. */
export interface MoveInfo {
  sf?: number;
  loss?: number;
  maia?: number;
  p?: number;
  wdl?: number;
  /** 1: the move has its expected / unexpected / playable comment. */
  why?: number;
}

export function parseInfo(text: string): MoveInfo {
  const out: Record<string, number> = {};
  const m = /\[%kr([^\]]*)\]/.exec(text);
  for (const [, k, v] of (m ? m[1] : '').matchAll(/(\w+)=([\d.eE+-]+)/g)) out[k] = parseFloat(v);
  return out;
}

export interface AnnotatedGame {
  headers: Map<string, string>;
  root: MoveNode;
}

export function parseGame(pgn: string): AnnotatedGame | undefined {
  const g = parsePgn(pgn)[0];
  if (!g) return undefined;
  const start = startingPosition(g.headers);
  if (start.isErr || !(start.value instanceof Chess)) return undefined;
  const pos = start.value;
  const root: MoveNode = {
    fen: makeFen(pos.toSetup()),
    turn: pos.turn,
    check: pos.isCheck(),
    ply: (pos.fullmoves - 1) * 2 + (pos.turn === 'white' ? 0 : 1),
    nags: [],
    comment: (g.comments || []).join(' ').replace(/\[%[^\]]*\]/g, ' ').replace(/\s+/g, ' ').trim(),
    info: {},
    children: [],
  };
  build(g.moves, root, pos);
  return root.children.length ? { headers: g.headers, root } : undefined;
}

function build(src: Node<PgnNodeData>, parent: MoveNode, pos: Chess): void {
  for (const child of src.children) {
    const p = pos.clone();
    const move = parseSan(p, child.data.san);
    if (!move) continue;
    const san = makeSanAndPlay(p, move);
    const parsed = parseComment((child.data.comments || []).join(' '));
    const node: MoveNode = {
      fen: makeFen(p.toSetup()),
      turn: p.turn,
      check: p.isCheck(),
      ply: parent.ply + 1,
      san,
      uci: makeUci(move),
      move,
      nags: child.data.nags ? child.data.nags.slice() : [],
      comment: parsed.text.replace(/\[%[^\]]*\]/g, ' ').replace(/\s+/g, ' ').trim(),
      eval: parsed.evaluation,
      info: parseInfo((child.data.comments || []).join(' ')),
      parent,
      children: [],
    };
    parent.children.push(node);
    build(child, node, p as Chess);
  }
}

/** The move of the game at `ply` (the card's cloze number), or undefined. */
export function mistakeAt(game: AnnotatedGame, ply: number): MoveNode | undefined {
  let n: MoveNode | undefined = game.root;
  while (n && n.ply < ply) n = n.children[0];
  return n && n.ply === ply && n.parent ? n : undefined;
}

/** The NAGs of the ! family: !, !!, !? and □. */
const GOOD = [1, 3, 5, 7];

/** The answers to the card: the variations beside the mistake that carry a ! mark. */
export function answers(mistake: MoveNode): MoveNode[] {
  return mistake.parent!.children.filter(c => c !== mistake && c.nags.some(n => GOOD.indexOf(n) >= 0));
}

export type Verdict = 'right' | 'played' | 'wrong';

export function check(mistake: MoveNode, move: Move): Verdict {
  const uci = makeUci(move);
  if (answers(mistake).some(c => c.uci === uci)) return 'right';
  return uci === mistake.uci ? 'played' : 'wrong';
}

// The annotated game as a tree of moves, and what the card asks of it. No DOM.
import { Chess } from 'chessops/chess';
import { makeFen } from 'chessops/fen';
import { Node, PgnNodeData, parseComment, parsePgn, startingPosition } from 'chessops/pgn';
import { parseSan } from 'chessops/san';
import type { Color, Move } from 'chessops/types';
import { makeUci } from 'chessops/util';
import type { Evaluation } from './eval';
import { kindOf } from './nags';
import { Made, make } from './position';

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
  /** Seconds the mover had left after the move. */
  clock?: number;
  info: MoveInfo;
  parent?: MoveNode;
  children: MoveNode[];
  /** Whether it was played in the game. */
  played?: boolean;
}

/** The `[%kr …]` numbers of a move; `wdl` is Maia-3's expected score for White in the position after it. */
export interface MoveInfo {
  sf?: number;
  loss?: number;
  /** Of a threat: the win% it would gain. */
  gain?: number;
  pawns?: number;
  /** The moves to the mate it threatens. */
  mate?: number;
  maia?: number;
  p?: number;
  /** The rating above the player's from which Maia-3 expects the move most; 0: at none, and it is rare at all of them;
   * -1: neither (core/knightly/reach.py). */
  from?: number;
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
  /** The ply of the last move that was played. The main line goes on after it when moves were added there. */
  last: number;
}

/** How many moves of a main line were played, from the comments of all of them: those added after the game's last move
 * follow it in the file (`moveinfo.played` in core/knightly, which has the reasons). */
export function playedOf(comments: string[]): number {
  for (const tells of [/\[%end\]/, /After\s+the\s+game:\s+(Win|Loss|Draw|Unfinished)\b[^•]*?,\s+\d+\s+moves\s+\(/]) {
    const at = comments.map(c => tells.test(c)).lastIndexOf(true);
    if (at >= 0) return at + 1;
  }
  return comments.length;
}

/** `last`: the ply of the game's last move, when known. */
export function parseGame(pgn: string, last?: number): AnnotatedGame | undefined {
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
    comment: wordsOf((g.comments || []).join(' ')),
    info: {},
    children: [],
  };
  build(g.moves, root, pos);
  if (!root.children.length) return undefined;
  const line: MoveNode[] = [];
  for (let n = root.children[0]; n; n = n.children[0]) line.push(n);
  const comments: string[] = [];
  for (let n = g.moves.children[0]; n; n = n.children[0]) comments.push((n.data.comments || []).join(' '));
  const end = last ?? root.ply + playedOf(comments.slice(0, line.length));
  for (const n of line) if (n.ply <= end) n.played = true;
  return { headers: g.headers, root, last: end };
}

function build(src: Node<PgnNodeData>, parent: MoveNode, pos: Chess): void {
  for (const child of src.children) {
    const p = pos.clone();
    const move = parseSan(p, child.data.san);
    if (!move) continue;
    const comment = (child.data.comments || []).join(' ');
    const parsed = parseComment(comment);
    const node = addMove(parent, make(p, move), {
      nags: child.data.nags ? child.data.nags.slice() : [],
      comment: wordsOf(parsed.text),
      eval: parsed.evaluation,
      clock: parsed.clock,
      info: parseInfo(comment),
    });
    build(child, node, p);
  }
}

/** A comment without its commands (`[%eval …]`, `[%kr …]`, …). */
const wordsOf = (comment: string): string =>
  comment
    .replace(/\[%[^\]]*\]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

export function addMove(parent: MoveNode, made: Made, said: Partial<MoveNode> = {}): MoveNode {
  const node = { ...made, ply: parent.ply + 1, nags: [], comment: '', info: {}, parent, children: [], ...said };
  parent.children.push(node);
  return node;
}

/** The line that leads to `node`, from the start of the game, with it. */
export function lineTo(node: MoveNode): MoveNode[] {
  const out = [node];
  while (out[0].parent) out.unshift(out[0].parent);
  return out;
}

/** Its moves, in UCI. */
export const pathTo = (node: MoveNode): string[] =>
  lineTo(node)
    .slice(1)
    .map(n => n.uci!);

/** Its positions, oldest first. */
export const fensTo = (node: MoveNode): string[] => lineTo(node).map(n => n.fen);

/** A PGN time control with a clock ("600+5"), in seconds. */
export function timeControl(header: string): { base: number; increment: number } | undefined {
  const m = /^(\d+)(?:\+(\d+))?$/.exec(header.trim());
  return m ? { base: +m[1], increment: +(m[2] || 0) } : undefined;
}

/** The move of the game at `ply` (the card's cloze number), or undefined. */
export function mistakeAt(game: AnnotatedGame, ply: number): MoveNode | undefined {
  let n: MoveNode | undefined = game.root;
  while (n && n.ply < ply) n = n.children[0];
  return n && n.ply === ply && n.parent ? n : undefined;
}

/** The move played in the game from the position after `node`; undefined in a variation and at the end of the game. */
export function gameMove(node: MoveNode): MoveNode | undefined {
  return node.children.find(c => c.played);
}

/** The answers to the card: the variations beside the mistake that carry a ! mark. */
export function answers(mistake: MoveNode): MoveNode[] {
  return mistake.parent!.children.filter(c => c !== mistake && c.nags.some(n => kindOf(n) === 'good'));
}

/** The message for a good move, by who would find it; empty when that is nothing special. */
export function praise(info: MoveInfo): string {
  if (info.from === undefined || info.from < 0) return '';
  if (!info.from) return info.sf === 1 ? 'Played like a machine!' : '';
  // "an 800", "an 1100", "an 1800"
  return 'Played like ' + (/^(8|11..$|18..$)/.test(String(info.from)) ? 'an ' : 'a ') + info.from + '!';
}

/** Lichess's accuracy of a move, in percent, from the win% it lost (core/knightly/measure.py). */
const accuracy = (loss: number) => Math.min(100, Math.max(1, 103.1668 * Math.exp(-0.04354 * loss) - 3.1669));

/** The message for how much more accurate `move` is than the one played in the game; empty when it is not, or when the
 * file doesn't say what they lose. */
export function gain(played: MoveInfo, move: MoveInfo): string {
  if (played.loss === undefined || move.loss === undefined) return '';
  const more = Math.round(accuracy(move.loss) - accuracy(played.loss));
  return more > 0 ? '+' + more + '% accuracy' : '';
}

export type Verdict = 'right' | 'played' | 'wrong';

export function check(mistake: MoveNode, move: Move): Verdict {
  const uci = makeUci(move);
  if (answers(mistake).some(c => c.uci === uci)) return 'right';
  return uci === mistake.uci ? 'played' : 'wrong';
}

/** The seconds each player has left in the position after `node`, as far as the PGN says; undefined when it says
 * nothing about the game's clocks. */
export function clocksAt(game: AnnotatedGame, node: MoveNode): Record<Color, number> | undefined {
  let timed = false;
  for (let n = game.root.children[0]; n && !timed; n = n.children[0]) timed = n.clock !== undefined;
  if (!timed) return undefined;
  const base = parseFloat(game.headers.get('TimeControl') || '');
  const out: Partial<Record<Color, number>> = {};
  for (let n: MoveNode | undefined = node; n && n.parent; n = n.parent) {
    const mover = n.parent.turn;
    if (out[mover] === undefined && n.clock !== undefined) out[mover] = n.clock;
  }
  return { white: out.white ?? (base || 0), black: out.black ?? (base || 0) };
}

export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const two = (n: number) => String(n).padStart(2, '0');
  if (s >= 3600) return Math.floor(s / 3600) + ':' + two(Math.floor((s % 3600) / 60)) + ':' + two(s % 60);
  return Math.floor(s / 60) + ':' + two(s % 60);
}

const SUMMARY = /(Before the game|After the game):/;

/** A comment's own words, and the game summaries in it, each as a title and its lines. */
export function splitSummaries(comment: string): { text: string; summaries: { title: string; items: string[] }[] } {
  const parts = comment.split(SUMMARY);
  const summaries = [];
  for (let i = 1; i < parts.length; i += 2)
    summaries.push({
      title: parts[i],
      items: parts[i + 1]
        .split(' • ')
        .map(x => x.trim())
        .filter(x => x),
    });
  return { text: parts[0].trim(), summaries };
}

/** How the front went, for the grade the back suggests. */
export interface Progress {
  /** Wrong moves tried before the first good one. */
  wrong: number;
  /** Whether the hint was asked for before the first good move. */
  hinted: boolean;
  /** The good moves found (UCI), in order. */
  found: string[];
  /** How many of them were found before any hint. */
  unaided: number;
}

export const fresh = (): Progress => ({ wrong: 0, hinted: false, found: [], unaided: 0 });

export function tried(p: Progress, uci: string, right: boolean, hintSeen: boolean): Progress {
  if (!right) return p.found.length ? p : { ...p, wrong: p.wrong + 1 };
  if (p.found.includes(uci)) return p;
  return { ...p, found: [...p.found, uci], unaided: p.unaided + (hintSeen ? 0 : 1) };
}

/** Anki's ease: 1 Again (no good move, or only after wrong tries), 2 Hard (with the hint), 3 Good (one good move
 * without it), 4 Easy (more than one). */
export function easeOf(p: Progress): 1 | 2 | 3 | 4 {
  if (!p.found.length || p.wrong) return 1;
  if (p.hinted) return 2;
  return p.unaided > 1 ? 4 : 3;
}

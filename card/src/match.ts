// A game played out against Maia-3: the moves, the clocks and how it ends. No DOM and no engines.
import { Chess } from 'chessops/chess';
import { makeFen, parseFen } from 'chessops/fen';
import { makeSanAndPlay } from 'chessops/san';
import type { Color, Move } from 'chessops/types';
import { makeUci, parseUci } from 'chessops/util';
import type { Evaluation } from 'chessops/pgn';
import { AnnotatedGame, clocksAt, MoveNode } from './moves';
import type { BoardNode } from './board';

const FIRST_MOVE_BONUS = 10; // seconds more for whoever moves first: taking the position in

export interface Ply extends BoardNode {
  san: string;
  uci: string;
  nag: number;
  eval?: Evaluation;
  /** Seconds each side had before the move, to give back when it is taken back. */
  left: Record<Color, number> | null;
}

export function timeControl(header: string): { base: number; increment: number } {
  const m = /^(\d+)(?:\+(\d+))?$/.exec(header.trim());
  return m ? { base: +m[1], increment: +(m[2] || 0) } : { base: 0, increment: 0 };
}

export class Match {
  readonly plies: Ply[] = [];
  /** Seconds each side has, null for a game without a time control. */
  left: Record<Color, number> | null = null;
  resigned = false;
  flagged = false;
  private readonly increment: number;
  private readonly before: string[] = [];

  constructor(
    game: AnnotatedGame,
    private readonly start: MoveNode,
    readonly mine: Color,
  ) {
    for (let n = start.parent; n; n = n.parent) this.before.unshift(n.fen);
    const tc = timeControl(game.headers.get('TimeControl') || '');
    this.increment = tc.increment;
    if (tc.base) {
      const then = clocksAt(game, start);
      this.left = { white: then?.white ?? tc.base, black: then?.black ?? tc.base };
      this.left[start.turn] += FIRST_MOVE_BONUS;
    }
  }

  get node(): BoardNode {
    return this.plies[this.plies.length - 1] || this.start;
  }

  get firstPly(): number {
    return this.start.ply;
  }

  /** The positions up to the current one, oldest first. */
  fens(): string[] {
    return [...this.before, this.start.fen, ...this.plies.map(p => p.fen)];
  }

  /** Make `move`, which took `seconds` off the mover's clock. */
  push(move: Move, seconds: number): Ply {
    const pos = Chess.fromSetup(parseFen(this.node.fen).unwrap()).unwrap();
    const mover = pos.turn;
    const left = this.left && { ...this.left };
    if (this.left) this.left[mover] = Math.max(0, this.left[mover] - seconds) + this.increment;
    const san = makeSanAndPlay(pos, move);
    const ply: Ply = {
      fen: makeFen(pos.toSetup()),
      turn: pos.turn,
      check: pos.isCheck(),
      move,
      san,
      uci: makeUci(move),
      nag: 0,
      left,
    };
    this.plies.push(ply);
    return ply;
  }

  /** Take `seconds` off the clock of the side to move, which makes no move any more. */
  spend(seconds: number): void {
    const turn = this.node.turn;
    if (this.left) this.left = { ...this.left, [turn]: Math.max(0, this.left[turn] - seconds) };
  }

  /** Whether the player has made a move to take back, and has not resigned. */
  get canTakeBack(): boolean {
    return !this.resigned && this.plies.some(p => p.turn !== this.mine);
  }

  /** Takes back the player's last move and whatever followed it, with the clocks. Nothing if there is none to take back. */
  takeBack(): void {
    if (!this.canTakeBack) return;
    let ply: Ply | undefined;
    do {
      ply = this.plies.pop()!;
    } while (ply.turn === this.mine);
    this.left = ply.left;
    this.flagged = false;
  }

  /** How the game ended, for the player; empty while it goes on. */
  over(): string {
    if (this.resigned) return 'You resigned.';
    if (this.flagged) return this.node.turn === this.mine ? 'You ran out of time.' : 'Maia-3 ran out of time. You won.';
    const pos = Chess.fromSetup(parseFen(this.node.fen).unwrap()).unwrap();
    if (pos.isCheckmate()) return pos.turn === this.mine ? 'Checkmate. Maia-3 won.' : 'Checkmate. You won.';
    if (pos.isStalemate()) return 'Draw: stalemate.';
    if (pos.isInsufficientMaterial()) return 'Draw: insufficient material.';
    if (pos.halfmoves >= 100) return 'Draw: fifty moves.';
    const key = (fen: string) => fen.split(' ').slice(0, 4).join(' ');
    const here = key(this.node.fen);
    if (this.fens().filter(f => key(f) === here).length >= 3) return 'Draw: threefold repetition.';
    return '';
  }
}

/** The win% points a move of the player's loses, against the best move, for the game to pause. */
export const PAUSE_LOSS = 20;

/** Whether a move that loses `loss` win% points pauses the game; a move Stockfish did not judge does not. */
export const pauses = (loss: number | undefined): boolean => loss !== undefined && loss >= PAUSE_LOSS;

/** How long Maia-3 takes over a move, in seconds: a share of what it has left, as a player would. */
export function thinkingTime(left: number | null, random: number): number {
  if (left === null) return 0.6;
  return Math.min((left / 40) * (0.4 + 1.2 * random), left / 5, 8);
}

/** A move drawn from how often players play each one. */
export function choose(policy: [string, number][], random: number): Move {
  let at = random;
  for (const [uci, p] of policy) {
    at -= p;
    if (at < 0) return parseUci(uci)!;
  }
  return parseUci(policy[0][0])!;
}

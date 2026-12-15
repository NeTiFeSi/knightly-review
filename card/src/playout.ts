// Play-out cards (#87): after the puzzle's first move (judged by the note's tree), the position is played out
// on the card. Maia-3 answers as a human of the card's rating would; Stockfish lite judges each of the user's moves
// against the best win% the user has had so far in this play-out. Pure logic: the engines come in as `Engines`.
//
// The play-out ends:
// - solved: the user reached the target number of moves without losing the advantage; or Maia-3 gives the user
//   at least `DECIDED` (the game is decided for humans of these ratings); or the user mates; or a draw that the
//   user's best win% allows;
// - failed: two judgements in a row found the user more than `range` below the best win% so far (one miss is
//   forgiven, as lite's false alarms come from tactics just past its horizon); or the user is mated; or a draw
//   the best win% doesn't allow.
//
// Before failing for a lost advantage (or a draw), lite looks again with `CONFIRM_NODES` at the position that set
// the best and at the ones the misses left. Its short searches are noisy, and the best is the highest of them:
// on 177 play-outs, all 8 failures were false, and 1 was left after the second look (audit on #87).
//
// On the first miss the card shows the move that kept the advantage (lite's best move where the user slipped), and
// the play-out goes on: a hint, as the first move's hints are (#87, open question 5).
import type { Color, Move } from 'chessops/types';
import { makeUci, parseUci } from 'chessops/util';
import { normalizeMove } from 'chessops/chess';
import { childFor, fenKey, KNode, positionOf } from './pgn';

/** Maia-3's value for the user at or above this: the game is decided for humans (spike of #87). */
export const DECIDED = 0.9;

/** Lite's nodes for the second look before a play-out fails: ten times a move's (about 4 s each on a phone). */
export const CONFIRM_NODES = 300000;

/** Lite's verdict at a position: the side to move's expected score (0..1), and its best move there (UCI). */
export interface Judgement {
  score: number;
  best?: string;
}

export interface Engines {
  /**
   * Stockfish lite at a fixed node count: the side to move's expected score (WDL: win + draw / 2), 0..1, with its
   * best move. A bare number (engines from before the hints) has no move to show. `nodes`: a deeper search than
   * the usual one (engines from before the second look ignore it).
   */
  judge(fen: string, nodes?: number): Promise<number | Judgement>;
  /**
   * Maia-3 for the side to move at `fen`: a move picked the way a human of `selfElo` would against `oppoElo`,
   * and its value head's expected score for that side. `prior`: earlier FENs, oldest first (up to 7 are used).
   */
  maia(fen: string, prior: string[], selfElo: number, oppoElo: number): Promise<{ uci: string; win: number }>;
}

/** `error`: the engines stopped mid-play. Not the user's doing, so it ends solved: the first move was accepted. */
export type EndReason = 'length' | 'decided' | 'mate' | 'draw' | 'lost' | 'mated' | 'gaveup' | 'error';

export interface End {
  status: 'solved' | 'failed';
  why: EndReason;
  /** Best win% the user had, and the user's win% at the end (lite's numbers). */
  best: number;
  now: number;
  /** Maia-3's value for the user, when it decided the game. */
  maia?: number;
  /** Draws: why the game is drawn. */
  draw?: string;
}

/** A slip the card showed a hint for: at `at` the user played `played`; `best` (UCI) kept the advantage. */
export interface Slip {
  at: KNode;
  played: KNode;
  best: string;
  /** The user's win% where the slip was played, and after it (lite's). */
  was: number;
  now: number;
}

export type Step =
  | { kind: 'reply'; reply: KNode; slip?: Slip }
  | { kind: 'end'; end: End; reply?: KNode };

const scoreOf = (j: number | Judgement): number => (typeof j === 'number' ? j : j.score);

export interface PlayOutOptions {
  engines: Engines;
  /** How far (0..1 of win%) below the best so far a move may leave the user. */
  range: number;
  /** User moves in the play-out, the puzzle's first move included, before it ends as solved. */
  moves: number;
  userElo: number;
  opponentElo: number;
  /** Show (and count) the better move on a slip: the card's `hints` setting. Default on. */
  hints?: boolean;
  /** A second look before failing has started: it takes a while. */
  onConfirm?: () => void;
}

/** Why the game is over at `node`, from `color`'s side: 1 won, 0.5 drawn, 0 lost; undefined if it goes on. */
function terminal(node: KNode, color: Color, seen: Map<string, number>): { score: number; draw?: string } | undefined {
  const pos = positionOf(node);
  if (pos.isCheckmate()) return { score: pos.turn === color ? 0 : 1 };
  if (pos.isStalemate()) return { score: 0.5, draw: 'Stalemate.' };
  if (pos.isInsufficientMaterial()) return { score: 0.5, draw: 'Draw: not enough material.' };
  if (pos.halfmoves >= 100) return { score: 0.5, draw: 'Draw by the fifty-move rule.' };
  if ((seen.get(fenKey(node.fen)) || 0) >= 3) return { score: 0.5, draw: 'Draw by threefold repetition.' };
  return undefined;
}

export class PlayOut {
  /** Position where the user is to move (while the play-out goes on). */
  cur: KNode;
  status: 'playing' | 'solved' | 'failed' = 'playing';
  end?: End;
  /** The best win% the user has had so far, by lite. */
  best = 0;
  /** User moves made, the puzzle's first move included. */
  played = 1;
  /** Judgements in a row that found the user below the range. */
  strikes = 0;
  /** The user's win% after their last move (lite's). */
  now = 0;
  /** The slips a hint was shown for (each counts as a hint). */
  readonly slips: Slip[] = [];
  /** Lite's best move for the user at `cur` and the user's win% there, from judging the opponent's reply. */
  private keep?: string;
  private atCur = 0;
  /** The position that set `best` (with the other side to move when it is the first one). */
  private bestAt: KNode;
  /** The position the user's last miss left, while `strikes`. */
  private missed?: KNode;
  /** Every node of the play-out after the first move, in order (replies and user moves). */
  readonly line: KNode[] = [];
  readonly userColor: Color;
  private readonly seen = new Map<string, number>();

  /** `first`: the user's first move, accepted by the note's tree (the opponent is to move there). */
  constructor(
    readonly first: KNode,
    private readonly o: PlayOutOptions,
  ) {
    this.cur = first;
    this.bestAt = first;
    this.userColor = first.turn === 'white' ? 'black' : 'white';
    for (let n: KNode | undefined = first; n; n = n.parent) this.count(n);
  }

  private count(n: KNode): void {
    const k = fenKey(n.fen);
    this.seen.set(k, (this.seen.get(k) || 0) + 1);
  }

  /** FENs before `node`, oldest first (Maia-3's history). */
  private prior(node: KNode): string[] {
    const out: string[] = [];
    for (let n = node.parent; n && out.length < 7; n = n.parent) out.unshift(n.fen);
    return out;
  }

  private finish(end: End, reply?: KNode): Step {
    this.status = end.status;
    this.end = end;
    return { kind: 'end', end, reply };
  }

  /**
   * A drawn or decided game after a move to `node` (by either side), or undefined if it goes on. Checked before
   * lite judges `node`: with no legal moves (mate, stalemate) Stockfish gives no WDL to read.
   */
  private async over(node: KNode): Promise<Step | undefined> {
    const t = terminal(node, this.userColor, this.seen);
    if (!t) return undefined;
    if (t.score === 1) return this.finish({ status: 'solved', why: 'mate', best: this.best, now: 1 });
    if (t.score === 0) return this.finish({ status: 'failed', why: 'mated', best: this.best, now: 0 });
    if (this.best - 0.5 > this.o.range) this.best = await this.confirmed(this.bestAt);
    const ok = this.best - 0.5 <= this.o.range;
    return this.finish({ status: ok ? 'solved' : 'failed', why: 'draw', best: this.best, now: 0.5, draw: t.draw });
  }

  /** The user's win% at `node` by the deeper search. */
  private async confirmed(node: KNode): Promise<number> {
    this.o.onConfirm?.();
    const score = scoreOf(await this.o.engines.judge(node.fen, CONFIRM_NODES));
    return node.turn === this.userColor ? score : 1 - score;
  }

  /** The user gives up: the play-out fails where it stands. */
  giveUp(): End {
    this.finish({ status: 'failed', why: 'gaveup', best: this.best, now: this.best });
    return this.end!;
  }

  /** The engines stopped: the play-out ends where it stands, without counting against the user. */
  stop(): End {
    this.finish({ status: 'solved', why: 'error', best: this.best, now: this.best });
    return this.end!;
  }

  /** Start: judge the position after the first move, then the opponent's reply. */
  async begin(): Promise<Step> {
    const done = await this.over(this.first);
    if (done) return done;
    this.best = 1 - scoreOf(await this.o.engines.judge(this.first.fen));
    if (this.played >= this.o.moves) return this.finish({ status: 'solved', why: 'length', best: this.best, now: this.best });
    return this.opponent(this.first, this.best);
  }

  /** The user's move at `cur`. Throws on an illegal move or when the play-out is over. */
  async play(move: Move): Promise<Step> {
    if (this.status !== 'playing') throw new Error('play-out is over');
    const pos = positionOf(this.cur);
    if (!pos.isLegal(move)) throw new Error('illegal move');
    const at = this.cur;
    const was = this.atCur;
    // lite's UCI castles e1g1; the tree's and the board's moves are king-takes-rook (e1h1)
    const kept = this.keep ? parseUci(this.keep) : undefined;
    const keepMove = kept && normalizeMove(positionOf(at), kept);
    const keep = keepMove && positionOf(at).isLegal(keepMove) ? makeUci(keepMove) : undefined;
    const node = childFor(at, move);
    this.line.push(node);
    this.count(node);
    this.played++;
    const done = await this.over(node);
    if (done) return done;
    let now = 1 - scoreOf(await this.o.engines.judge(node.fen));
    this.now = now;
    let slip: Slip | undefined;
    if (this.best - now > this.o.range) {
      this.strikes++;
      if (this.strikes >= 2) {
        // the second look: the best, then each miss against it
        this.best = await this.confirmed(this.bestAt);
        now = this.now = await this.confirmed(node);
        const lost = (v: number) => this.best - v > this.o.range;
        // the first miss matters only if the last one stands
        this.strikes = lost(now) ? (lost(await this.confirmed(this.missed!)) ? 2 : 1) : 0;
        if (this.strikes >= 2) return this.finish({ status: 'failed', why: 'lost', best: this.best, now });
      }
      if (this.strikes) this.missed = node;
      // this move's own doing, by more than the range (the reply may have cost the advantage already, and lite's
      // noise is no slip)
      // (none when the second look cleared the miss)
      if (this.strikes && this.o.hints !== false && keep && keep !== node.uci && was - now > this.o.range) slip = { at, played: node, best: keep, was, now };
    } else this.strikes = 0;
    if (this.played >= this.o.moves && !this.strikes) return this.finish({ status: 'solved', why: 'length', best: this.best, now });
    const step = await this.opponent(node, now);
    // a hint only once shown: the card shows it with the reply, not when the play-out ends (or stops) there
    if (!slip || step.kind !== 'reply') return step;
    this.slips.push(slip);
    return { ...step, slip };
  }

  /** The opponent (Maia-3) to move at `node`, where lite gives the user `now`. */
  private async opponent(node: KNode, now: number): Promise<Step> {
    const m = await this.o.engines.maia(node.fen, this.prior(node), this.o.opponentElo, this.o.userElo);
    const userValue = 1 - m.win;
    if (!this.strikes && userValue >= DECIDED)
      return this.finish({ status: 'solved', why: 'decided', best: this.best, now, maia: userValue });
    const pos = positionOf(node);
    const parsed = parseUci(m.uci);
    const move = parsed && normalizeMove(pos, parsed);
    if (!move || !pos.isLegal(move)) throw new Error('Maia-3 answered an illegal move: ' + m.uci);
    const reply = childFor(node, move);
    this.line.push(reply);
    this.count(reply);
    const done = await this.over(reply);
    if (done) return { ...done, reply } as Step;
    const judged = await this.o.engines.judge(reply.fen);
    const after = scoreOf(judged);
    this.keep = typeof judged === 'number' ? undefined : judged.best;
    this.atCur = after;
    // a gift raises the bar: the user has to punish it
    if (after > this.best) {
      this.best = after;
      this.bestAt = reply;
    }
    this.cur = reply;
    return { kind: 'reply', reply };
  }
}

/** The play-out's moves after the first, as UCI, to carry to the back side. */
export function lineUcis(p: PlayOut): string[] {
  return p.line.map(n => n.uci!);
}

/** Rebuild a play-out line from its UCI moves (back side): the nodes, in order, made under `first`. */
export function replayLine(first: KNode, ucis: string[]): KNode[] {
  const out: KNode[] = [];
  let n = first;
  for (const u of ucis) {
    const pos = positionOf(n);
    const parsed = parseUci(u);
    const move = parsed && normalizeMove(pos, parsed);
    if (!move || !pos.isLegal(move)) break;
    n = childFor(n, move);
    out.push(n);
  }
  return out;
}


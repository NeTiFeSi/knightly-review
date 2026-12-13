// The review note's judgement (#138): a move the note does not store is judged by Stockfish lite, at the same
// node count as the play-out. Accepted when it loses at most `goodMove` win% points against lite's best move, as the
// annotation's good moves do (`good_move`, 3 by default).
import type { Engines, Judgement } from './playout';

export const GOOD_MOVE = 3;

export interface Verdict {
  accepted: boolean;
  /** Win% points the move gives up against lite's best move (0 when it is the best). */
  loss: number;
  /** Lite's best move at the position before the answer (UCI), when lite gave one. */
  best?: string;
}

function parts(j: number | Judgement): { score: number; best?: string } {
  return typeof j === 'number' ? { score: j } : j;
}

/**
 * Judge the answer `uci` at `fenBefore` (the side to move is the user). `fenAfter` is the position after it: lite's
 * score there is the opponent's, so the user's is its complement.
 */
export async function judgeReviewMove(
  engines: Pick<Engines, 'judge'>,
  fenBefore: string,
  fenAfter: string,
  uci: string,
  goodMove: number = GOOD_MOVE,
): Promise<Verdict> {
  const before = parts(await engines.judge(fenBefore));
  if (before.best === uci) return { accepted: true, loss: 0, best: before.best };
  const after = parts(await engines.judge(fenAfter));
  const user = 1 - after.score;
  const loss = Math.max(0, (before.score - user) * 100);
  return { accepted: loss <= goodMove + 1e-9, loss, best: before.best };
}

export interface Answer {
  /** The move is right: the note stores it as good, or lite judges it within `good_move`. */
  accepted: boolean;
  /** Where the verdict came from: the note itself, or lite (no search when it is the note's move). */
  via: 'note' | 'lite';
  /** Win% points given up against lite's best move (0 for the note's moves). */
  loss: number;
  /** The opponent's reply (UCI) after an accepted move, from Maia at the user's Elo; absent when rejected. */
  reply?: string;
}

/**
 * The review screen's answer to one move (#138). A move the note stores (`inNote`) is accepted without a search;
 * any other move is judged by lite. After an accepted move, Maia plays the opponent's reply at the user's Elo.
 */
export async function answerReview(
  engines: Pick<Engines, 'judge' | 'maia'>,
  fenBefore: string,
  fenAfter: string,
  uci: string,
  inNote: boolean,
  elo: number,
  goodMove: number = GOOD_MOVE,
): Promise<Answer> {
  let verdict: Verdict;
  if (inNote) verdict = { accepted: true, loss: 0 };
  else verdict = await judgeReviewMove(engines, fenBefore, fenAfter, uci, goodMove);
  if (!verdict.accepted) return { accepted: false, via: inNote ? 'note' : 'lite', loss: verdict.loss };
  const reply = await engines.maia(fenAfter, [], elo, elo);
  return { accepted: true, via: inNote ? 'note' : 'lite', loss: verdict.loss, reply: reply.uci };
}

/** The header the desktop writes on a review note (`notes.REVIEW_HEADER` in core). */
export const REVIEW_HEADER = 'KRReview';

/** True for a review note: its game header carries the marker. Other notes keep their own answer rules. */
export function isReviewNote(headers: Map<string, string>): boolean {
  return headers.get(REVIEW_HEADER) === '1';
}

/** The judged lines synced in the note's hidden `Judged` element for this card: {line: {moves, loss, count}}. */
export function syncedJudged(cardKey: string, root: Document = document): Record<string, JudgedLine> {
  const el = root.getElementById('kr-judged');
  if (!el) return {};
  const ta = root.createElement('textarea');
  ta.innerHTML = (el.innerHTML || '').replace(/<[^>]*>/g, '');
  try {
    const all = JSON.parse(ta.value || '{}') as Record<string, Record<string, JudgedLine>>;
    return (all && typeof all === 'object' && all[cardKey]) || {};
  } catch (_) {
    return {};
  }
}

export interface JudgedLine {
  moves: string[];
  loss: number;
  count: number;
}

/**
 * The record the desktop add-on writes for a judged line (`kr:judged:` JSON): the line's moves, the loss lite gave,
 * and how often it was played through, one more than the count synced before (#138).
 */
export function judgedPayload(cardKey: string, moves: string[], loss: number, synced: Record<string, JudgedLine>): string {
  const line = moves.join(' ');
  const count = (synced[line]?.count ?? 0) + 1;
  return JSON.stringify({ key: cardKey, line, moves, loss, count });
}

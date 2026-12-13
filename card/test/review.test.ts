// The review note (#138, phase 1): the card finds the biggest mistake by its [%kr 1] and accepts the annotated
// best line, which the note stores as a variation with its good NAG.
import { describe, expect, it } from 'vitest';
import { findPuzzle, parseGames } from '../src/pgn';
import { acceptedMoves, PuzzleRun } from '../src/puzzle';
import type { Move } from 'chessops/types';

const NOTE = `[Event "review"]
[Result "*"]

1. e4 e5 2. Nf3 $2 {[%kr 1]} (2. d4 $1 c5) 2... Nc6 *
`;

describe('review note', () => {
  it('the mistake is the card: its position is the one before it', () => {
    const games = parseGames(NOTE);
    const ref = findPuzzle(games, 1);
    expect(ref).toBeDefined();
    expect(ref!.gameMove.nags).toContain(2);
  });

  it('the annotated best line is accepted, and the played mistake is not', () => {
    const games = parseGames(NOTE);
    const ref = findPuzzle(games, 1)!;
    const accepted = acceptedMoves(ref.position, true, [1, 3, 5]).map(n => n.san);
    expect(accepted).toEqual(['d4']);
  });
});

describe('review answers on a puzzle run', () => {
  // After 1. e4 e5 (white to move): Bf1-c4 is not in the note, so the note does not accept it.
  const BISHOP_C4 = { from: 5, to: 26 } as Move; // f1 -> c4
  it('a move the note does not accept is shown as a live node, and Maia\'s reply ends the puzzle', () => {
    const ref = findPuzzle(parseGames(NOTE), 1)!;
    const run = new PuzzleRun(ref.position, [1, 3, 5]);
    expect(run.notesAccept(BISHOP_C4)).toBe(false);
    const out = run.judged(BISHOP_C4, true, 'b8c6');
    expect(out.kind).toBe('solved');
    if (out.kind === 'solved') {
      expect(out.played.live).toBe(true);
      expect(out.reply?.uci).toBe('b8c6');
    }
    expect(run.status).toBe('solved');
  });

  it('a move lite rejects fails the puzzle, with no node', () => {
    const ref = findPuzzle(parseGames(NOTE), 1)!;
    const run = new PuzzleRun(ref.position, [1, 3, 5]);
    const out = run.judged(BISHOP_C4, false);
    expect(out.kind).toBe('failed');
    expect(run.status).toBe('failed');
  });
});

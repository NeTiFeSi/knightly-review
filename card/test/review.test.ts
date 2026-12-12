// The review note (#138, phase 1): the card finds the biggest mistake by its [%kr 1] and accepts the annotated
// best line, which the note stores as a variation with its good NAG.
import { describe, expect, it } from 'vitest';
import { findPuzzle, parseGames } from '../src/pgn';
import { acceptedMoves } from '../src/puzzle';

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

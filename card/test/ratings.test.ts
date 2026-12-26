import { expect, test } from 'vitest';
import { maiaRatings } from '../src/ratings';

const of = (white: string, black: string, control: string, site = 'https://www.chess.com/game/live/1') =>
  maiaRatings(
    new Map([
      ['WhiteElo', white],
      ['BlackElo', black],
      ['TimeControl', control],
      ['Site', site],
    ]),
  );

test("Chess.com's ratings reach Maia-3 on Lichess's scale", () => {
  // The same numbers as in core/tests/test_ratings.py (`Card`).
  expect(of('1212', '1133', '1800+0')).toEqual({ white: 1585, black: 1527 });
  expect(of('1212', '1133', '300+3')).toEqual({ white: 1563, black: 1513 });
  expect(of('1212', '1133', '60+0')).toEqual({ white: 1600, black: 1541 });
  expect(of('300', '2900', '600+0')).toEqual({ white: 889, black: 3367 });
  expect(of('1212', '1133', '480+0')).toEqual(of('1212', '1133', '300+3')); // blitz there, rapid on Lichess
  expect(of('1212', '1133', '')).toEqual(of('1212', '1133', '1800+0')); // over days
});

test('ratings of other sites stay, and a missing one is taken as the other', () => {
  expect(of('1212', '1133', '600+0', 'https://lichess.org/abc')).toEqual({ white: 1212, black: 1133 });
  expect(of('1212', '1133', '600+0', '?')).toEqual({ white: 1212, black: 1133 });
  expect(of('1212', '?', '1800+0')).toEqual({ white: 1585, black: 1585 });
  expect(of('', '?', '1800+0')).toEqual({ white: 1500, black: 1500 });
});

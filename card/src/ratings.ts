// The players' ratings on Lichess's scale, which is the one Maia-3 learned: `explore.game_ratings` in core/knightly,
// for the card's own Maia-3 on phones.
import table from '../../core/knightly/ratings.json';
import { timeControl } from './moves';

type Pool = 'bullet' | 'blitz' | 'rapid';
export interface Ratings {
  white: number;
  black: number;
}

const DEFAULT = 1500;

/** y at x, linear between the points (xs increasing), and along the end segments outside them. */
function between(x: number, xs: number[], ys: number[]): number {
  let i = 1;
  while (i < xs.length - 1 && x > xs[i]) i++;
  return ys[i - 1] + ((x - xs[i - 1]) * (ys[i] - ys[i - 1])) / (xs[i] - xs[i - 1]);
}

/** Chess.com's rating pool for a PGN time control. Its rapid starts at 10 minutes, for 40 moves. Games over days have
 * none there, and read as rapid. */
function poolOf(control: string): Pool {
  const tc = timeControl(control);
  if (!tc) return 'rapid';
  const seconds = tc.base + 40 * tc.increment;
  return seconds < 180 ? 'bullet' : seconds < 600 ? 'blitz' : 'rapid';
}

export function maiaRatings(headers: Map<string, string>): Ratings {
  const own = (tag: string) => {
    const text = headers.get(tag) || '';
    return /^\d+$/.test(text) ? +text : 0;
  };
  const white = own('WhiteElo') || own('BlackElo');
  const black = own('BlackElo') || own('WhiteElo');
  if (!white) return { white: DEFAULT, black: DEFAULT };
  if (!/chess\.com/i.test(headers.get('Site') || '')) return { white, black };
  const pool = poolOf(headers.get('TimeControl') || '');
  const { chesscom, lichess } = table;
  const convert = (r: number) =>
    Math.round(between(between(r, chesscom[pool], chesscom.blitz), chesscom.blitz, lichess[pool]));
  return { white: convert(white), black: convert(black) };
}

// The marks of a move (core/knightly/nags.py): how each is written, its class name, and whether the move is good.

export type Kind = 'good' | 'bad' | 'neutral';

const MARKS: Record<number, [string, string]> = {
  1: ['!', 'good'],
  2: ['?', 'mistake'],
  3: ['!!', 'brilliant'],
  4: ['??', 'blunder'],
  5: ['!?', 'interesting'],
  6: ['?!', 'dubious'],
  7: ['□', 'singular'],
};

/** How the mark is written, and its class name; undefined for a NAG that says something else. */
export function markOf(nag: number): [string, string] | undefined {
  return MARKS[nag];
}

/** The first of a move's NAGs that says how good it is; 0 without any. */
export function nagOf(nags: number[]): number {
  return nags.find(n => MARKS[n]) || 0;
}

const GOOD = [1, 3, 5, 7];

export function kindOf(nag: number): Kind {
  return GOOD.includes(nag) ? 'good' : MARKS[nag] ? 'bad' : 'neutral';
}

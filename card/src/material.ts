// The line above and below the board: a player's name, the pieces they have captured, and their clock.
import { parseFen } from 'chessops/fen';
import type { Color, Role } from 'chessops/types';
import { h } from './dom';
import { effects } from './kept';
import { formatClock } from './moves';

/** In the order they are shown, with what each is worth. */
const WORTH: [Role, number][] = [
  ['pawn', 1],
  ['knight', 3],
  ['bishop', 3],
  ['rook', 5],
  ['queen', 9],
];

export interface Material {
  /** The pieces captured from the other side, by type, each as it stood when it was taken. */
  taken: [Role, number][];
  /** By how many points the side is ahead on the board; 0 when it is not. */
  ahead: number;
}

/** What `color` has captured on the way to the last of `fens`, the positions of the line that led to it, oldest first.
 * What the board lacks does not tell: a promotion takes a pawn away, and can put back a queen that was captured. */
export function materialOf(fens: string[], color: Color): Material {
  const boards = fens.map(fen => parseFen(fen).unwrap().board);
  const other = color === 'white' ? 'black' : 'white';
  const count = (at: number, side: Color, role: Role) => boards[at].pieces(side, role).size();
  const now = boards.length - 1;
  const taken: [Role, number][] = [];
  let lead = 0;
  // The other side has fewer men only after a capture; a promotion of its own leaves the number as it was.
  const captures = boards.flatMap((b, i) => (i && b[other].size() < boards[i - 1][other].size() ? [i] : []));
  for (const [role, worth] of WORTH) {
    const gone = captures.reduce((sum, i) => sum + count(i - 1, other, role) - count(i, other, role), 0);
    if (gone) taken.push([role, gone]);
    lead += worth * (count(now, color, role) - count(now, other, role));
  }
  return { taken, ahead: Math.max(0, lead) };
}

export class PlayerLine {
  readonly el = h('div', 'kr-clock');
  private readonly name = h('span', 'kr-clock-name');
  private readonly taken = h('span', 'kr-taken');
  private readonly time = h('span', 'kr-clock-time');

  constructor(private readonly color: Color) {
    this.taken.setAttribute('role', 'img');
    this.el.append(this.name, this.taken, this.time);
  }

  /** `seconds`: what is left on the clock, if there is one. */
  show(name: string, seconds: number | undefined, turn: boolean): void {
    this.name.textContent = this.name.title = name;
    this.time.textContent = seconds === undefined ? '' : formatClock(seconds);
    this.el.classList.toggle('kr-clock-turn', turn);
  }

  /** The pieces captured on the way to the last of `fens` (see `materialOf`); nothing is shown without them. */
  material(fens: string[] | undefined): void {
    this.taken.textContent = '';
    const { taken, ahead } = fens ? materialOf(fens, this.color) : { taken: [], ahead: 0 };
    this.taken.hidden = !taken.length && !ahead;
    for (const [role, count] of taken) {
      const group = this.taken.appendChild(h('span', 'kr-taken-group'));
      for (let i = 0; i < count; i++) {
        const piece = document.createElement('piece');
        piece.className = role + ' ' + (this.color === 'white' ? 'black' : 'white');
        group.appendChild(piece);
      }
    }
    if (ahead) this.taken.appendChild(h('span', 'kr-ahead', '+' + ahead));
    const said = taken.map(([role, count]) => count + ' ' + role + (count > 1 ? 's' : '')).join(', ');
    this.taken.setAttribute(
      'aria-label',
      (said ? 'Captured: ' + said + '. ' : '') + (ahead ? 'Ahead by ' + ahead + '.' : ''),
    );
  }
}

/** The two lines of a board, the player's below it. */
export class Players {
  readonly top: PlayerLine;
  readonly bottom: PlayerLine;
  private readonly lines: [PlayerLine, Color][];

  constructor(mine: Color) {
    const theirs = mine === 'white' ? 'black' : 'white';
    this.top = new PlayerLine(theirs);
    this.bottom = new PlayerLine(mine);
    this.lines = [
      [this.top, theirs],
      [this.bottom, mine],
    ];
  }

  show(of: (color: Color) => { name: string; seconds?: number; turn: boolean }): void {
    for (const [line, color] of this.lines) {
      const { name, seconds, turn } = of(color);
      line.show(name, seconds, turn);
    }
  }

  /** `fens`: the positions up to the one shown. Without the captured pieces and without clocks (`timed`), the lines would
   * say nothing that the title does not. */
  captured(fens: string[], timed: boolean): void {
    const on = effects().captured;
    for (const [line] of this.lines) {
      line.material(on ? fens : undefined);
      line.el.hidden = !on && !timed;
    }
  }
}

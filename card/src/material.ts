// The line above and below the board: a player's name, the pieces they have captured, and their clock.
import { parseFen } from 'chessops/fen';
import type { Color, Role } from 'chessops/types';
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
  /** The pieces taken from the other side, by type. */
  taken: [Role, number][];
  /** By how many points the side is ahead; 0 when it is not. */
  ahead: number;
}

/** What `color` has captured at `fen`: what the other side had at `start` and no longer has. As on the chess sites, a
 * promoted pawn counts as gone, and the lead is that of the pieces on the board. */
export function materialOf(fen: string, start: string, color: Color): Material {
  const now = parseFen(fen).unwrap().board;
  const first = parseFen(start).unwrap().board;
  const other = color === 'white' ? 'black' : 'white';
  const taken: [Role, number][] = [];
  let lead = 0;
  for (const [role, worth] of WORTH) {
    const gone = first.pieces(other, role).size() - now.pieces(other, role).size();
    if (gone > 0) taken.push([role, gone]);
    lead += worth * (now.pieces(color, role).size() - now.pieces(other, role).size());
  }
  return { taken, ahead: Math.max(0, lead) };
}

function span(cls: string): HTMLElement {
  const el = document.createElement('span');
  el.className = cls;
  return el;
}

export class PlayerLine {
  readonly el = document.createElement('div');
  private readonly name = span('kr-clock-name');
  private readonly taken = span('kr-taken');
  private readonly time = span('kr-clock-time');

  constructor(private readonly color: Color) {
    this.el.className = 'kr-clock';
    this.taken.setAttribute('role', 'img');
    this.el.append(this.name, this.taken, this.time);
  }

  /** `seconds`: what is left on the clock, if there is one. */
  show(name: string, seconds: number | undefined, turn: boolean): void {
    this.name.textContent = this.name.title = name;
    this.time.textContent = seconds === undefined ? '' : formatClock(seconds);
    this.el.classList.toggle('kr-clock-turn', turn);
  }

  /** The captured pieces at `fen` in a game that began at `start`; none when `fen` is undefined. */
  material(fen: string | undefined, start: string): void {
    this.taken.textContent = '';
    const { taken, ahead } = fen === undefined ? { taken: [], ahead: 0 } : materialOf(fen, start, this.color);
    this.taken.hidden = !taken.length && !ahead;
    for (const [role, count] of taken) {
      const group = this.taken.appendChild(span('kr-taken-group'));
      for (let i = 0; i < count; i++) {
        const piece = document.createElement('piece');
        piece.className = role + ' ' + (this.color === 'white' ? 'black' : 'white');
        group.appendChild(piece);
      }
    }
    if (ahead) this.taken.appendChild(span('kr-ahead')).textContent = '+' + ahead;
    const said = taken.map(([role, count]) => count + ' ' + role + (count > 1 ? 's' : '')).join(', ');
    this.taken.setAttribute('aria-label', (said ? 'Captured: ' + said + '. ' : '') + (ahead ? 'Ahead by ' + ahead + '.' : ''));
  }
}

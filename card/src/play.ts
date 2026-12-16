// The window where a position is played out against Maia-3. The add-on holds the game: this draws what it is told and
// sends what the player does.
import { makeUci } from 'chessops/util';
import type { Color } from 'chessops/types';
import { Board } from './board';
import { formatClock } from './moves';

export interface PlayState {
  fen: string;
  turn: Color;
  check: boolean;
  mine: Color;
  /** Maia-3's rating. */
  rating: number;
  /** The last move, UCI; empty at the start. */
  last: string;
  /** How the game ended; empty while it goes on. */
  over: string;
  saved: boolean;
  /** Seconds each player has left, and whether the clock of the side to move is going. */
  clocks: (Record<Color, number> & { running: boolean }) | null;
  error?: string;
}

function send(message: object): void {
  window.pycmd?.('knightly-play:' + JSON.stringify(message));
}

export class PlayView {
  private board?: Board;
  private readonly status = document.createElement('div');
  private readonly actions = document.createElement('div');
  private readonly el = document.createElement('div');
  private readonly clocks = { top: document.createElement('div'), bottom: document.createElement('div') };
  private state?: PlayState;
  private shownAt = 0;

  constructor(root: HTMLElement) {
    root.textContent = '';
    root.className = 'kr-root kr-play';
    const wrap = document.createElement('div');
    wrap.className = 'kr-board-wrap';
    this.el.className = 'kr-board';
    wrap.appendChild(this.el);
    this.status.className = 'kr-status';
    this.actions.className = 'kr-tools';
    root.append(this.clocks.top, wrap, this.clocks.bottom, this.status, this.actions);
    window.setInterval(() => this.drawClocks(), 200);
    // Asked until answered: Anki's bridge to the add-on may not be up yet when the page's scripts run.
    const hello = () => {
      if (this.state) return;
      send({ op: 'ready' });
      window.setTimeout(hello, 300);
    };
    hello();
  }

  private drawClocks(): void {
    const s = this.state;
    const theirs = s?.mine === 'white' ? 'black' : 'white';
    for (const [el, color] of [
      [this.clocks.top, theirs],
      [this.clocks.bottom, s?.mine || 'white'],
    ] as const) {
      el.className = 'kr-clock' + (s && s.turn === color && !s.over ? ' kr-clock-turn' : '');
      el.hidden = !s?.clocks;
      if (!s?.clocks) continue;
      const running = s.clocks.running && s.turn === color ? (Date.now() - this.shownAt) / 1000 : 0;
      el.textContent = (color === s.mine ? 'You' : 'Maia-3') + '  ' + formatClock(s.clocks[color] - running);
    }
  }

  show(s: PlayState): void {
    this.state = s;
    this.shownAt = Date.now();
    this.drawClocks();
    this.board ??= new Board(this.el, s.mine, s.fen, m => send({ op: 'move', uci: makeUci(m) }));
    const from = s.last ? squareOf(s.last, 0) : undefined;
    const to = s.last ? squareOf(s.last, 2) : undefined;
    this.board.show(
      { fen: s.fen, turn: s.turn, check: s.check, move: from !== undefined && to !== undefined ? { from, to } : undefined },
      { movable: !s.over && s.turn === s.mine },
    );
    this.actions.textContent = '';
    this.status.className = 'kr-status' + (s.error ? ' kr-bad' : '');
    if (s.error) this.status.textContent = s.error;
    else if (!s.over) this.status.textContent = s.turn === s.mine ? 'Your move.' : 'Maia-3 (' + s.rating + ') is thinking…';
    else if (s.saved) this.status.textContent = s.over + ' Saved to your games.';
    else this.status.textContent = s.over + ' Save this game to your database?';
    if (!s.over) this.button('Resign', 'resign');
    else {
      if (!s.saved) this.button('Save game', 'save').classList.add('kr-save');
      this.button(s.saved ? 'Close' : 'Don’t save', 'close');
    }
  }

  private button(text: string, op: string): HTMLButtonElement {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'kr-btn';
    b.textContent = text;
    b.addEventListener('click', () => send({ op }));
    this.actions.appendChild(b);
    return b;
  }
}

function squareOf(uci: string, at: number): number {
  return uci.charCodeAt(at) - 97 + 8 * (uci.charCodeAt(at + 1) - 49);
}

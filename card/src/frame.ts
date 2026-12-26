// What both sides of the card have: the players, the board and a line of text that says what goes on.
import type { Move } from 'chessops/types';
import { Board } from './board';
import { h } from './dom';
import { Players } from './material';
import { AnnotatedGame, clocksAt, fensTo, MoveNode } from './moves';
import { cancelZoom } from './zoom';

export class Frame {
  readonly main = h('div', 'kr-main');
  readonly column = h('div', 'kr-board-col');
  readonly wrap = h('div', 'kr-board-wrap');
  readonly controls = h('div', 'kr-controls');
  readonly board: Board;
  private readonly status = h('div', 'kr-status');
  private readonly players: Players;
  /** The position whose captured pieces are shown. */
  private counted?: MoveNode;

  /** `mistake`: the card's; its player is at the bottom. `first`: the position the board opens with. `bars`: what
   * stands beside the board. */
  constructor(
    readonly root: HTMLElement,
    private readonly game: AnnotatedGame,
    mistake: MoveNode,
    first: MoveNode,
    onMove: (move: Move) => void,
    bars: HTMLElement[] = [],
  ) {
    const mine = mistake.parent!.turn;
    const tag = (name: string) => game.headers.get(name);
    root.textContent = '';
    root.classList.add('kr-root');
    const head = root.appendChild(h('div', 'kr-head'));
    head.appendChild(h('div', 'kr-players', (tag('White') || '?') + ' – ' + (tag('Black') || '?')));
    head.appendChild(h('div', 'kr-meta', [tag('Date'), tag('Event')].filter(x => x && x !== '?').join(' · ')));
    this.players = new Players(mine);
    if (bars.length) this.column.classList.add('kr-with-bars');
    const row = h('div', 'kr-board-row');
    const el = this.wrap.appendChild(h('div', 'kr-board'));
    row.append(...bars, this.wrap);
    this.column.append(this.players.top.el, row, this.players.bottom.el, this.controls, this.status);
    this.main.appendChild(this.column);
    root.appendChild(this.main);
    cancelZoom(this.wrap, root);
    this.board = new Board(el, mine, first.fen, onMove);
  }

  say(kind: '' | 'good' | 'bad' | `grade-${1 | 2 | 3 | 4}`, text: string): void {
    this.status.className = 'kr-status' + (kind ? ' kr-' + kind : '');
    this.status.textContent = text;
  }

  /** Both players' time in the position after `node`, and what they have captured. */
  showPlayers(node: MoveNode): void {
    const left = clocksAt(this.game, node);
    this.players.show(color => ({
      name: this.game.headers.get(color === 'white' ? 'White' : 'Black') || '?',
      seconds: left?.[color],
      turn: node.turn === color,
    }));
    this.showCaptured(node);
  }

  showCaptured(node = this.counted): void {
    if (!node) return;
    this.counted = node;
    this.players.captured(fensTo(node), !!clocksAt(this.game, node));
  }
}

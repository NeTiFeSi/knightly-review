// "Play from here": the position of a card played out against Maia-3, on the card. Stockfish judges every move of both
// sides, and a big mistake of the player's pauses the game. On their turn, and once the game has ended, they can take back
// their moves. Nothing of it is kept.
import { makeUci } from 'chessops/util';
import type { Key } from 'chessground/types';
import type { Color, Move } from 'chessops/types';
import { Board } from './board';
import { formatEval, whiteShare, Evaluation } from './eval';
import { choose, Match, Ply, pauses, thinkingTime } from './match';
import { effects } from './kept';
import { PlayerLine } from './material';
import { AnnotatedGame, MoveNode } from './moves';
import { playSound, soundOf } from './sound';
import { cancelZoom } from './zoom';
import type { Assessment } from './mobile/engine';
import type { LiveMove } from './arrows';

const SYMBOLS: Record<number, [string, string]> = {
  1: ['!', 'good'],
  2: ['?', 'mistake'],
  3: ['!!', 'brilliant'],
  4: ['??', 'blunder'],
  5: ['!?', 'interesting'],
  6: ['?!', 'dubious'],
  7: ['□', 'singular'],
};

/** Stockfish and Maia-3, wherever they run. `moves`: the UCIs played since the game was started here. */
export type Engine = {
  assess: (fens: string[], ratings: { white: number; black: number }, moves: string[]) => Promise<Assessment>;
  stop(): void;
};

function h(tag: string, cls: string, text?: string): HTMLElement {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

export class PlayView {
  private readonly match: Match;
  private readonly board: Board;
  private readonly players: { top: PlayerLine; bottom: PlayerLine };
  private readonly fill = h('div', 'kr-evalbar-fill');
  private readonly evalText = h('div', 'kr-evalbar-text');
  private readonly maiaFill = h('div', 'kr-evalbar-fill');
  private readonly maiaText = h('div', 'kr-evalbar-text');
  private readonly status = h('div', 'kr-status');
  private readonly tools = h('div', 'kr-tools');
  private readonly list = h('div', 'kr-play-moves');
  private readonly ratings: { white: number; black: number };
  private readonly timer: number;
  private engine?: Engine;
  /** The judgement of the current position, asked for as soon as the position is reached. */
  private assessment?: Promise<Assessment>;
  private assessed = '';
  /** The assessments that came, by the moves played: a position gone back to is not searched again. */
  private readonly done = new Map<string, Assessment>();
  /** When the clock of the side to move was started; undefined while it stands. */
  private since?: number;
  private paused = false;
  /** Changes with every take-back and at the end: what was being waited for no longer counts. */
  private turn = 0;
  private gone = false;
  /** Clicks on the buttons count from then on. */
  private deafUntil = 0;

  constructor(
    root: HTMLElement,
    load: () => Promise<Engine>,
    private readonly game: AnnotatedGame,
    from: MoveNode,
    mine: Color,
    private readonly onClose: () => void,
  ) {
    this.match = new Match(game, from, mine);
    this.players = { top: new PlayerLine(mine === 'white' ? 'black' : 'white'), bottom: new PlayerLine(mine) };
    const elo = (tag: string) => parseInt(game.headers.get(tag) || '', 10) || 1500;
    this.ratings = { white: elo('WhiteElo'), black: elo('BlackElo') };
    const row = h('div', 'kr-board-row');
    const bar = (name: string, cls: string, fill: HTMLElement, text: HTMLElement) => {
      const col = row.appendChild(h('div', 'kr-bar-col'));
      const el = col.appendChild(h('div', 'kr-evalbar' + cls + (mine === 'black' ? ' kr-flip' : '')));
      el.append(fill, text);
      col.appendChild(h('div', 'kr-bar-name', name));
    };
    bar('SF', '', this.fill, this.evalText);
    bar('Maia', ' kr-evalbar-maia', this.maiaFill, this.maiaText);
    const wrap = h('div', 'kr-board-wrap');
    const el = wrap.appendChild(h('div', 'kr-board'));
    row.append(wrap);
    root.append(this.players.top.el, row, this.players.bottom.el, this.status, this.tools, this.list);
    cancelZoom(wrap, root);
    this.board = new Board(el, mine, from.fen, m => void this.mine(m));
    this.showEval(from.eval);
    this.timer = window.setInterval(() => this.tick(), 200);
    this.draw();
    this.say('', 'Loading Stockfish and Maia-3…');
    load().then(
      engine => {
        if (this.gone) return;
        this.engine = engine;
        void this.next();
      },
      () => this.fail('they are not in this collection yet: open Anki with the add-on on the computer, then sync both.'),
    );
  }

  /** Stockfish and Maia-3 on the current position, asked once; Maia-3's bar follows. */
  private ask(): Promise<Assessment> {
    const moves = this.match.plies.map(p => p.uci);
    const key = moves.join(' ');
    if (this.assessment && this.assessed === key) return this.assessment;
    const known = this.done.get(key);
    if (known) {
      this.assessment = Promise.resolve(known);
      this.assessed = key;
      this.showMaia(known);
      return this.assessment;
    }
    const asked = this.engine!.assess(this.match.fens(), this.ratings, moves);
    asked.then(
      a => {
        this.done.set(key, a);
        if (this.assessment === asked) this.showMaia(a);
      },
      () => {
        if (this.assessment === asked) this.assessment = undefined;
      },
    );
    this.assessment = asked;
    this.assessed = key;
    return asked;
  }

  private showMaia(a: Assessment): void {
    if (a.wdl === null) return;
    this.maiaFill.style.height = a.wdl * 100 + '%';
    this.maiaText.textContent = Math.round(a.wdl * 100) + '%';
  }

  /** Takes back the player's last move and what followed it, and goes on from there. */
  private takeBack(): void {
    this.match.takeBack();
    void this.next();
  }

  /** Marks the piece of Stockfish's best move. */
  private hint(button: HTMLButtonElement): void {
    const at = this.turn;
    button.disabled = true;
    void this.ask().then(a => {
      if (at !== this.turn || this.paused || !a.moves.length) return;
      const orig = a.moves[0].uci.slice(0, 2) as Key;
      this.board.setShapes([{ orig, brush: 'green' }]);
      this.status.textContent = 'Hint: look at the piece on ' + orig + '.';
    });
  }

  /** The game goes on from the current position: whoever is to move does. */
  private async next(): Promise<void> {
    const at = ++this.turn;
    this.paused = false;
    this.since = undefined;
    const over = this.match.over();
    if (over) return this.end(over);
    const asked = this.ask();
    const myTurn = this.match.node.turn === this.match.mine;
    this.draw();
    this.say('', myTurn ? 'Your move.' : 'Maia-3 is thinking…');
    this.since = Date.now();
    if (myTurn) {
      asked.then(
        a => {
          if (at === this.turn) this.showBest(a);
        },
        e => {
          if (at === this.turn) this.fail(e);
        },
      );
      return;
    }
    const color = this.match.node.turn;
    const think = thinkingTime(this.match.left ? this.match.left[color] : null, Math.random());
    try {
      const [a] = await Promise.all([asked, new Promise(r => window.setTimeout(r, think * 1000))]);
      if (at !== this.turn) return;
      this.showBest(a);
      const ply = this.match.push(choose(a.policy, Math.random()), think);
      playSound(soundOf(ply.san));
      this.mark(ply, a);
      void this.next();
    } catch (e) {
      if (at === this.turn) this.fail(e);
    }
  }

  private async mine(move: Move): Promise<void> {
    const at = this.turn;
    const asked = this.assessment!;
    const ply = this.match.push(move, this.since ? (Date.now() - this.since) / 1000 : 0);
    this.since = undefined;
    this.paused = true;
    playSound(soundOf(ply.san));
    this.draw();
    this.say('', 'Stockfish is looking at your move…');
    let a: Assessment;
    try {
      a = await asked;
    } catch (e) {
      if (at === this.turn) this.fail(e);
      return;
    }
    if (at !== this.turn) return;
    const found = this.mark(ply, a);
    if (!pauses(found?.info.loss)) return void this.next();
    this.draw();
    if (!this.match.over()) void this.ask(); // for Maia-3's bar, and ready if the player goes on
    playSound('wrong');
    this.say('bad', ply.san + (SYMBOLS[ply.nag]?.[0] ?? '') + ' is a big mistake. The game is paused.');
    this.button('Take back', () => this.takeBack()).classList.add('kr-save');
    this.button('Continue', () => {
      this.deafUntil = Date.now() + 500; // a double click would land on "Back to the card", which comes in its place
      void this.next();
    });
  }

  /** Gives the move its mark and evaluation; the move as judged, if it was. */
  private mark(ply: Ply, a: Assessment): LiveMove | undefined {
    const found = a.moves.find(m => m.uci === makeUci(ply.move!));
    if (!found) return;
    ply.nag = found.nag;
    ply.eval = evaluation(found);
    this.showEval(ply.eval);
    return found;
  }

  private showBest(a: Assessment): void {
    if (a.moves.length) this.showEval(evaluation(a.moves[0]));
  }

  private showEval(ev: Evaluation | undefined): void {
    if (!ev) return;
    this.fill.style.height = whiteShare(ev) * 100 + '%';
    this.evalText.textContent = formatEval(ev);
  }

  private tick(): void {
    const left = this.match.left;
    const turn = this.match.node.turn;
    const theirs: Color = this.match.mine === 'white' ? 'black' : 'white';
    const running = this.since !== undefined && !this.paused ? (Date.now() - this.since) / 1000 : 0;
    for (const [el, color] of [
      [this.players.top, theirs],
      [this.players.bottom, this.match.mine],
    ] as const) {
      const mine = color === this.match.mine;
      const seconds = !left ? undefined : Math.max(0, left[color] - (color === turn ? running : 0));
      el.show(mine ? 'You' : 'Maia-3', seconds, color === turn && this.since !== undefined);
    }
    // Only the player can flag: Maia-3 never thinks longer than a share of what it has.
    if (left && turn === this.match.mine && running > 0 && left[turn] <= running) {
      this.match.flagged = true;
      this.end(this.match.over());
    }
  }

  private draw(): void {
    this.board.show(this.match.node, { movable: !this.paused && !!this.engine && this.match.node.turn === this.match.mine });
    for (const line of [this.players.top, this.players.bottom]) {
      line.material(effects().captured ? this.match.node.fen : undefined, this.game.root.fen);
      line.el.hidden = !effects().captured && !this.match.left;
    }
    this.list.textContent = '';
    this.match.plies.forEach((p, i) => {
      const n = this.match.firstPly + i;
      if (n % 2 === 0 || i === 0) this.list.appendChild(h('span', 'kr-num', Math.floor(n / 2) + 1 + (n % 2 ? '…' : '.')));
      const s = SYMBOLS[p.nag];
      const el = this.list.appendChild(h('span', 'kr-move' + (s ? ' kr-nag-' + s[1] : ''), p.san));
      if (s) el.appendChild(h('span', 'kr-glyph', s[0]));
    });
    this.tick();
  }

  private say(kind: '' | 'bad', text: string): void {
    this.status.className = 'kr-status' + (kind ? ' kr-' + kind : '');
    this.status.textContent = text;
    this.tools.textContent = '';
    if (!this.paused && !this.match.over() && this.engine) {
      if (this.match.node.turn === this.match.mine) {
        const hint = this.button('Hint', () => this.hint(hint));
        // Always there, so that clicking it again and again never ends on Resign.
        this.button('Take back', () => this.takeBack()).disabled = !this.match.canTakeBack;
      }
      this.button('Resign', () => {
        this.match.resigned = true;
        this.end(this.match.over());
      });
    }
    if (!this.paused) this.button('Back to the card', () => this.close());
  }

  /** The clock of the side to move stands at what it shows. */
  private stopClock(): void {
    if (this.since !== undefined) this.match.spend((Date.now() - this.since) / 1000);
    this.since = undefined;
  }

  private end(text: string): void {
    this.turn++;
    this.engine?.stop();
    this.stopClock();
    this.paused = true;
    this.draw();
    playSound('end', 0.15);
    this.say('', text);
    if (this.match.canTakeBack) this.button('Take back', () => this.takeBack());
    this.button('Back to the card', () => this.close());
  }

  private fail(e: unknown): void {
    if (this.gone) return;
    this.turn++;
    this.stopClock();
    this.paused = true;
    this.draw(); // the board takes no more moves
    this.say('bad', 'Stockfish or Maia-3 stopped: ' + (e instanceof Error ? e.message : String(e)));
    this.button('Back to the card', () => this.close());
  }

  private button(text: string, onClick: () => void): HTMLButtonElement {
    const b = this.tools.appendChild(h('button', 'kr-btn', text)) as HTMLButtonElement;
    b.type = 'button';
    b.addEventListener('click', () => {
      if (Date.now() >= this.deafUntil) onClick();
    });
    return b;
  }

  private close(): void {
    this.destroy();
    this.onClose();
  }

  destroy(): void {
    if (this.gone) return;
    this.gone = true;
    this.turn++;
    window.clearInterval(this.timer);
    this.engine?.stop();
    this.board.destroy();
  }
}

function evaluation(m: { cp: number | null; mate: number | null }): Evaluation {
  return m.mate !== null ? ({ mate: m.mate } as Evaluation) : ({ pawns: (m.cp || 0) / 100 } as Evaluation);
}

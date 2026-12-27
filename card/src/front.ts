// The front: the position before the mistake. Your move is checked against the ! moves.
import type { DrawShape } from 'chessground/draw';
import type { Key } from 'chessground/types';
import type { Move } from 'chessops/types';
import { makeUci } from 'chessops/util';
import { recall, remember } from './attempts';
import { button, h } from './dom';
import { effectsButtons } from './effects-panel';
import { Frame } from './frame';
import { effects, send } from './kept';
import type { Message } from './message';
import { label } from './movelist';
import { AnnotatedGame, answers, check, easeOf, fresh, gain, lineTo, MoveNode, pathTo, praise, tried } from './moves';
import { playSound, soundOf } from './sound';

/** Milliseconds the board stands before the moves that led to the position are shown, and between two of them. */
const REPLAY_WAIT = 300;
const REPLAY_STEP = 700;
/** The half-moves *Replay* goes back. */
const REPLAY_PLIES = 6;
const MESSAGE_TIME = 2600;

export class Front {
  private readonly frame: Frame;
  private readonly before: MoveNode;
  private readonly helpButton: HTMLButtonElement;
  private readonly replayButton?: HTMLButtonElement;
  private replayTimer?: number;
  /** The hint's mark on the board. */
  private marks: DrawShape[] = [];
  private progress = fresh();
  private hintSeen = false;
  private awaiting = true;
  /** The right move on the board, while what Maia-3 says of it may still come. */
  private shownMove?: MoveNode;
  /** The moves the add-on has been asked about and has not answered yet. */
  private readonly asking = new Set<string>();
  private floating?: HTMLElement;
  /** Whether a wrong move was tried, before or after a right one. */
  private slipped = false;

  /** `key`: what the attempt is remembered under. */
  constructor(
    root: HTMLElement,
    game: AnnotatedGame,
    private readonly mistake: MoveNode,
    private readonly key: string,
  ) {
    const before = (this.before = mistake.parent!);
    // It opens with the opponent's last move.
    const still = !before.parent || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.frame = new Frame(root, game, mistake, still ? before : before.parent!, m => this.answer(m));
    const { controls } = this.frame;
    remember(key, undefined);
    this.helpButton = button(controls, 'Hint', () => (this.awaiting ? this.hint() : this.ask()));
    if (before.parent) {
      this.replayButton = button(controls, 'Replay', () => this.replay(REPLAY_PLIES));
      this.replayButton.title = 'The last moves of the game before this position';
    }
    effectsButtons(controls, () => this.frame.showCaptured());
    this.ask(still ? 0 : 1);
  }

  message(msg: Message): void {
    if (msg.type !== 'from') return;
    const node = this.before.children.find(c => c.uci === msg.move);
    if (!node) return;
    node.info.from = msg.from;
    this.asking.delete(msg.move);
    if (this.shownMove === node) this.float(this.praiseOf(node));
  }

  /** `replay`: how many of the moves that led to the position are shown first. */
  private ask(replay = 0): void {
    this.frame.showPlayers(this.before);
    this.marks = [];
    this.shownMove = undefined;
    this.floating?.remove();
    this.replay(replay);
    this.setAwaiting(true);
    this.frame.say(
      '',
      (this.before.turn === 'white' ? 'White' : 'Black') + ' to move. Find a better move than in the game.',
    );
  }

  /** Whether a move is waited for; otherwise one was made, and can be made again. */
  private setAwaiting(on: boolean): void {
    this.awaiting = on;
    if (this.replayButton) this.replayButton.disabled = !on;
    this.helpButton.textContent = on ? 'Hint' : 'Try again';
    this.helpButton.disabled = false;
  }

  /** Shows the last `plies` moves before the position, then takes the player's move. */
  private replay(plies: number): void {
    window.clearTimeout(this.replayTimer);
    const line = lineTo(this.before).slice(-plies - 1);
    const step = (i: number) => {
      const last = i === line.length - 1;
      if (i) playSound(soundOf(line[i].san!));
      this.frame.board.show(line[i], { movable: last, shapes: last ? this.marks : [] });
      this.frame.showCaptured(line[i]);
      if (!last) this.replayTimer = window.setTimeout(() => step(i + 1), i ? REPLAY_STEP : REPLAY_WAIT);
    };
    step(0);
  }

  /** A few words that rise over the board and go. They take no clicks. */
  private float(text: string): void {
    if (!text || !effects().messages) return;
    this.floating?.remove();
    const el = (this.floating = this.frame.wrap.appendChild(h('div', 'kr-float', text)));
    el.setAttribute('role', 'status');
    window.setTimeout(() => el.remove(), MESSAGE_TIME);
  }

  /** Marks the piece of the best move not found yet. */
  private hint(): void {
    const good = answers(this.mistake);
    const left = good.filter(a => !this.progress.found.includes(a.uci!));
    const pool = left.length ? left : good;
    const best = pool.find(a => a.info.sf === 1) || pool[0];
    if (!best) return;
    this.hintSeen = true;
    if (!this.progress.found.length) this.progress = { ...this.progress, hinted: true };
    const orig = best.uci!.slice(0, 2) as Key;
    this.marks = [{ orig, brush: 'green' }];
    this.replay(0);
    this.helpButton.disabled = true;
    this.frame.say('', 'Hint: look at the piece on ' + orig + '.');
  }

  private answer(move: Move): void {
    const uci = makeUci(move);
    const verdict = check(this.mistake, move);
    this.progress = tried(this.progress, uci, verdict === 'right', this.hintSeen);
    const first = recall(this.key) || { uci, verdict };
    remember(this.key, { uci: first.uci, verdict: first.verdict, progress: this.progress });
    if (window.KnightlyDesktop) send({ op: 'grade', ease: easeOf(this.progress) });
    this.setAwaiting(false);
    const { frame } = this;
    if (verdict === 'right') {
      const hit = this.before.children.find(c => c.uci === uci)!;
      frame.board.show(hit, { movable: false });
      frame.showPlayers(hit);
      frame.say('good', label(hit) + ' is right.');
      playSound(soundOf(hit.san!));
      playSound('right', 0.12);
      if (!this.hintSeen && !this.slipped) this.commend(hit);
    } else {
      frame.board.show(this.before, { movable: false });
      playSound('wrong');
      this.slipped = true;
      frame.say('bad', verdict === 'played' ? 'That is the move you played in the game.' : 'Not one of the ! moves.');
    }
  }

  /** Who else would find the move, if that is worth saying; how much better than the game's it is otherwise. */
  private praiseOf(node: MoveNode): string {
    return praise(node.info) || gain(this.mistake.info, node.info);
  }

  /** The message for a move found without help. */
  private commend(node: MoveNode): void {
    if (!effects().messages) return;
    this.shownMove = node;
    // Annotated before it was kept who finds the move: on desktop Maia-3 can still be asked, and always answers.
    if (node.info.from === undefined && window.KnightlyDesktop) {
      if (this.asking.has(node.uci!)) return;
      this.asking.add(node.uci!);
      return send({ op: 'from', move: node.uci, path: pathTo(node.parent!) });
    }
    this.float(this.praiseOf(node));
  }

  destroy(): void {
    window.clearTimeout(this.replayTimer);
    this.frame.board.destroy();
  }
}

// One mounted card (front or back): wires board, eval bar, move list and puzzle.
import { cancelZoom } from './zoom';
import type { DrawShape } from 'chessground/draw';
import type { Key } from 'chessground/types';
import { chessgroundMove } from 'chessops/compat';
import type { Move } from 'chessops/types';
import { makeSquare, makeUci, parseUci } from 'chessops/util';
import { answerCard, canAnswerCard, canControlReviewer, Ease, showAnswer } from './anki';
import { Board } from './board';
import type { CardRef, Config } from './cardRef';
import { formatEval, whiteShare } from './eval';
import { nagInfo } from './nag';
import {
  allPuzzleMoves,
  annotationsHidden,
  nagHidden,
  evalHidden,
  shapesHidden,
  findNode,
  positionOf,
  findPuzzle,
  KGame,
  KNode,
  parseGames,
  PuzzleRef,
  ViewOptions,
  visibleChildren,
} from './pgn';
import { acceptedMoves, MateMiss, mateMiss, Outcome, PuzzleRun } from './puzzle';
import { End, lineUcis, PlayOut, replayLine, Slip, Step } from './playout';
import { makeSan } from 'chessops/san';
import { loadEngines } from './engines';
import type { Engines } from './playout';
import { cardVisits } from './visits';
import { answerReview, isReviewNote, judgedPayload, syncedJudged } from './review';
import { makeFen } from 'chessops/fen';
import { acceptList, isAccepted } from './nag';
import { cardKey, clearResult, loadResult, saveResult, StoredResult } from './state';
import { inReviewer, seenOnce } from './settings';

function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  cls?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** Anki desktop's bridge to the add-on (pycmd); absent in AnkiDroid and in the dev harness. */
function desktopBridge(): ((cmd: string) => unknown) | undefined {
  const w = window as unknown as { pycmd?: (cmd: string) => unknown };
  return typeof w.pycmd === 'function' ? w.pycmd : undefined;
}

/** Dismisses the card's puzzle in the add-on: suspended and kept, so it is not made again (#99). */
function dismissPuzzle(): void {
  desktopBridge()?.('kr:dismiss');
}

function button(cls: string, text: string, title: string, onClick: () => void): HTMLButtonElement {
  const b = h('button', 'kr-btn ' + cls, text);
  b.type = 'button';
  b.title = title;
  b.setAttribute('aria-label', title);
  b.addEventListener('click', e => {
    e.preventDefault();
    onClick();
  });
  return b;
}

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Shown when the answer was a normal move (no NAG): not rejected for being bad. */
const NEUTRAL_NOTE = 'Not a bad move, but something better was available.';

/** Badge fill per NAG class (the board's SVG can't read the card's CSS variables reliably). */
const NAG_COLORS: Record<string, string> = {
  brilliant: '#168f8f',
  singular: '#1565c0',
  good: '#2e7d32',
  interesting: '#c2185b',
  dubious: '#b26a00',
  mistake: '#d84315',
  blunder: '#c62828',
};

const EASE_LABELS: Record<Ease, string> = { 1: 'Again', 2: 'Hard', 3: 'Good', 4: 'Easy' };

function clampEase(n: number): Ease {
  return Math.max(1, Math.min(4, Math.round(n))) as Ease;
}

const pctOf = (x: number) => Math.round(x * 100) + '%';
/** The first automatic grade on a device waits at least this long: its note is read once. */
const FIRST_GRADE_MS = 5000;
const hintCount = (n: number) => n + (n === 1 ? ' hint' : ' hints');

/**
 * The ease for an automatic grade. A solve over the time limit (timeAffects 'grade')
 * never grades better than gradeSlow, nor than the hint/solved ease. `slow`: the time
 * lowered the grade.
 */
export function pickEase(r: Pick<StoredResult, 'status' | 'hints' | 'timedOut'>, cfg: Config): { ease: Ease; slow: boolean } {
  if (r.status === 'failed') return { ease: clampEase(cfg.gradeFailed), slow: false };
  const base = clampEase(r.hints ? cfg.gradeHinted : cfg.gradeSolved);
  if (cfg.timed && cfg.timeAffects === 'grade' && r.timedOut) {
    const slow = clampEase(cfg.gradeSlow);
    if (slow < base) return { ease: slow, slow: true };
  }
  return { ease: base, slow: false };
}

/** 18400 → "18 s"; under 10 s one decimal. */
function secs(ms: number): string {
  const s = ms / 1000;
  return (s < 10 ? s.toFixed(1).replace(/\.0$/, '') : String(Math.round(s))) + ' s';
}

/**
 * Copy to the clipboard. execCommand runs first, synchronously inside the click, because some
 * webviews (Anki desktop's) leave navigator.clipboard.writeText pending forever; the async API is
 * only the fallback, and it gets a timeout so the caller always hears back.
 */
function copyText(text: string): Promise<boolean> {
  const viaExecCommand = (): boolean => {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch (_) {
      /* not allowed here */
    }
    ta.remove();
    return ok;
  };
  if (viaExecCommand()) return Promise.resolve(true);
  if (!(navigator.clipboard && navigator.clipboard.writeText)) return Promise.resolve(false);
  return new Promise<boolean>(resolve => {
    const timer = window.setTimeout(() => resolve(false), 1500);
    navigator.clipboard.writeText(text).then(
      () => {
        window.clearTimeout(timer);
        resolve(true);
      },
      () => {
        window.clearTimeout(timer);
        resolve(false);
      },
    );
  });
}

export function renderError(root: HTMLElement, msg: string): void {
  root.innerHTML = '';
  root.appendChild(h('div', 'kr-error', 'Knightly Review: ' + msg));
}

export interface AppExtras {
  /** Config problems to show in a banner. */
  warnings: string[];
  /** Re-mounted after the settings dialog closed: don't start an automatic grade again. */
  resumed: boolean;
  /** Thinking time (ms) already spent before a re-mount, so the settings dialog can't reset the clock. */
  elapsed?: number;
  openSettings: () => void;
}

export class App {
  private readonly games: KGame[];
  private readonly puzzle: PuzzleRef;
  private readonly view: ViewOptions;
  private readonly key: string;
  private readonly run?: PuzzleRun;
  private readonly result?: StoredResult;
  private cursor: KNode;
  private busy = false;
  /** Front: replaying the game up to the puzzle (intro 'fullGame'). */
  private replaying = false;
  /** Back: automatic grade pending (afterAnswer 'grade'). */
  private gradePending?: { ease: Ease; label: string; first: boolean };
  /** Back: asking which window this is, before the countdown (scheduleGrade). */
  private gradeWait = false;
  /** Shown when the reviewer can't be driven from the card. */
  private manualNote?: string;
  /** The user's rejected move, for the red arrow. */
  private failMove?: Move;
  /** Back: show every candidate move at the puzzle position, not only the accepted ones. */
  private showAllCandidates = false;
  private timers: number[] = [];
  /** Timed puzzles (front): thinking time so far, and when the clock last started (undefined while stopped). */
  private elapsed = 0;
  private runningSince?: number;
  /** The intro is over, so the clock may run. */
  private clockArmed = false;
  /** The settings dialog is open. */
  private paused = false;
  private clockTick?: number;
  private timeoutTimer?: number;
  private readonly onVisibility = () => this.syncClock();
  private board!: Board;
  /** Play-out (#87): the engines (loading from the card's start), and the play-out once the first move is in. */
  private engines?: Promise<Engines | undefined>;
  /** Lets go of the shared engines when this App goes. */
  private releaseEngines?: () => void;
  private playout?: PlayOut;
  /** Review note (#138): the annotated move the note accepts at the mistake, shown after a judged answer. */
  private reviewAnnotated?: KNode;
  /** Front, play-out: what the card is waiting for ("The opponent is thinking…"). */
  private waiting?: string;
  /** The play-out's last slip, shown (as a hint) until the user's next move. */
  private slip?: Slip;
  /** Set by destroy(): a re-mount or the next card replaced this App. */
  private destroyed = false;
  private exportEl?: HTMLElement;
  private els!: {
    evalFill: HTMLElement;
    evalText: HTMLElement;
    evalBar: HTMLElement;
    moves: HTMLElement;
    status: HTMLElement;
    backBtn: HTMLButtonElement;
    giveUpBtn?: HTMLButtonElement;
    hintBtn?: HTMLButtonElement;
    prevBtn: HTMLButtonElement;
    nextBtn: HTMLButtonElement;
    clock?: HTMLElement;
    clockText?: HTMLElement;
    clockBar?: HTMLElement;
  };

  static create(root: HTMLElement, card: CardRef, cfg: Config, extras: AppExtras): App | undefined {
    const games = parseGames(card.pgn);
    if (!games.length) {
      renderError(root, 'no readable game in the PGN field.');
      return undefined;
    }
    const puzzle = findPuzzle(games, card.n);
    if (!puzzle) {
      renderError(root, 'no move tagged [%kr ' + card.n + '] in the PGN.');
      return undefined;
    }
    return new App(root, card, cfg, extras, games, puzzle);
  }

  private constructor(
    private readonly root: HTMLElement,
    private readonly card: CardRef,
    private readonly cfg: Config,
    private readonly extras: AppExtras,
    games: KGame[],
    puzzle: PuzzleRef,
  ) {
    this.games = games;
    this.elapsed = extras.elapsed || 0;
    this.puzzle = puzzle;
    this.key = cardKey(card.pgn, card.n);
    this.view = {
      side: card.side,
      puzzle,
      tagged: allPuzzleMoves(games),
      showEval: cfg.showEval,
      evalOnPuzzleFront: cfg.evalOnPuzzleFront,
      revealed: new Set(),
    };
    if (card.side === 'front') {
      clearResult(this.key);
      this.run = new PuzzleRun(puzzle.position, acceptList(cfg), puzzle.gameMove.hint, cfg.strictMate, cardVisits(this.key));
      this.run.onlyLine = puzzle.game.headers.get('KRKind') === 'guess' && cfg.guessOnlyGameMove;
      // Load the play-out engines while the user thinks about the first move.
      if (cfg.playOut && !this.run.onlyLine) {
        const held = loadEngines();
        this.releaseEngines = held.release;
        this.engines = held.ready.catch(e => {
          console.warn('Knightly Review: no play-out —', e);
          return undefined;
        });
      }
    } else {
      this.result = loadResult(this.key);
      const r = this.result;
      const first = r && r.playout && r.played.length ? findNode(games, r.played[0]) : undefined;
      // Rebuild the play-out's moves as live nodes of the tree, so the back shows them.
      if (first && r!.playout) this.view.line = new Set(replayLine(first, r!.playout).map(n => n.id));
    }
    this.cursor = puzzle.position;
    this.build();
    this.start();
  }

  destroy(): void {
    // The play-out's engine answers may still be on their way: nothing they lead to may reach the next card.
    this.destroyed = true;
    this.releaseEngines?.();
    this.clearTimers();
    this.stopClockTimers();
    document.removeEventListener('visibilitychange', this.onVisibility);
    this.board.destroy();
  }

  // -------------------------------------------------------------------------
  // Layout

  private build(): void {
    const root = this.root;
    root.innerHTML = '';
    root.classList.add('kr-root', 'kr-' + this.card.side);
    root.appendChild(this.buildHeader());
    if (this.extras.warnings.length) {
      const w = this.extras.warnings;
      const banner = button(
        'kr-warn-banner',
        '⚠ Card settings: ' + w[0] + (w.length > 1 ? ' (+' + (w.length - 1) + ' more)' : ''),
        'Open the card settings',
        () => this.extras.openSettings(),
      );
      root.appendChild(banner);
    }

    const main = h('div', 'kr-main');
    const col = h('div', 'kr-board-col');
    const row = h('div', 'kr-board-row');

    const evalBar = h('div', 'kr-evalbar');
    const evalFill = h('div', 'kr-evalbar-fill');
    const evalText = h('div', 'kr-evalbar-text');
    evalBar.appendChild(evalFill);
    evalBar.appendChild(evalText);
    if (!this.cfg.showEval) evalBar.style.display = 'none';
    if (this.puzzle.position.turn === 'black') evalBar.classList.add('kr-flip');

    const wrap = h('div', 'kr-board-wrap');
    cancelZoom(wrap, root); // AnkiDroid's html zoom would otherwise shrink the board (see zoom.ts)
    const boardEl = h('div', 'kr-board');
    wrap.appendChild(boardEl);
    row.appendChild(evalBar);
    row.appendChild(wrap);
    let clock: HTMLElement | undefined;
    let clockText: HTMLElement | undefined;
    let clockBar: HTMLElement | undefined;
    if (this.run && this.cfg.timed && this.cfg.showClock) {
      clock = h('div', 'kr-clock');
      clock.setAttribute('aria-hidden', 'true');
      clockText = h('div', 'kr-clock-text');
      clockBar = h('div', 'kr-clock-bar');
      const track = h('div', 'kr-clock-track');
      track.appendChild(clockBar);
      clock.appendChild(clockText);
      clock.appendChild(track);
      col.appendChild(clock);
    }
    col.appendChild(row);

    const controls = h('div', 'kr-controls');
    const prevBtn = button('kr-prev', '◀', 'Previous move (←)', () => this.prev());
    const nextBtn = button('kr-next', '▶', 'Next move (→)', () => this.next());
    const backBtn = button('kr-back-to-puzzle', '↩ Back to puzzle', 'Back to the puzzle position', () =>
      this.goto(this.homeNode()),
    );
    controls.appendChild(prevBtn);
    controls.appendChild(nextBtn);
    controls.appendChild(backBtn);
    let giveUpBtn: HTMLButtonElement | undefined;
    let hintBtn: HTMLButtonElement | undefined;
    if (this.run && this.cfg.hints) {
      hintBtn = button('kr-hint', '💡 Hint', 'Get a hint (shown on the back)', () => this.useHint());
      controls.appendChild(hintBtn);
    }
    if (this.run) {
      giveUpBtn = button('kr-giveup', 'Show answer', 'Give up and show the answer (counts as failed)', () =>
        this.giveUp(),
      );
      controls.appendChild(giveUpBtn);
    }
    col.appendChild(controls);

    const status = h('div', 'kr-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    col.appendChild(status);

    const moves = h('div', 'kr-moves');
    main.appendChild(col);
    main.appendChild(moves);
    root.appendChild(main);

    this.els = { evalFill, evalText, evalBar, moves, status, backBtn, giveUpBtn, hintBtn, prevBtn, nextBtn, clock, clockText, clockBar };
    this.board = new Board(boardEl, this.puzzle.position.turn, this.introStart().fen, m => this.onUserMove(m));
    // Tapping the board (or any control) during the replay skips it.
    boardEl.addEventListener('mousedown', () => this.skipIntro(), true);
    boardEl.addEventListener('touchstart', () => this.skipIntro(), { capture: true, passive: true });
    // Any interaction on the back cancels a pending automatic grade.
    if (this.card.side === 'back') {
      root.addEventListener('mousedown', () => this.cancelGrade(), true);
      root.addEventListener('touchstart', () => this.cancelGrade(), { capture: true, passive: true });
    }
    this.drawClock(); // show the full time during the intro too
  }

  /** Menu under the Export button: the position on the board, as links and a FEN copy. */
  private toggleExport(): void {
    const wrap = this.exportEl;
    if (!wrap) return;
    const old = wrap.querySelector('.kr-export-menu');
    if (old) {
      old.remove();
      return;
    }
    const fen = this.cursor.fen;
    const menu = h('div', 'kr-export-menu');
    const link = (text: string, href: string) => {
      const a = h('a', 'kr-export-item', text);
      a.href = href;
      a.target = '_blank';
      a.rel = 'noopener';
      a.addEventListener('click', () => menu.remove());
      menu.appendChild(a);
    };
    link('Open in chess.com', 'https://www.chess.com/analysis?tab=analysis&fen=' + encodeURIComponent(fen));
    link('Open in Lichess', 'https://lichess.org/analysis/' + fen.replace(/ /g, '_'));
    const copy = button('kr-export-item', 'Copy FEN', 'Copy the position as FEN', () => {
      copyText(fen).then(ok => {
        copy.textContent = ok ? 'Copied ✓' : 'Copy failed';
        window.setTimeout(() => menu.remove(), 900);
      });
    });
    menu.appendChild(copy);
    wrap.appendChild(menu);
  }

  private buildHeader(): HTMLElement {
    const hd = this.puzzle.game.headers;
    const head = h('div', 'kr-head');
    head.appendChild(button('kr-gear', '⚙', 'Card settings', () => this.extras.openSettings()));
    if (desktopBridge()) {
      // #99: on Anki desktop the puzzle can be dismissed here (suspended, never made again, next card)
      head.appendChild(button('kr-dismiss', '🚫', "Don't show this puzzle again", () => dismissPuzzle()));
    }
    const exportWrap = h('span', 'kr-export');
    exportWrap.appendChild(button('kr-export-btn', '⤴', 'Export this position: chess.com, Lichess, copy FEN', () => this.toggleExport()));
    head.appendChild(exportWrap);
    this.exportEl = exportWrap;
    const player = (color: 'White' | 'Black') => {
      const name = hd.get(color) || '?';
      const elo = hd.get(color + 'Elo');
      const s = h('span', 'kr-player kr-player-' + color.toLowerCase());
      s.appendChild(h('span', 'kr-dot'));
      s.appendChild(document.createTextNode(name + (elo && elo !== '?' ? ' (' + elo + ')' : '')));
      return s;
    };
    const players = h('div', 'kr-players');
    players.appendChild(player('White'));
    players.appendChild(h('span', 'kr-vs', '–'));
    players.appendChild(player('Black'));
    head.appendChild(players);

    const meta: string[] = [];
    const ev = hd.get('Event');
    const date = hd.get('Date') || hd.get('UTCDate');
    if (ev && ev !== '?') meta.push(ev);
    if (date && !/^\?/.test(date)) meta.push(date.replace(/\.\?\?/g, ''));
    if (this.games.length > 1) meta.push('Game ' + (this.puzzle.game.index + 1) + ' of ' + this.games.length);
    const site = hd.get('Site');
    const link = site && /^https?:\/\//.test(site) ? site : undefined;
    if (meta.length || link) {
      const metaEl = h('div', 'kr-meta', meta.join(' · '));
      if (link) {
        const a = h('a', 'kr-site', 'View game');
        a.href = link;
        a.target = '_blank';
        a.rel = 'noopener';
        if (meta.length) metaEl.appendChild(document.createTextNode(' · '));
        metaEl.appendChild(a);
      }
      head.appendChild(metaEl);
    }
    return head;
  }

  // -------------------------------------------------------------------------
  // Flow

  /** Mainline nodes from the game start to the puzzle position. */
  private introPath(): KNode[] {
    const path: KNode[] = [];
    for (let n: KNode | undefined = this.puzzle.position; n; n = n.parent) path.unshift(n);
    return path;
  }

  /** Position the board is created with, so the first animation is the intended one. */
  private introStart(): KNode {
    const pos = this.puzzle.position;
    if (this.card.side !== 'front') return pos;
    if (this.cfg.intro === 'fullGame') return this.puzzle.game.root;
    return pos.parent || pos;
  }

  private start(): void {
    if (this.card.side === 'back') {
      this.render();
      if (!this.extras.resumed) this.scheduleGrade();
      return;
    }
    const path = this.introPath();
    if (this.cfg.intro === 'fullGame' && path.length > 2) {
      this.replaying = true;
      this.cursor = path[0];
      this.render();
      path.slice(1).forEach((n, i) =>
        this.later(() => {
          this.cursor = n;
          if (n === this.puzzle.position) {
            this.replaying = false;
            this.armClock();
          }
          this.render();
        }, (i + 1) * this.cfg.introMoveDelay),
      );
      return;
    }
    // Board starts on the position before; animate the opponent's last move.
    this.cursor = this.introStart();
    this.render();
    this.cursor = this.puzzle.position;
    this.later(() => {
      this.render();
      this.armClock();
    }, 250);
  }

  // -------------------------------------------------------------------------
  // Clock (timed puzzles). Timestamps, not a counter, so a phone in the background
  // can't drift; only the user's own thinking time counts.

  private get timed(): boolean {
    return !!this.run && this.cfg.timed;
  }

  /**
   * The user is still answering the puzzle's first move, the move the clock times. The play-out after it is
   * untimed (#87): the clock stops at the accepted first move, as it would on a card without a play-out.
   */
  private get answering(): boolean {
    return !!this.run && this.run.status === 'playing' && !this.playout && !this.waiting;
  }

  private elapsedNow(): number {
    return this.elapsed + (this.runningSince === undefined ? 0 : Date.now() - this.runningSince);
  }

  /** The intro is over: the clock may start. */
  private armClock(): void {
    if (!this.timed || this.clockArmed) return;
    this.clockArmed = true;
    document.addEventListener('visibilitychange', this.onVisibility);
    if (this.els.clock) this.clockTick = window.setInterval(() => this.drawClock(), 250);
    this.syncClock();
  }

  /** Run the clock exactly while the user is to move, and arm or clear the timeout. */
  private syncClock(): void {
    if (!this.timed || !this.clockArmed) return;
    const should = this.answering && !this.busy && !this.replaying && !this.paused && !document.hidden;
    if (should && this.runningSince === undefined) {
      this.runningSince = Date.now();
    } else if (!should && this.runningSince !== undefined) {
      this.elapsed += Date.now() - this.runningSince;
      this.runningSince = undefined;
    }
    if (this.timeoutTimer !== undefined) {
      clearTimeout(this.timeoutTimer);
      this.timeoutTimer = undefined;
    }
    if (should && this.cfg.timeAffects === 'fail')
      this.timeoutTimer = window.setTimeout(() => this.onTimeout(), Math.max(0, this.cfg.timeLimit * 1000 - this.elapsedNow()));
    this.drawClock();
  }

  private stopClockTimers(): void {
    if (this.clockTick !== undefined) clearInterval(this.clockTick);
    if (this.timeoutTimer !== undefined) clearTimeout(this.timeoutTimer);
    this.clockTick = this.timeoutTimer = undefined;
  }

  private drawClock(): void {
    const { clock, clockText, clockBar } = this.els;
    if (!clock || !clockText || !clockBar) return;
    const limit = this.cfg.timeLimit * 1000;
    const left = limit - this.elapsedNow();
    clockText.textContent = left >= 0 ? Math.ceil(left / 1000) + ' s' : '+' + Math.ceil(-left / 1000) + ' s over';
    clockBar.style.width = Math.max(0, Math.min(100, (left / limit) * 100)).toFixed(1) + '%';
    clock.classList.toggle('kr-clock-low', left >= 0 && left <= limit * 0.2);
    clock.classList.toggle('kr-clock-over', left < 0);
    clock.classList.toggle('kr-clock-paused', this.runningSince === undefined && this.answering);
  }

  private onTimeout(): void {
    this.timeoutTimer = undefined;
    const run = this.run;
    if (!run || !this.answering || this.busy) return;
    this.elapsed = this.cfg.timeLimit * 1000;
    this.runningSince = undefined;
    const out = run.timeout();
    if (out.kind === 'failed') this.cursor = out.at;
    this.failMove = undefined;
    this.persist();
    this.render();
    this.finish();
  }

  /** Stop anything time-based the user might miss (settings dialog opening). */
  pause(): void {
    this.paused = true;
    this.skipIntro();
    this.cancelGrade();
    this.syncClock();
  }

  /** The settings dialog closed without a re-mount: carry on. */
  resume(): void {
    this.paused = false;
    this.syncClock();
  }

  /** Thinking time spent so far (ms). */
  elapsedMs(): number {
    return this.elapsedNow();
  }

  /** Thinking time worth carrying into a re-mounted attempt: none once this one is over. */
  carriedElapsedMs(): number | undefined {
    const p = this.playout;
    // loading the engines after the first move: the play-out is about to start
    const on = p ? p.status === 'playing' : !!this.waiting || (!!this.run && this.run.status === 'playing');
    return on ? this.elapsedNow() : undefined;
  }

  private skipIntro(): void {
    if (!this.replaying) return;
    this.clearTimers();
    this.replaying = false;
    this.cursor = this.puzzle.position;
    this.armClock();
    this.render();
  }

  private later(f: () => void, ms: number): void {
    if (this.destroyed) return;
    this.timers.push(window.setTimeout(f, ms));
  }

  private clearTimers(): void {
    this.timers.forEach(t => clearTimeout(t));
    this.timers = [];
  }

  /** Front: the attempt is over — flip (or not) according to afterAnswer. */
  private finish(): void {
    if (this.cfg.afterAnswer === 'stay') return;
    if (!canControlReviewer()) {
      this.manualNote = 'Show the answer to continue.';
      this.render();
      return;
    }
    this.later(() => {
      if (!showAnswer()) {
        this.manualNote = 'Show the answer to continue.';
        this.render();
      }
    }, this.cfg.flipDelay);
  }

  /** Back: grade automatically after a delay, unless the user interacts. */
  private scheduleGrade(): void {
    const r = this.result;
    if (this.cfg.afterAnswer !== 'grade' || !r || r.graded) return;
    if (!canAnswerCard()) {
      // AnkiMobile, AnkiWeb, AnkiDroid's new study screen: its buttons grade (said on every back: else it just waits)
      this.manualNote = 'Automatic grading is not available here — grade with the answer buttons.';
      this.renderStatus();
      return;
    }
    // a desktop previewer ignores a grade: no countdown there (the add-on tells which window it is)
    this.gradeWait = true;
    // not after a tap meanwhile, on another card, or once this card is gone
    const waiting = () => this.gradeWait && this.result === r && !this.destroyed;
    void inReviewer()
      .then(yes => {
        if (!waiting()) return undefined;
        if (yes) return seenOnce('autograde');
        this.gradeWait = false; // a previewer: no grade, and nothing to cancel
        return undefined;
      })
      .then(seen => {
        if (seen === undefined || !waiting()) return;
        this.gradeWait = false;
        this.startGrade(r, !seen);
      });
  }

  private startGrade(r: StoredResult, first: boolean): void {
    if (this.gradePending || r.graded) return;
    const { ease, slow } = pickEase(r, this.cfg);
    this.gradePending = {
      ease,
      label: EASE_LABELS[ease] + (slow ? ': slower than ' + (r.limitMs !== undefined ? r.limitMs / 1000 : this.cfg.timeLimit) + ' s' : ''),
      first, // shown once: however the card is then graded (its buttons, the bar's)
    };
    this.renderStatus();
    this.later(() => {
      if (!this.gradePending) return;
      this.gradePending = undefined;
      saveResult({ ...r, graded: true });
      if (!answerCard(ease)) {
        this.manualNote = 'Automatic grading is not available here — grade manually.';
        this.renderStatus();
      }
    }, this.gradePending.first ? Math.max(this.cfg.gradeDelay, FIRST_GRADE_MS) : this.cfg.gradeDelay);
  }

  cancelGrade(): void {
    if (this.gradeWait) {
      this.gradeWait = false; // a tap before the countdown began (maybe in a previewer, which never grades): none begins
      return;
    }
    if (!this.gradePending) return;
    const first = this.gradePending.first;
    this.gradePending = undefined;
    this.manualNote = 'Automatic grading cancelled — grade manually.' + (first ? ' To turn it off: ⚙ → Then.' : '');
    this.renderStatus();
  }

  private useHint(): void {
    const run = this.run;
    this.skipIntro();
    if (!run || run.status !== 'playing' || this.busy) return;
    if (!run.hint()) return;
    this.cursor = run.cur;
    this.render();
  }

  /** Where "Back to puzzle" goes: the position to answer, or where it ended. */
  private homeNode(): KNode {
    const p = this.playout;
    if (p) return p.status === 'playing' ? p.cur : p.line[p.line.length - 1] || p.first;
    if (this.run && this.run.status === 'playing') return this.run.cur;
    if (this.run && this.run.failure) return this.run.failure.at;
    return this.puzzle.position;
  }

  goto(node: KNode): void {
    this.skipIntro();
    this.cursor = node;
    this.render();
  }

  prev(): void {
    if (this.replaying) return this.skipIntro();
    if (this.cursor.parent) this.goto(this.cursor.parent);
  }

  next(): void {
    if (this.replaying) return this.skipIntro();
    const c = visibleChildren(this.cursor, this.view)[0];
    if (c) this.goto(c);
  }

  private onUserMove(move: Move): void {
    if (this.playout) {
      this.onPlayOutMove(move);
      return;
    }
    const run = this.run;
    if (!run || run.status !== 'playing' || this.busy) return;
    const first = run.isFirst;
    // A review note (#138): a move the note does not accept is judged by lite, and Maia answers it.
    if (first && this.engines && isReviewNote(this.puzzle.game.headers) && !run.notesAccept(move)) {
      void this.judgeReviewMove(move);
      return;
    }
    let out: Outcome;
    try {
      out = run.play(move);
    } catch (_) {
      this.render();
      return;
    }
    this.failMove = out.kind === 'failed' ? move : undefined;
    if (out.kind === 'failed') {
      this.cursor = out.at;
      this.persist();
      this.render();
      this.finish();
      return;
    }
    this.view.revealed.add(out.played.id);
    this.cursor = out.played;
    this.busy = true;
    if (first && this.engines) {
      this.startPlayOut(out);
      return;
    }
    this.render();
    this.continueTree(out);
  }

  /**
   * A review note's first move the note does not accept (#138): lite judges it (`answerReview`); an accepted move
   * shows Maia's reply and ends the puzzle, a rejected one fails it. An engine error accepts the move (not the user's
   * doing), as the play-out does.
   */
  private async judgeReviewMove(move: Move): Promise<void> {
    const run = this.run!;
    this.busy = true;
    this.waiting = 'Judging the move…';
    this.render();
    const engines = await this.engines!;
    let accepted = true;
    let reply: string | undefined;
    let loss = 0;
    this.reviewAnnotated = run.accepted()[0];
    // A line judged before (synced in the note's Judged field) is accepted again without a search (#138).
    const uci = makeUci(move);
    const synced = syncedJudged(this.key);
    const known = Object.values(synced).find(l => l.moves[0] === uci);
    if (engines) {
      const hd = this.puzzle.game.headers;
      const elo = (c: string) => parseInt(hd.get(c + 'Elo') || '', 10);
      const me = run.userColor === 'white' ? 'White' : 'Black';
      const them = me === 'White' ? 'Black' : 'White';
      const userElo = elo(me) || elo(them) || 1500;
      const before = run.cur.fen;
      const p = positionOf(run.cur);
      p.play(move);
      try {
        const a = await answerReview(engines, before, makeFen(p.toSetup()), uci, !!known, userElo);
        accepted = a.accepted;
        reply = a.reply;
        loss = a.loss;
      } catch (e) {
        console.warn('Knightly Review: review judgement —', e);
      }
    } else accepted = false;
    this.waiting = undefined;
    if (this.destroyed) return;
    const out = run.judged(move, accepted, reply);
    if (out.kind === 'failed') {
      this.busy = false;
      this.failMove = move;
      this.cursor = out.at;
      this.persist();
      this.render();
      this.finish();
      return;
    }
    this.view.revealed.add(out.played.id);
    this.cursor = out.played;
    // The line the card judged goes to the note's Judged field (desktop only: the bridge is absent on AnkiDroid).
    // A known line counts one more play-through; a new one is stored with Maia's reply.
    const moves = known ? known.moves : [uci, ...(reply ? [reply] : [])];
    desktopBridge()?.('kr:judged:' + judgedPayload(this.key, moves, known ? known.loss : loss, synced));
    this.render();
    this.continueTree(out);
  }

  /** The tree's own reply to an accepted move (the card without a play-out). */
  private continueTree(out: Extract<Outcome, { kind: 'continue' | 'solved' }>): void {
    const reply = out.reply;
    if (!reply) {
      this.busy = false;
      this.persist();
      this.render();
      this.finish();
      return;
    }
    this.later(() => {
      this.view.revealed.add(reply.id);
      this.busy = false;
      this.cursor = reply;
      if (out.kind === 'solved') this.persist();
      this.render();
      if (out.kind === 'solved') this.finish();
    }, this.cfg.autoReplyDelay);
  }

  // -------------------------------------------------------------------------
  // Play-out (#87)

  /** After the accepted first move: play on with the engines, or (when they can't load) go on with the tree. */
  private startPlayOut(out: Extract<Outcome, { kind: 'continue' | 'solved' }>): void {
    this.waiting = 'Loading the opponent…';
    this.render();
    void this.engines!.then(engines => {
      if (this.destroyed) return;
      if (!engines) {
        this.waiting = undefined;
        this.render(); // "Loading the opponent…" goes now, not after the reply's delay
        this.continueTree(out);
        return;
      }
      const hd = this.puzzle.game.headers;
      const elo = (c: string) => parseInt(hd.get(c + 'Elo') || '', 10);
      const me = this.run!.userColor === 'white' ? 'White' : 'Black';
      const them = me === 'White' ? 'Black' : 'White';
      const userElo = elo(me) || elo(them) || 1500;
      this.playout = new PlayOut(out.played, {
        engines,
        range: this.cfg.playOutRange / 100,
        moves: this.playOutMoves(),
        hints: this.cfg.hints, // hints off: a slip is only warned about
        userElo,
        opponentElo: elo(them) || userElo,
        onConfirm: () => {
          this.waiting = 'Judging that again, more carefully…';
          this.render();
        },
      });
      this.waiting = 'The opponent is thinking…';
      this.render();
      this.playOutStep(this.playout.begin());
    });
  }

  private onPlayOutMove(move: Move): void {
    const p = this.playout!;
    if (p.status !== 'playing' || this.busy) return;
    if (!positionOf(p.cur).isLegal(move)) {
      this.render();
      return;
    }
    this.busy = true;
    this.waiting = 'The opponent is thinking…';
    this.slip = undefined;
    const step = p.play(move);
    const played = p.line[p.line.length - 1];
    this.view.revealed.add(played.id);
    this.cursor = played;
    this.render();
    this.playOutStep(step);
  }

  /** Show the opponent's reply, or the end of the play-out. */
  private playOutStep(step: Promise<Step>): void {
    const started = Date.now();
    step.then(
      s => {
        if (this.destroyed) return;
        // the reply waits at least autoReplyDelay, like the tree's replies
        this.later(() => {
          this.busy = false;
          this.waiting = undefined;
          if (s.kind === 'reply' || s.reply) {
            const r = s.kind === 'reply' ? s.reply : s.reply!;
            this.view.revealed.add(r.id);
            this.cursor = r;
          }
          if (s.kind === 'reply' && s.slip) this.slip = s.slip;
          if (s.kind === 'end') this.persist();
          this.render();
          if (s.kind === 'end') this.finish();
        }, Math.max(0, this.cfg.autoReplyDelay - (Date.now() - started)));
      },
      e => {
        if (this.destroyed) return;
        console.warn('Knightly Review: the play-out stopped —', e);
        this.busy = false;
        this.waiting = undefined;
        this.playout!.stop(); // not the user's fault: it doesn't fail the card
        this.manualNote = 'The engines stopped (' + String((e && e.message) || e) + ').';
        this.persist();
        this.render();
        this.finish();
      },
    );
  }

  private giveUp(): void {
    // Loading the engines or waiting for a reply: the play-out is about to start or go on.
    if (this.waiting) return;
    if (this.playout) {
      if (this.playout.status !== 'playing' || this.busy) return;
      this.playout.giveUp();
      this.persist();
      this.render();
      this.finish();
      return;
    }
    const run = this.run;
    if (!run || run.status !== 'playing') return;
    const out = run.giveUp();
    if (out.kind === 'failed') this.cursor = out.at;
    this.persist();
    this.render();
    this.finish();
  }

  private persist(): void {
    const run = this.run;
    const p = this.playout;
    if (!run || (p ? p.status === 'playing' : run.status === 'playing')) return;
    this.syncClock(); // stops the clock
    this.stopClockTimers();
    this.drawClock();
    const f = run.failure;
    const timed = this.timed && this.clockArmed;
    const elapsedMs = timed ? Math.round(this.elapsed) : undefined;
    const end = p && p.end;
    saveResult({
      key: this.key,
      status: (p ? p.status : run.status) as 'solved' | 'failed',
      playout: p ? lineUcis(p) : undefined,
      playoutEnd: end ? { why: end.why, best: end.best, now: end.now, maia: end.maia, draw: end.draw } : undefined,
      played: run.played.map(n => n.id),
      reason: f && f.reason,
      failAt: f && f.at.id,
      failSan: f && f.san,
      failNode: f && f.node && f.node.id,
      failUci: this.failMove && makeUci(this.failMove),
      draw: p ? end && end.draw : run.draw,
      hints: run.hintsUsed + (p ? p.slips.length : 0), // a slip's shown move is a hint (#87)
      elapsedMs,
      limitMs: timed ? this.cfg.timeLimit * 1000 : undefined,
      timedOut: timed ? (f && f.reason === 'timeout') || elapsedMs! > this.cfg.timeLimit * 1000 : undefined,
    });
  }

  // -------------------------------------------------------------------------
  // Rendering

  private render(showBoard = true): void {
    const node = this.cursor;
    const run = this.run;
    const p = this.playout;
    const movable = p
      ? p.status === 'playing' && !this.busy && node === p.cur
      : !!run && run.status === 'playing' && !this.busy && !this.replaying && node === run.cur;
    const playing = p ? p.status === 'playing' : !!run && run.status === 'playing';
    if (showBoard) this.board.show(node, { movable, shapes: this.shapesFor(node) });
    this.root.setAttribute('data-fen', node.fen); // for tests and debugging
    if (!p) this.root.removeAttribute('data-playout');
    else this.root.setAttribute('data-playout', p.strikes + ' strikes, ' + p.slips.length + ' slips, best ' + p.best.toFixed(3)); // for tests
    if (this.exportEl) {
      const m = this.exportEl.querySelector('.kr-export-menu');
      if (m) m.remove();
    }
    this.renderEval(node);
    this.renderMoves();
    this.renderStatus();
    const home = this.homeNode();
    this.els.backBtn.style.visibility = node === home ? 'hidden' : 'visible';
    this.els.prevBtn.disabled = !node.parent;
    this.els.nextBtn.disabled = !visibleChildren(node, this.view).length;
    this.syncClock();
    if (this.els.giveUpBtn) {
      this.els.giveUpBtn.style.display = playing ? '' : 'none';
      this.els.giveUpBtn.disabled = !!this.waiting;
    }
    if (this.els.hintBtn) {
      // the button is for the first move; in the play-out a slip shows its hint by itself (#87)
      this.els.hintBtn.style.display = playing && !p ? '' : 'none';
      this.els.hintBtn.disabled = !run || !run.hasMoreHints() || this.busy;
    }
  }

  private renderEval(node: KNode): void {
    const { evalBar, evalFill, evalText } = this.els;
    const ev = node.eval;
    const hidden = evalHidden(node, this.view) || annotationsHidden(node, this.view);
    if (!ev || hidden) {
      evalBar.classList.add('kr-evalbar-none');
      evalFill.style.height = '50%';
      evalText.textContent = hidden && ev ? '?' : '';
      evalBar.title = hidden && ev ? 'Evaluation hidden' : 'No evaluation';
      return;
    }
    evalBar.classList.remove('kr-evalbar-none');
    evalFill.style.height = (whiteShare(ev) * 100).toFixed(1) + '%';
    evalText.textContent = formatEval(ev);
    evalBar.title = 'Evaluation: ' + formatEval(ev);
  }

  private arrow(n: KNode, brush: string, label?: string): DrawShape | undefined {
    if (!n.move) return undefined;
    const [orig, dest] = chessgroundMove(n.move) as Key[];
    const s: DrawShape = { orig, dest, brush };
    if (label) s.label = { text: label };
    return s;
  }

  private shapesFor(node: KNode): DrawShape[] {
    const shapes: DrawShape[] = [];
    const push = (s?: DrawShape) => s && shapes.push(s);
    const glyph = (n: KNode) => {
      const i = nagInfo(n.nags);
      return i ? i.glyph : undefined;
    };
    const run = this.run;

    const p = this.playout;
    // a slip's better move: while it is the last one, and once the play-out is over
    const shown = p && p.slips.find(s => s.at === node);
    if (shown && (shown === this.slip || p!.status !== 'playing')) {
      push(this.moveArrow(parseUci(shown.best)!, 'green'));
      push(this.moveArrow(parseUci(shown.played.uci!)!, 'red'));
    } else if (run && run.status === 'playing' && node === run.cur && !this.replaying) {
      run.hints.forEach(hint => {
        if (hint.kind === 'piece') hint.squares.forEach(sq => push({ orig: makeSquare(sq) as Key, brush: 'yellow' }));
      });
    } else if (run && run.failure && node === run.failure.at) {
      acceptedMoves(node, node === run.start, acceptList(this.cfg), this.cfg.strictMate, this.onlyLine()).forEach(n => push(this.arrow(n, 'green', glyph(n))));
      if (this.failMove) push(this.moveArrow(this.failMove, 'red'));
    } else if (!run && node === this.puzzle.position) {
      const accepted = acceptedMoves(node, true, acceptList(this.cfg), this.cfg.strictMate, this.onlyLine());
      accepted.forEach(n => push(this.arrow(n, 'green', glyph(n))));
      if (!this.gameMoveIsAnswer()) push(this.arrow(this.puzzle.gameMove, 'red', glyph(this.puzzle.gameMove)));
      const mine = this.userFirstMove();
      if (mine && !accepted.concat([this.puzzle.gameMove]).some(n => n.uci === mine.uci))
        push(this.moveArrow(mine.move, 'blue'));
    } else if (!run && this.result && this.result.failAt === node.id && this.result.failAt !== this.puzzle.position.id) {
      acceptedMoves(node, false, acceptList(this.cfg), this.cfg.strictMate, this.onlyLine()).forEach(n => push(this.arrow(n, 'green', glyph(n))));
      if (this.result.failUci) push(this.moveArrow(parseUci(this.result.failUci), 'red'));
    }
    if (!shapes.length && !shapesHidden(node, this.view))
      node.shapes.forEach(s => push({ orig: makeSquare(s.from) as Key, dest: makeSquare(s.to) as Key, brush: s.color }));
    push(this.nagBadge(node));
    return shapes;
  }

  /** The move's classification as a round badge on the corner of the square it landed on. */
  private nagBadge(node: KNode): DrawShape | undefined {
    if (!node.move || nagHidden(node, this.view)) return undefined;
    const info = nagInfo(node.nags);
    if (!info) return undefined;
    const dest = chessgroundMove(node.move)[1] as Key;
    const size = info.glyph.length > 1 ? 30 : 38;
    const html =
      '<circle cx="80" cy="20" r="19" fill="' + NAG_COLORS[info.cls] + '" stroke="#fff" stroke-width="3"/>' +
      '<text x="80" y="21" text-anchor="middle" dominant-baseline="central" font-family="sans-serif" font-weight="700" font-size="' + size + '" fill="#fff">' +
      info.glyph +
      '</text>';
    return { orig: dest, customSvg: { html, center: 'orig' } };
  }

  private moveArrow(move: Move | undefined, brush: string): DrawShape | undefined {
    if (!move) return undefined;
    const [orig, dest] = chessgroundMove(move) as Key[];
    return { orig, dest, brush };
  }

  /** On the back: the user's first move from the stored result. */
  private userFirstMove(): { uci: string; move: Move | undefined; node?: KNode } | undefined {
    const r = this.result;
    if (!r) return undefined;
    if (r.played.length) {
      const n = findNode(this.games, r.played[0]);
      return n && n.uci ? { uci: n.uci, move: n.move, node: n } : undefined;
    }
    if (r.failAt === this.puzzle.position.id && r.failUci) {
      const n = r.failNode ? findNode(this.games, r.failNode) : undefined;
      return { uci: r.failUci, move: parseUci(r.failUci), node: n };
    }
    return undefined;
  }

  private renderStatus(): void {
    const el = this.els.status;
    el.innerHTML = '';
    el.className = 'kr-status';
    const line = (cls: string, ...parts: (string | Node)[]) => {
      const d = h('div', cls);
      parts.forEach(p => d.appendChild(typeof p === 'string' ? document.createTextNode(p) : p));
      el.appendChild(d);
      return d;
    };
    const toMove = capitalize(this.puzzle.position.turn) + ' to move';
    const run = this.run;

    const note = () => this.manualNote && line('kr-status-sub kr-status-note', this.manualNote);

    if (run && (this.playout || this.waiting)) {
      this.playOutStatus(line);
      note();
      return;
    }
    if (run) {
      if (this.replaying) {
        line('kr-status-main', 'Replaying the game…');
        line('kr-status-sub', 'Tap the board to skip to the puzzle.');
        return;
      }
      if (run.status === 'playing') {
        if (run.played.length) {
          const last = run.played[run.played.length - 1];
          el.classList.add('kr-good');
          line('kr-status-main', this.moveBadge(last), ' — keep going');
        } else line('kr-status-main', toMove + ' — find the best move.');
        run.hints.forEach(hint =>
          line(
            'kr-status-hint',
            '💡 ' + (hint.kind === 'text' ? hint.text : 'Move the highlighted piece' + (hint.squares.length > 1 ? 's' : '') + '.'),
          ),
        );
        return;
      }
      const again = this.cfg.afterAnswer === 'grade' && canAnswerCard() ? '.' : ' — press Again.';
      if (run.status === 'solved') {
        el.classList.add('kr-good');
        const how = run.hintsUsed ? '✓ Solved with ' + hintCount(run.hintsUsed) + ' — ' : '✓ Solved — ';
        line('kr-status-main', how, this.moveBadge(run.played[0]));
        // The explanation of an accepted move too (a tagged move keeps it hidden on the front).
        const first = run.played[0];
        if (first.puzzleId === undefined && first.why) line('kr-status-sub', first.why);
        const last = run.line[run.line.length - 1];
        if (run.draw) line('kr-status-sub', run.draw);
        else if (last && last.comment) line('kr-status-comment', last.comment);
        note();
        return;
      }
      const f = run.failure!;
      el.classList.add('kr-bad');
      if (f.reason === 'gaveup') line('kr-status-main', '✗ Answer shown' + again);
      else if (f.reason === 'timeout') line('kr-status-main', '✗ Time ran out at ' + this.cfg.timeLimit + ' s' + again);
      else if (f.reason === 'unknown') line('kr-status-main', '✗ ' + f.san + ' is not in the analysis' + again);
      else if (f.reason === 'judged') line('kr-status-main', '✗ ' + f.san + ' gives up too much against the best move' + again);
      else {
        const miss = mateMiss(f.at, f.node!, this.cfg.strictMate);
        // Its NAG may say "! Good": the mate rule is what rejected it, so say that instead.
        if (miss) line('kr-status-main', '✗ ' + f.node!.san + ' ' + this.mateMissText(miss) + again);
        else line('kr-status-main', '✗ ', this.moveBadge(f.node!), again);
        if (f.node!.comment) line('kr-status-comment', f.node!.comment);
        // The explanation of the move (`[%why]`) replaces the generic note, and tells what a missed mate costs;
        // a tagged move keeps it hidden.
        const why = f.node!.puzzleId === undefined ? f.node!.why : undefined;
        if (why) line('kr-status-sub', why);
        else if (!miss && f.at === run.start && !nagInfo(f.node!.nags)) line('kr-status-sub', NEUTRAL_NOTE);
      }
      this.acceptedLine(line, f.at, f.at === run.start);
      note();
      return;
    }

    // Back
    const r = this.result;
    const mine = this.userFirstMove();
    // The thinking time of a timed card. `solvedAs` words a good result ("Solved in", or "First move in" before a
    // play-out, where the clock timed only the first move); without it, the plain time.
    const timeLine = (solvedAs: string | undefined) => {
      if (!r || r.elapsedMs === undefined || r.reason === 'timeout') return;
      const limit = r.limitMs !== undefined ? r.limitMs / 1000 : this.cfg.timeLimit;
      const took = secs(r.elapsedMs);
      line(
        'kr-status-sub',
        solvedAs
          ? r.timedOut
            ? solvedAs + took + ', over the ' + limit + ' s limit.'
            : solvedAs + took + ' of ' + limit + ' s.'
          : 'Time: ' + took + ' of ' + limit + ' s.',
      );
    };
    if (r && r.playoutEnd && mine && mine.node) {
      el.classList.add(r.status === 'solved' ? 'kr-good' : 'kr-bad');
      line('kr-status-main', (r.status === 'solved' ? '✓ ' : '✗ ') + 'You played ', this.moveBadge(mine.node), ', then played it out:');
      line('kr-status-sub', this.endText(r.playoutEnd, r.playout ? r.playout.length : 0));
      // the first move was accepted, so its explanation holds whatever the play-out did
      if (mine.node.why) line('kr-status-sub', mine.node.why);
      if (r.hints) line('kr-status-sub', 'Used ' + hintCount(r.hints) + '.');
      timeLine('First move in ');
    } else if (r) {
      el.classList.add(r.status === 'solved' ? 'kr-good' : 'kr-bad');
      const mark = r.status === 'solved' ? '✓ Solved — you played ' : '✗ You played ';
      if (r.status === 'failed' && r.reason === 'gaveup' && !r.played.length) line('kr-status-main', '✗ Answer shown.');
      else if (r.status === 'failed' && r.reason === 'timeout' && !r.played.length)
        line('kr-status-main', '✗ Time ran out at ' + this.cfg.timeLimit + ' s.');
      else if (mine && mine.node) {
        const miss = r.status === 'failed' && r.reason === 'rejected' && !r.played.length ? mateMiss(this.puzzle.position, mine.node, this.cfg.strictMate) : undefined;
        if (miss) line('kr-status-main', mark + mine.node.san + ', which ' + this.mateMissText(miss) + '.');
        else line('kr-status-main', mark, this.moveBadge(mine.node));
      }
      else if (r.failSan && r.failAt === this.puzzle.position.id) line('kr-status-main', mark + r.failSan + ' (not analysed)');
      if (r.status === 'failed' && r.played.length) {
        const at = r.failAt ? findNode(this.games, r.failAt) : undefined;
        if (r.reason === 'timeout') line('kr-status-sub', 'Then time ran out at ' + this.cfg.timeLimit + ' s.');
        else line('kr-status-sub', 'Then missed ' + (r.failSan || 'the continuation') + (at && at.san ? ' after ' + at.san : '') + '.');
      }
      if (r.draw) line('kr-status-sub', r.draw);
      if (r.status === 'solved' && mine && mine.node && mine.node.why) line('kr-status-sub', mine.node.why);
      if (r.status === 'failed' && r.reason === 'rejected' && !r.played.length && mine && mine.node) {
        if (mine.node.why) line('kr-status-sub', mine.node.why);
        else if (!nagInfo(mine.node.nags)) line('kr-status-sub', NEUTRAL_NOTE);
      }
      if (r.hints) line('kr-status-sub', 'Used ' + hintCount(r.hints) + '.');
      timeLine(r.status === 'solved' ? 'Solved in ' : undefined);
    } else line('kr-status-main', toMove + '.');
    this.acceptedLine(line, this.puzzle.position, true);
    if (this.isGuess()) line('kr-status-sub', this.guessPlayer() + ' played: ', this.moveBadge(this.puzzle.gameMove));
    else if (!this.gameMoveIsAnswer())
      line('kr-status-sub', this.mistakeLabel() + ' ', this.moveBadge(this.puzzle.gameMove));
    if (this.puzzle.gameMove.hint) line('kr-status-sub', '💡 Hint: ' + this.puzzle.gameMove.hint);
    if (this.gradePending) {
      line('kr-status-sub kr-status-note', 'Marking as ' + this.gradePending.label + '… tap anywhere to cancel.');
      if (this.gradePending.first)  // the first time on this device: why, and where to change it
        line('kr-status-sub kr-status-note', 'The card grades itself from how you did. To grade it yourself: ⚙ → Then.');
    }
    // A review note's judged answer: the annotated line the note accepts, with its explanation (#138)
    const finished = this.run ? (this.run as PuzzleRun).status !== 'playing' : false;
    if (finished && this.reviewAnnotated) {
      const a = this.reviewAnnotated;
      line('kr-status-sub', 'Annotated line: ' + (a.san ?? '') + (a.comment ? ' — ' + a.comment : ''));
    }
    note();
  }

  /** The play-out's length: the card's own target (`[%krt N]`, from the note), else the setting's. */
  private playOutMoves(): number {
    const n = this.puzzle.gameMove.playOutMoves;
    return n ? Math.min(30, Math.max(2, n)) : this.cfg.playOutMoves; // the setting's bounds, for a note edited by hand
  }

  /** Front: the play-out's status line. */
  private playOutStatus(line: (cls: string, ...parts: (string | Node)[]) => HTMLElement): void {
    const el = this.els.status;
    const p = this.playout;
    if (!p || p.status === 'playing') {
      el.classList.add('kr-good');
      const slip = this.slip;
      // a miss: the next move must win the advantage back (to within the range of the best), or the card fails
      const back = 'Win it back with your next move, or the play-out ends.';
      if (slip && !this.busy) {
        el.classList.remove('kr-good');
        line('kr-status-main', 'That let your advantage slip (' + pctOf(slip.was) + ' → ' + pctOf(slip.now) + ').');
        line('kr-status-sub', this.slipText(slip) + ' ' + back);
      } else if (p && p.strikes && !this.busy) {
        el.classList.remove('kr-good'); // a miss with no move to show (the reply cost it, or older engines)
        line('kr-status-main', 'Your advantage is down (' + pctOf(p.best) + ' → ' + pctOf(p.now) + ').');
        line('kr-status-sub', back);
      } else line('kr-status-main', p && p.played > 1 ? 'Keep your advantage.' : '✓ Good — now play it out.');
      // `played` counts the user's moves made: while one is being answered, it is the move shown
      if (p) {
        const n = this.busy ? p.played : p.played + 1;
        const of = this.playOutMoves();
        line('kr-status-sub', 'Move ' + Math.min(n, of) + ' of ' + of + '.');
      }
      if (this.waiting) line('kr-status-sub', this.waiting);
      return;
    }
    el.classList.add(p.status === 'solved' ? 'kr-good' : 'kr-bad');
    line('kr-status-main', (p.status === 'solved' ? '✓ ' : '✗ ') + this.endText(p.end!, p.line.length));
    const hints = (this.run ? this.run.hintsUsed : 0) + p.slips.length;
    if (hints) line('kr-status-sub', 'Used ' + hintCount(hints) + '.');
  }

  /** The move that kept the advantage at a slip, in words. */
  private slipText(slip: Slip): string {
    const move = parseUci(slip.best);
    const pos = positionOf(slip.at);
    const san = move && pos.isLegal(move) ? makeSan(pos, move) : slip.best;
    return 'Better was ' + san + ' (green arrow, before your last move).';
  }

  /** How a play-out ended, in words. `plies`: half-moves after the first move. */
  private endText(end: Pick<End, 'best' | 'now' | 'maia' | 'draw'> & { why: string }, plies: number): string {
    const pct = pctOf;
    const moves = 1 + Math.ceil(plies / 2);
    switch (end.why) {
      case 'length':
        return 'Kept your advantage for ' + moves + ' moves.';
      case 'decided':
        return 'Decided: a player of this rating wins this ' + pct(end.maia || 0) + ' of the time.';
      case 'mate':
        return 'Checkmate.';
      case 'mated':
        return 'Checkmated.';
      case 'draw':
        return (end.draw || 'Drawn.') + (end.best - 0.5 > this.cfg.playOutRange / 100 ? ' You had ' + pct(end.best) + '.' : '');
      case 'lost':
        return 'The advantage slipped: from ' + pct(end.best) + ' to ' + pct(end.now) + '.';
      case 'gaveup':
        return 'Stopped.';
      case 'error':
        return 'The engines stopped; your move stands.';
      default:
        return '';
    }
  }

  /**
   * The tagged move is normally the mistake (played in a game, or the best move that is not good). On a
   * punishment card it is the answer itself: it is no "game move" then, so no red arrow and no "Game:" line.
   */
  /** A guess-the-move card: the tagged move is another player's move, the answer to guess. */
  private isGuess(): boolean {
    return this.puzzle.game.headers.get('KRKind') === 'guess';
  }

  /** Only the player's own moves count (a guess-the-move card, with that setting). */
  private onlyLine(): boolean {
    return this.isGuess() && this.cfg.guessOnlyGameMove;
  }

  /** The name of the player whose move is guessed: the side to move at the puzzle position. */
  private guessPlayer(): string {
    const h = this.puzzle.game.headers;
    return (this.puzzle.position.turn === 'white' ? h.get('White') : h.get('Black')) || 'They';
  }

  private gameMoveIsAnswer(): boolean {
    return isAccepted(this.puzzle.gameMove.nags, acceptList(this.cfg));
  }

  /** "Game:" for a move played in the game, "Mistake:" in a note made from a position inside a line (FEN start). */
  private mistakeLabel(): string {
    return this.puzzle.game.headers.get('SetUp') === '1' ? 'Mistake:' : 'Game:';
  }

  private acceptedLine(
    line: (cls: string, ...parts: (string | Node)[]) => HTMLElement,
    at: KNode,
    first: boolean,
  ): void {
    const acc = acceptedMoves(at, first, acceptList(this.cfg), this.cfg.strictMate, this.onlyLine());
    if (!acc.length) return;
    const parts: (string | Node)[] = ['Best: '];
    acc.forEach((n, i) => {
      if (i) parts.push(', ');
      parts.push(this.moveBadge(n));
    });
    line('kr-status-sub', ...parts);
  }

  /** "misses the forced mate (mate in 1)" / "mates, but slower (mate in 3; mate in 1 was there)". */
  private mateMissText(miss: MateMiss): string {
    const ev = this.cfg.showEval;
    if (miss.kind === 'drops') return 'misses the forced mate' + (ev ? ' (mate in ' + miss.best + ')' : '');
    return 'mates, but slower' + (ev ? ' (mate in ' + miss.mate + '; mate in ' + miss.best + ' was there)' : '');
  }

  /** "Nd5 ! Good +2.1" */
  private moveBadge(n: KNode): HTMLElement {
    const s = h('span', 'kr-badge');
    s.appendChild(h('span', 'kr-badge-san', n.san));
    const info = nagInfo(n.nags);
    if (info) {
      s.classList.add('kr-nag-' + info.cls);
      s.appendChild(h('span', 'kr-badge-nag', info.glyph + ' ' + info.label));
    }
    if (n.eval && this.cfg.showEval) s.appendChild(h('span', 'kr-badge-eval', formatEval(n.eval)));
    return s;
  }

  // -------------------------------------------------------------------------
  // Move list

  private renderMoves(): void {
    const box = this.els.moves;
    box.innerHTML = '';
    const root = this.puzzle.game.root;
    if (root.comment) box.appendChild(h('span', 'kr-comment', root.comment));
    const first = visibleChildren(root, this.view)[0];
    if (first) this.renderSeq(first, box);
    else box.appendChild(h('span', 'kr-empty', 'No moves.'));
    const active = box.querySelector('.kr-active') as HTMLElement | null;
    if (active) {
      const top = active.offsetTop - box.offsetTop;
      if (top < box.scrollTop || top > box.scrollTop + box.clientHeight - 30)
        box.scrollTop = Math.max(0, top - box.clientHeight / 2);
    }
  }

  private renderSeq(first: KNode, out: HTMLElement): void {
    let n: KNode | undefined = first;
    let forceNumber = true;
    while (n) {
      const parent: KNode = n.parent!;
      const hideAnn = annotationsHidden(n, this.view);
      if (n.startingComment && !hideAnn) {
        out.appendChild(h('span', 'kr-comment', n.startingComment));
        forceNumber = true;
      }
      out.appendChild(this.moveEl(n, forceNumber, hideAnn));
      forceNumber = false;
      if (n.comment && !hideAnn) {
        out.appendChild(h('span', 'kr-comment', n.comment));
        forceNumber = true;
      }
      const siblings = visibleChildren(parent, this.view);
      if (siblings[0] === n && siblings.length > 1) {
        const rest = siblings.slice(1);
        const shown = this.collapsible(parent) ? rest.filter(c => this.keepCandidate(c)) : rest;
        for (const s of shown) {
          const v = h('div', 'kr-var');
          this.renderSeq(s, v);
          out.appendChild(v);
        }
        const hidden = rest.length - shown.length;
        if (hidden > 0) {
          const more = button('kr-more', '+ ' + hidden + ' more move' + (hidden > 1 ? 's' : '') + ' (?!, ?, ??)', 'Show every analysed move', () => {
            this.showAllCandidates = true;
            this.renderMoves();
          });
          out.appendChild(more);
        }
        forceNumber = true;
      }
      n = visibleChildren(n, this.view)[0];
    }
  }

  /** Back, at the puzzle position: rejected candidates fold away behind "+ N more". */
  private collapsible(parent: KNode): boolean {
    return this.card.side === 'back' && parent === this.puzzle.position && !this.showAllCandidates;
  }

  private keepCandidate(c: KNode): boolean {
    if (c === this.puzzle.gameMove || isAccepted(c.nags, acceptList(this.cfg))) return true;
    const r = this.result;
    if (r && (r.played.indexOf(c.id) >= 0 || r.failNode === c.id)) return true;
    return c === this.cursor || this.isAncestorOf(c, this.cursor);
  }

  private isAncestorOf(a: KNode, b: KNode): boolean {
    for (let n: KNode | undefined = b.parent; n; n = n.parent) if (n === a) return true;
    return false;
  }

  private moveEl(n: KNode, forceNumber: boolean, hideAnn: boolean): HTMLElement {
    const white = n.ply % 2 === 1;
    const num = Math.ceil(n.ply / 2);
    const wrap = h('span', 'kr-move-wrap');
    if (white) wrap.appendChild(h('span', 'kr-num', num + '.'));
    else if (forceNumber) wrap.appendChild(h('span', 'kr-num', num + '…'));
    const m = h('span', 'kr-move');
    m.setAttribute('data-id', n.id);
    m.setAttribute('role', 'button');
    m.tabIndex = -1;
    m.appendChild(h('span', 'kr-san', n.san));
    const info = nagHidden(n, this.view) ? undefined : nagInfo(n.nags);
    if (info) {
      m.classList.add('kr-nag-' + info.cls);
      const g = h('span', 'kr-glyph', info.glyph);
      g.title = info.label;
      m.appendChild(g);
    }
    if (n.eval && !evalHidden(n, this.view) && !hideAnn) m.appendChild(h('span', 'kr-ev', formatEval(n.eval)));
    if (n === this.cursor) m.classList.add('kr-active');
    if (n === this.puzzle.gameMove) m.classList.add('kr-puzzle-move');
    if (!n.mainline) m.classList.add('kr-side');
    m.addEventListener('click', () => this.goto(n));
    wrap.appendChild(m);
    return wrap;
  }
}


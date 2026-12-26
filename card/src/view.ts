// One mounted card. Front: the position before the mistake, and your move is checked against the ! moves. Back: the
// same position with the answer drawn on it, beside the annotated game; on desktop, Stockfish and Maia-3 follow along.
import { Chess } from 'chessops/chess';
import { parseFen } from 'chessops/fen';
import type { DrawShape } from 'chessground/draw';
import type { Key } from 'chessground/types';
import { makeSan } from 'chessops/san';
import { makeFen } from 'chessops/fen';
import { makeSanAndPlay } from 'chessops/san';
import type { Move } from 'chessops/types';
import { makeUci, parseUci } from 'chessops/util';
import { arrowsAt, draw, hover, kindOf, LiveMove, newLayer, Shown, Threat, threatArrows } from './arrows';
import { Board } from './board';
import { formatEval, whiteShare, Evaluation } from './eval';
import { effects, keep, kept, send, setEffects } from './kept';
import { label, writeMoves } from './movelist';
import { PlayerLine } from './material';
import { Engine, PlayView } from './play';
import type { Assessment } from './mobile/engine';
import { playSound, soundOf } from './sound';
import { cancelZoom } from './zoom';
import {
  AnnotatedGame,
  answers,
  check,
  clocksAt,
  easeOf,
  fresh,
  gain,
  Progress,
  tried,
  mistakeAt,
  MoveNode,
  parseGame,
  praise,
  Verdict,
} from './moves';

export type Side = 'front' | 'back';

/** What the add-on tells the back. Paths are UCIs from the start of the game. */
export type Message =
  | { type: 'game'; pgn: string; path?: string[]; dirty: boolean }
  | { type: 'live'; pgn: string; path: string[]; depth: number; moves: LiveMove[]; wdl: number | null; deepening: number }
  | { type: 'replies'; path: string[]; moves: LiveMove[] }
  | { type: 'threats'; path: string[]; moves: Threat[] }
  | { type: 'database'; path: string[]; data: Database }
  | ({ type: 'assessed'; id: number; error?: string } & Assessment)
  | { type: 'from'; move: string; from: number }
  | { type: 'skipped'; path: string[] }
  | { type: 'error'; error: string; action?: string | null };

/** The player's games that reached a position. Results are the player's. */
interface Database {
  games: number;
  moves: { uci: string; san: string; games: number; win: number; draw: number; loss: number }[];
  list: { white: string; black: string; date: string; score: number | null }[];
}

declare global {
  interface Window {
    /** Set by the add-on on Anki desktop, where Stockfish and Maia-3 can be asked. */
    KnightlyDesktop?: boolean;
    /** Whose arrows are shown, as the add-on remembers it: 'sf', 'maia', both or neither. */
    KnightlyArrows?: string;
    /** The volume and whether messages are shown, as the add-on remembers it (kept.ts). */
    KnightlyEffects?: string;
    pycmd?: (message: string) => void;
    /** `_kr_mobile.js`, once loaded: Stockfish and Maia-3 in the card, for clients without the add-on. */
    KnightlyMobile?: typeof import('./mobile/engine');
  }
}

const MOBILE_SCRIPT = '_kr_mobile.js';
const ANALYSE_KEY = 'kr-analyse';
const ARROWS_KEY = 'kr-arrows';
/** Milliseconds the board stands before the moves that led to the position are shown, and between two of them. */
const REPLAY_WAIT = 300;
const REPLAY_STEP = 700;
/** The half-moves *Replay* goes back. */
const REPLAY_PLIES = 6;
const MESSAGE_TIME = 2600;
// Drawn, as not every device has the characters.
const SPEAKER =
  '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" ' +
  'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path fill="currentColor" d="M4 9v6h4l5 4V5L8 9z"/>';
const SPEAKER_ON = '<path d="M16.5 9a4 4 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11"/>';
const SPEAKER_OFF = '<path d="M17 9.5l5 5M22 9.5l-5 5"/>';

/** Whose arrows are shown. On desktop the add-on keeps it. */
function savedArrows(): Shown {
  const saved = window.KnightlyDesktop ? window.KnightlyArrows : kept(ARROWS_KEY);
  const on = (saved ?? 'sf maia').split(' ');
  return { sf: on.includes('sf'), maia: on.includes('maia'), threats: on.includes('threats') };
}

function saveArrows(shown: Shown): void {
  const on = (['sf', 'maia', 'threats'] as const).filter(k => shown[k]).join(' ');
  window.KnightlyArrows = on;
  if (window.KnightlyDesktop) send({ op: 'arrows', shown: on });
  else keep(ARROWS_KEY, on);
}

let loading: Promise<NonNullable<Window['KnightlyMobile']>> | undefined;

/** The script is run once: a second copy would have engines of its own, which nothing stops. */
function loadMobile(): Promise<NonNullable<Window['KnightlyMobile']>> {
  if (window.KnightlyMobile) return Promise.resolve(window.KnightlyMobile);
  loading ??= new Promise((ok, fail) => {
    const s = document.createElement('script');
    s.src = MOBILE_SCRIPT;
    s.onload = () => ok(window.KnightlyMobile!);
    s.onerror = () => {
      s.remove();
      loading = undefined;
      fail(new Error('missing'));
    };
    document.head.appendChild(s);
  });
  return loading;
}

/** Whether a move is one to ask the add-on for a comment on: not a good one, and not commented yet. */
function unexplained(node: MoveNode | undefined): boolean {
  return !node || (!node.info.why && !node.nags.some(n => kindOf(n) === 'good'));
}

function pathTo(node: MoveNode): string[] {
  const out: string[] = [];
  for (let n = node; n.parent; n = n.parent) out.unshift(n.uci!);
  return out;
}

interface Attempt {
  uci: string;
  verdict: Verdict;
  progress: Progress;
}

const GRADES = { 1: 'Again', 2: 'Hard', 3: 'Good', 4: 'Easy' };

// The front's first try, for the back. Anki keeps the page between the two sides on most clients; sessionStorage
// covers the ones that don't.
const attempts: Record<string, Attempt> = {};

function remember(key: string, a: Attempt | undefined): void {
  if (a) attempts[key] = a;
  else delete attempts[key];
  try {
    if (a) sessionStorage.setItem('kr-game:' + key, JSON.stringify(a));
    else sessionStorage.removeItem('kr-game:' + key);
  } catch (_) {
    /* no storage */
  }
}

function recall(key: string): Attempt | undefined {
  if (attempts[key]) return attempts[key];
  try {
    const raw = sessionStorage.getItem('kr-game:' + key);
    return raw ? (JSON.parse(raw) as Attempt) : undefined;
  } catch (_) {
    return undefined;
  }
}

function h(tag: string, cls: string, text?: string): HTMLElement {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

interface Bar {
  el: HTMLElement;
  fill: HTMLElement;
  text: HTMLElement;
}

export class CardView {
  private board!: Board;
  private helpButton?: HTMLButtonElement;
  private replayButton?: HTMLButtonElement;
  private replayTimer?: number;
  private wrap!: HTMLElement;
  /** The hint's mark on the board. */
  private marks: DrawShape[] = [];
  private analyseButton?: HTMLButtonElement;
  /** Stockfish and Maia-3 running in the card. Whatever they find stays on screen: the note is never changed. */
  private analysing = false;
  private gone = false;
  private playing?: PlayView;
  /** What the add-on has been asked to judge, by request. */
  private readonly asked = new Map<number, { ok: (a: Assessment) => void; fail: (e: Error) => void }>();
  private requests = 0;
  private progress = fresh();
  private hintSeen = false;
  private awaiting = true;
  /** The right move on the board, while what Maia-3 says of it may still come. */
  private shownMove?: MoveNode;
  /** The moves the add-on has been asked about and has not answered yet. */
  private readonly asking = new Set<string>();
  private floating?: HTMLElement;
  /** The legend's entry for the threats, there while they are shown. */
  private threatKey?: HTMLElement;
  /** Whether a wrong move was tried, before or after a right one. */
  private slipped = false;
  /** The path of a move being added, whose sound was heard when it was made. */
  private heard?: string;
  private players!: Record<'top' | 'bottom', PlayerLine>;
  /** The position whose captured pieces are shown. */
  private counted?: MoveNode;
  private current!: MoveNode;
  private status!: HTMLElement;
  private moves?: HTMLElement;
  private sfBar?: Bar;
  private maiaBar?: Bar;
  private layer?: SVGElement;
  private pointer?: { x: number; y: number };
  private depth?: HTMLElement;
  private note?: HTMLTextAreaElement;
  private noteTimer?: number;
  private saveButton?: HTMLButtonElement;
  private database?: HTMLElement;
  private readonly links = new Map<MoveNode, HTMLElement>();
  private autoTimer?: number;
  /** Maia-3's likely moves in the position shown. */
  private replies: LiveMove[] = [];
  private threats: Threat[] = [];
  /** The positions already asked to be filled in, by path. */
  private readonly filled = new Set<string>();
  /** The moves played during this review, by the path of the position they were played in. */
  private readonly played = new Map<string, Set<string>>();
  private live?: { depth: number; moves: LiveMove[]; wdl: number | null; deepening: number };
  private busy = false;
  private readonly shown = savedArrows();
  /** An error is shown. It goes when something is asked again. */
  private failed = false;
  private readonly key: string;

  private constructor(
    private readonly root: HTMLElement,
    private readonly side: Side,
    private game: AnnotatedGame,
    private mistake: MoveNode,
    pgn: string,
  ) {
    this.key = mistake.ply + ':' + (game.headers.get('Site') || '') + ':' + pgn.length;
  }

  static create(root: HTMLElement, side: Side, pgn: string, ply: number): CardView | string {
    const game = parseGame(pgn);
    if (!game) return 'The PGN of this note could not be read.';
    const mistake = mistakeAt(game, ply);
    if (!mistake) return 'This game has no move ' + ply + ' any more.';
    const v = new CardView(root, side, game, mistake, pgn);
    v.render();
    return v;
  }

  private render(): void {
    const before = this.mistake.parent!;
    this.root.textContent = '';
    this.root.classList.add('kr-root');
    const head = h('div', 'kr-head');
    head.appendChild(
      h('div', 'kr-players', (this.game.headers.get('White') || '?') + ' – ' + (this.game.headers.get('Black') || '?')),
    );
    const meta = [this.game.headers.get('Date'), this.game.headers.get('Event')].filter(x => x && x !== '?');
    head.appendChild(h('div', 'kr-meta', meta.join(' · ')));
    this.root.appendChild(head);

    const main = h('div', 'kr-main');
    const col = h('div', 'kr-board-col');
    this.players = { top: new PlayerLine(before.turn === 'white' ? 'black' : 'white'), bottom: new PlayerLine(before.turn) };
    if (this.side === 'back') col.classList.add('kr-with-bars');
    col.appendChild(this.players.top.el);
    const row = h('div', 'kr-board-row');
    if (this.side === 'back') {
      const flip = before.turn === 'black';
      this.sfBar = this.bar(row, 'SF', flip);
      this.maiaBar = this.bar(row, 'Maia', flip);
      this.maiaBar.el.classList.add('kr-evalbar-maia');
    }
    const wrap = h('div', 'kr-board-wrap');
    const el = h('div', 'kr-board');
    wrap.appendChild(el);
    row.appendChild(wrap);
    col.appendChild(row);
    col.appendChild(this.players.bottom.el);
    const controls = h('div', 'kr-controls');
    col.appendChild(controls);
    this.status = h('div', 'kr-status');
    col.appendChild(this.status);
    main.appendChild(col);
    this.root.appendChild(main);
    cancelZoom(wrap, this.root);
    this.wrap = wrap;
    // The front opens with the opponent's last move.
    const still = !before.parent || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const first = this.side === 'back' || still ? before : before.parent!;
    this.board = new Board(el, before.turn, first.fen, m => (this.side === 'front' ? this.answer(m) : this.play(m)));

    if (this.side === 'front') {
      remember(this.key, undefined);
      this.helpButton = this.button(controls, 'Hint', () => (this.awaiting ? this.hint() : this.ask()));
      if (before.parent) {
        this.replayButton = this.button(controls, 'Replay', () => this.replay(REPLAY_PLIES));
        this.replayButton.title = 'The last moves of the game before this position';
      }
      this.effectsButtons(controls);
      this.ask(still ? 0 : 1);
      return;
    }
    this.layer = newLayer();
    // Not in the wrap: the board in it is up to 8 pixels smaller, as chessground wants whole pixels for the squares.
    wrap.querySelector('cg-container')!.appendChild(this.layer);
    wrap.addEventListener('pointermove', e => {
      this.pointer = { x: e.clientX, y: e.clientY };
      hover(this.layer!, this.pointer);
    });
    wrap.addEventListener('pointerleave', () => {
      this.pointer = undefined;
      hover(this.layer!, undefined);
    });
    this.button(controls, '◀', () => this.prev());
    this.button(controls, '▶', () => this.next());
    this.button(controls, 'Puzzle position', () => this.go(this.mistake.parent!));
    for (const [who, text, name] of [
      ['sf', 'SF arrows', 'The moves Stockfish finds good'],
      ['maia', 'Maia arrows', 'The moves Maia-3 expects from players of that rating'],
      ['threats', 'Threats', 'What the side that is not to move would win by a move now, beyond what any free move does'],
    ] as const) {
      const b = this.button(controls, text, () => {
        this.shown[who] = !this.shown[who];
        saveArrows(this.shown); // on desktop the add-on then looks for the threats
        show();
        this.paintArrows();
        if (who === 'threats' && !window.KnightlyDesktop) {
          const text = 'Threats are found by the analysis: turn on Stockfish + Maia-3.';
          if (!this.analysing) this.depth!.textContent = this.shown.threats ? text : '';
          else if (this.shown.threats) this.analyse();
        }
      });
      b.title = name;
      const show = () => {
        b.classList.toggle('kr-save', this.shown[who]);
        b.setAttribute('aria-pressed', String(this.shown[who]));
      };
      show();
    }
    this.effectsButtons(controls);
    const legend = h('div', 'kr-legend');
    for (const [kind, text] of [
      ['good', 'good'],
      ['neutral', 'playable'],
      ['bad', 'mistake'],
      ['maia', 'expected by Maia-3'],
      ['game', 'played in the game'],
      ['threat', 'threat'],
    ]) {
      const item = h('span', 'kr-legend-item');
      item.appendChild(h('i', 'kr-swatch kr-swatch-' + kind));
      item.appendChild(document.createTextNode(text));
      legend.appendChild(item);
      if (kind === 'threat') this.threatKey = item;
    }
    legend.appendChild(h('span', 'kr-legend-keys', 'wider: more players play it · SF rank −win% lost · M Maia rank, % of players'));
    col.appendChild(legend);
    const side = h('div', 'kr-side-col');
    this.moves = h('div', 'kr-moves');
    side.appendChild(this.moves);
    if (window.KnightlyDesktop) {
      const tools = h('div', 'kr-tools');
      this.button(tools, 'Play from here', () => this.startPlay());
      this.saveButton = this.button(tools, 'Save analysis', () => {
        this.flushNote();
        send({ op: 'save' });
      });
      this.saveButton.classList.add('kr-save');
      this.saveButton.hidden = true;
      this.depth = h('span', 'kr-depth');
      tools.appendChild(this.depth);
      side.appendChild(tools);
      this.note = h('textarea', 'kr-note-edit') as HTMLTextAreaElement;
      this.note.placeholder = 'Comment on this position…';
      this.note.rows = 3;
      let was = '';
      this.note.addEventListener('input', () => {
        if (this.busy) return void (this.note!.value = was);
        window.clearTimeout(this.noteTimer);
        const path = pathTo(this.current);
        this.noteTimer = window.setTimeout(() => this.sendNote(path), 300);
      });
      // Text written while a move is being added would be split between the two positions. Not `readOnly`: the keys
      // would then be Anki's shortcuts, and grade the card. Composed text can't be cancelled, and is taken out again.
      this.note.addEventListener('beforeinput', e => {
        was = this.note!.value;
        if (this.busy) e.preventDefault();
      });
      this.note.addEventListener('blur', () => this.flushNote());
      // Keys typed here are text, not the reviewer's shortcuts.
      for (const t of ['keydown', 'keypress', 'keyup']) this.note.addEventListener(t, e => e.stopPropagation());
      side.appendChild(this.note);
      this.database = h('div', 'kr-db');
      this.database.hidden = true;
      side.appendChild(this.database);
    }
    if (!window.KnightlyDesktop) {
      const tools = h('div', 'kr-tools');
      this.button(tools, 'Play from here', () => this.startPlay());
      this.analyseButton = this.button(tools, 'Stockfish + Maia-3', () => this.setAnalysing(!this.analysing));
      this.depth = h('span', 'kr-depth');
      tools.appendChild(this.depth);
      side.insertBefore(tools, this.moves);
    }
    main.appendChild(side);
    this.writeList();
    this.describe();
    this.go(before);
    if (window.KnightlyDesktop) {
      // The mistake, and a different wrong try from the front, get their comment if they have none yet.
      const moves = new Set<string>();
      if (unexplained(this.mistake)) moves.add(this.mistake.uci!);
      const first = recall(this.key);
      if (first && unexplained(before.children.find(c => c.uci === first.uci))) moves.add(first.uci);
      if (moves.size) send({ op: 'add', action: 'explain', move: [...moves].join(' '), path: pathTo(before) });
    } else {
      if (kept(ANALYSE_KEY) === '1') this.setAnalysing(true);
    }
  }

  /** The position shown, played out against Maia-3 in place of the back until the player comes back. */
  private startPlay(): void {
    if (this.playing || this.busy) return; // the answer to a move being added would be missed
    this.flushNote();
    window.clearTimeout(this.autoTimer);
    if (window.KnightlyDesktop) send({ op: 'pause' });
    else window.KnightlyMobile?.stop();
    const hidden = Array.from(this.root.children) as HTMLElement[];
    hidden.forEach(el => el.classList.add('kr-hidden'));
    const box = this.root.appendChild(h('div', 'kr-play'));
    const path = pathTo(this.current);
    // On desktop the add-on's own Stockfish and Maia-3 answer: Anki's web view can't run the ones in the media.
    const desktop: Engine = {
      assess: (_fens, _ratings, moves) =>
        new Promise((ok, fail) => {
          const id = ++this.requests;
          this.asked.set(id, { ok, fail });
          send({ op: 'assess', id, path, moves });
        }),
      stop: () => this.asked.clear(),
    };
    const load = window.KnightlyDesktop ? () => Promise.resolve(desktop) : loadMobile;
    this.playing = new PlayView(box, load, this.game, this.current, this.mistake.parent!.turn, () => {
      this.playing = undefined;
      box.remove();
      hidden.forEach(el => el.classList.remove('kr-hidden'));
      this.live = undefined;
      this.go(this.current);
    });
  }

  private setAnalysing(on: boolean): void {
    this.analysing = on;
    keep(ANALYSE_KEY, on ? '1' : '0');
    this.analyseButton!.classList.toggle('kr-save', on);
    this.live = undefined;
    this.replies = [];
    this.threats = [];
    if (!on) {
      window.KnightlyMobile?.stop();
      this.depth!.textContent = '';
    }
    this.go(this.current); // starts the analysis
  }

  private analyse(): void {
    const node = this.current;
    this.depth!.textContent = 'Loading…';
    loadMobile().then(
      engine => {
        if (this.gone || !this.analysing || this.current !== node) return;
        const fens: string[] = [];
        for (let n: MoveNode | undefined = node; n && fens.length < 8; n = n.parent) fens.unshift(n.fen);
        const elo = (tag: string) => parseInt(this.game.headers.get(tag) || '', 10) || 1500;
        void engine.look(
          {
            fens,
            ratings: { white: elo('WhiteElo'), black: elo('BlackElo') },
            theirs: node.turn !== this.mistake.parent!.turn,
            threats: this.shown.threats,
          },
          {
            live: (depth, moves, wdl) => {
              if (this.gone || this.current !== node) return;
              this.live = { depth, moves, wdl, deepening: 0 };
              this.paint();
            },
            replies: moves => {
              if (this.gone || this.current !== node) return;
              this.replies = moves;
              this.paint();
            },
            threats: moves => {
              if (this.gone || this.current !== node) return;
              this.threats = moves;
              this.paintArrows();
            },
            status: text => {
              if (!this.gone && this.current === node && !this.live) this.depth!.textContent = text;
            },
          },
        );
      },
      () => {
        this.depth!.textContent =
          'Stockfish and Maia-3 are not in this collection yet: open Anki with the add-on on the computer, then sync both.';
      },
    );
  }

  /** A move tried while analysing on a client without the add-on: shown like any other, and gone with the card. */
  private tryMove(move: Move): void {
    const pos = Chess.fromSetup(parseFen(this.current.fen).unwrap()).unwrap();
    const san = makeSanAndPlay(pos, move);
    const node: MoveNode = {
      fen: makeFen(pos.toSetup()),
      turn: pos.turn,
      check: pos.isCheck(),
      ply: this.current.ply + 1,
      san,
      uci: makeUci(move),
      move,
      nags: [],
      comment: '',
      info: {},
      parent: this.current,
      children: [],
    };
    this.current.children.push(node);
    this.writeList();
    this.go(node);
  }

  /** A button that turns the sounds on and off, and one that opens the choice of volume and messages. */
  private effectsButtons(controls: HTMLElement): void {
    const sound = this.button(controls, '', () => {
      setEffects({ sound: !effects().sound });
      show();
      playSound('move');
    });
    const show = () => {
      const on = effects().sound;
      sound.innerHTML = SPEAKER + (on ? SPEAKER_ON : SPEAKER_OFF) + '</svg>';
      sound.title = on ? 'Turn the sounds off' : 'Turn the sounds on';
      sound.setAttribute('aria-label', 'Sounds');
      sound.setAttribute('aria-pressed', String(on));
    };
    show();
    sound.classList.add('kr-sound');
    const panel = h('div', 'kr-effects');
    panel.hidden = true;
    const b = this.button(controls, '⚙\uFE0E', () => {
      panel.hidden = !panel.hidden;
      b.setAttribute('aria-expanded', String(!panel.hidden));
    });
    b.title = 'Volume, messages and captured pieces';
    b.setAttribute('aria-label', b.title);
    b.setAttribute('aria-expanded', 'false');
    const input = (type: string, text: string) => {
      const label = panel.appendChild(h('label', 'kr-effect', text));
      const el = label.appendChild(document.createElement('input'));
      el.type = type;
      // The arrow keys and the space bar are the control's here, not the reviewer's.
      for (const t of ['keydown', 'keypress', 'keyup']) el.addEventListener(t, e => e.stopPropagation());
      // Anki's own shortcut for the space bar comes before the page: the add-on hands the key over while this has it.
      for (const t of ['focus', 'blur']) el.addEventListener(t, () => window.KnightlyDesktop && send({ op: 'keys', here: t === 'focus' }));
      // After the mouse, the keys are the reviewer's again.
      el.addEventListener('pointerup', () => window.setTimeout(() => el.blur()));
      return el;
    };
    const volume = input('range', 'Volume');
    volume.min = '10';
    volume.max = '100';
    volume.step = '10';
    volume.value = String(effects().volume);
    volume.addEventListener('change', () => {
      setEffects({ volume: +volume.value, sound: true });
      show();
      playSound('move');
    });
    const messages = input('checkbox', 'Messages');
    messages.checked = effects().messages;
    messages.addEventListener('change', () => setEffects({ messages: messages.checked }));
    const captured = input('checkbox', 'Captured pieces');
    captured.checked = effects().captured;
    captured.addEventListener('change', () => {
      setEffects({ captured: captured.checked });
      if (this.counted) this.showCaptured(this.counted);
    });
    controls.after(panel);
  }

  private bar(row: HTMLElement, name: string, flip: boolean): Bar {
    const col = h('div', 'kr-bar-col');
    const el = h('div', 'kr-evalbar' + (flip ? ' kr-flip' : ''));
    const fill = el.appendChild(h('div', 'kr-evalbar-fill'));
    const text = el.appendChild(h('div', 'kr-evalbar-text'));
    col.appendChild(el);
    col.appendChild(h('div', 'kr-bar-name', name));
    row.appendChild(col);
    return { el, fill, text };
  }

  private writeList(): void {
    const top = this.moves!.scrollTop;
    writeMoves(
      this.moves!,
      this.game.root,
      this.mistake,
      this.links,
      n => formatEval(n.eval!),
      n => this.go(n),
    );
    this.moves!.scrollTop = top;
    this.links.get(this.current)?.classList.add('kr-active');
  }

  private showDatabase(data?: Database): void {
    const box = this.database;
    if (!box) return;
    box.textContent = '';
    box.hidden = !data || data.games < 2;
    if (!data || box.hidden) return;
    box.appendChild(h('div', 'kr-db-title', 'Your games with this position: ' + data.games));
    for (const m of data.moves) {
      const row = h('button', 'kr-db-row') as HTMLButtonElement;
      row.type = 'button';
      row.appendChild(h('span', 'kr-db-san', m.san));
      row.appendChild(h('span', 'kr-db-count', String(m.games)));
      const bar = row.appendChild(h('span', 'kr-db-bar'));
      const known = m.win + m.draw + m.loss;
      for (const kind of ['win', 'draw', 'loss'] as const) {
        if (!m[kind]) continue;
        const share = Math.round((100 * m[kind]) / known);
        const part = bar.appendChild(h('span', 'kr-db-' + kind, share >= 18 ? share + '%' : ''));
        part.style.flexGrow = String(m[kind]);
      }
      row.title = m.win + ' won, ' + m.draw + ' drawn, ' + m.loss + ' lost';
      row.addEventListener('click', () => {
        const move = parseUci(m.uci);
        if (move) this.play(move);
      });
      box.appendChild(row);
    }
    for (const g of data.list) {
      const score = g.score === null ? '*' : g.score === 1 ? 'won' : g.score === 0 ? 'lost' : 'draw';
      box.appendChild(h('div', 'kr-db-game', [g.date, g.white + ' – ' + g.black, score].filter(x => x).join(' · ')));
    }
  }

  private sendNote(path: string[]): void {
    this.noteTimer = undefined;
    send({ op: 'comment', path, text: this.note!.value });
  }

  private flushNote(): void {
    if (this.noteTimer === undefined) return;
    window.clearTimeout(this.noteTimer);
    this.sendNote(pathTo(this.current));
  }

  private button(parent: HTMLElement, text: string, onClick: () => void): HTMLButtonElement {
    const b = h('button', 'kr-btn', text) as HTMLButtonElement;
    b.type = 'button';
    b.addEventListener('click', onClick);
    parent.appendChild(b);
    return b;
  }

  private play(move: Move): void {
    const uci = makeUci(move);
    const at = pathTo(this.current).join(' ');
    if (!this.played.has(at)) this.played.set(at, new Set());
    this.played.get(at)!.add(uci);
    const known = this.current.children.find(c => c.uci === uci);
    if (!window.KnightlyDesktop) return known ? this.go(known) : this.tryMove(move);
    if (!known) return this.addMove(uci);
    if (unexplained(known)) send({ op: 'add', action: 'explain', move: uci, path: pathTo(this.current) });
    this.go(known);
  }

  private addMove(move: string): void {
    if (this.busy) return this.go(this.current);
    this.flushNote();
    this.busy = true;
    this.say('', 'Asking Stockfish…');
    const pos = Chess.fromSetup(parseFen(this.current.fen).unwrap()).unwrap();
    playSound(soundOf(makeSanAndPlay(pos, parseUci(move)!)));
    this.heard = [...pathTo(this.current), move].join(' ');
    send({ op: 'add', action: 'move', move, path: pathTo(this.current) });
  }

  /** A position without a single move known gets Stockfish's and Maia-3's, once the player stays on it. */
  private fillIn(): void {
    window.clearTimeout(this.autoTimer);
    if (!window.KnightlyDesktop || this.current.children.length) return;
    const path = pathTo(this.current);
    this.autoTimer = window.setTimeout(() => {
      const at = path.join(' ');
      if (this.current.children.length || pathTo(this.current).join(' ') !== at || this.filled.has(at)) return;
      this.filled.add(at);
      send({ op: 'add', action: 'auto', path });
    }, 600);
  }

  /** A message from the add-on. */
  message(msg: Message): void {
    if (msg.type === 'assessed') {
      const waiting = this.asked.get(msg.id);
      this.asked.delete(msg.id);
      if (msg.error) return waiting?.fail(new Error(msg.error));
      return waiting?.ok(msg);
    }
    if (msg.type === 'from') {
      const node = this.mistake.parent!.children.find(c => c.uci === msg.move);
      if (!node) return;
      node.info.from = msg.from;
      this.asking.delete(msg.move);
      if (this.side === 'front' && this.shownMove === node) this.float(this.praiseOf(node));
      return;
    }
    if (msg.type === 'skipped') return void this.filled.delete(msg.path.join(' '));
    if (this.side !== 'back' || this.playing) return;
    if (msg.type === 'error') {
      if (msg.action === 'move') {
        this.busy = false; // other failures don't end the wait for a move
        this.heard = undefined;
      }
      this.showBoard(); // not go(), which would ask again for what just failed, without end
      this.failed = true;
      return this.say('bad', msg.error + (this.busy ? ' Your move is still being added…' : ''));
    }
    if (msg.type === 'database') {
      if (msg.path.join(' ') === pathTo(this.current).join(' ')) this.showDatabase(msg.data);
      return;
    }
    if (msg.type === 'replies') {
      if (msg.path.join(' ') !== pathTo(this.current).join(' ')) return;
      this.replies = msg.moves;
      return this.paint();
    }
    if (msg.type === 'threats') {
      if (msg.path.join(' ') !== pathTo(this.current).join(' ')) return;
      this.threats = msg.moves;
      return this.paintArrows();
    }
    const game = parseGame(msg.pgn, this.game.last);
    const mistake = game && mistakeAt(game, this.mistake.ply);
    if (!game || !mistake) return;
    const here = pathTo(this.current);
    this.game = game;
    this.mistake = mistake;
    const find = (path: string[]) => path.reduce((n, uci) => n.children.find(c => c.uci === uci) || n, game.root);
    this.current = find(here);
    if (msg.type === 'game') {
      if (this.saveButton) this.saveButton.hidden = !msg.dirty;
      this.writeList();
      if (msg.path) {
        this.busy = false;
        this.describe();
        this.go(find(msg.path));
      }
      return;
    }
    if (msg.path.join(' ') !== here.join(' ')) return;
    this.live = msg;
    this.writeList();
    this.paint();
  }

  private say(kind: '' | 'good' | 'bad' | `grade-${1 | 2 | 3 | 4}`, text: string): void {
    this.status.className = 'kr-status' + (kind ? ' kr-' + kind : '');
    this.status.textContent = text;
  }

  /** Both players' time in the position after `node`: yours below the board, the opponent's above. */
  private showClocks(node: MoveNode): void {
    const left = clocksAt(this.game, node);
    const mine = this.mistake.parent!.turn;
    const theirs = mine === 'white' ? 'black' : 'white';
    for (const [el, color] of [
      [this.players.top, theirs],
      [this.players.bottom, mine],
    ] as const) {
      const name = this.game.headers.get(color === 'white' ? 'White' : 'Black') || '?';
      el.show(name, left?.[color], node.turn === color);
    }
    this.showCaptured(node);
  }

  /** Without a clock and without the captured pieces, the line would say nothing that the title does not. */
  private showCaptured(node: MoveNode): void {
    this.counted = node;
    const on = effects().captured;
    const fens: string[] = [];
    for (let n: MoveNode | undefined = node; n; n = n.parent) fens.unshift(n.fen);
    const timed = !!clocksAt(this.game, node);
    for (const line of [this.players.top, this.players.bottom]) {
      line.material(on ? fens : undefined);
      line.el.hidden = !on && !timed;
    }
  }

  /** `replay`: how many of the moves that led to the position are shown first. */
  private ask(replay = 0): void {
    const before = this.mistake.parent!;
    this.showClocks(before);
    this.marks = [];
    this.shownMove = undefined;
    this.floating?.remove();
    this.replay(replay);
    this.awaiting = true;
    if (this.replayButton) this.replayButton.disabled = false;
    this.helpButton!.textContent = 'Hint';
    this.helpButton!.disabled = false;
    this.say('', (before.turn === 'white' ? 'White' : 'Black') + ' to move. Find a better move than in the game.');
  }

  /** Shows the last `plies` moves before the position, then takes the player's move. */
  private replay(plies: number): void {
    window.clearTimeout(this.replayTimer);
    const line = [this.mistake.parent!];
    while (line.length <= plies && line[0].parent) line.unshift(line[0].parent);
    const step = (i: number) => {
      const last = i === line.length - 1;
      if (i) playSound(soundOf(line[i].san!));
      this.board.show(line[i], { movable: last, shapes: last ? this.marks : [] });
      this.showCaptured(line[i]);
      if (!last) this.replayTimer = window.setTimeout(() => step(i + 1), i ? REPLAY_STEP : REPLAY_WAIT);
    };
    step(0);
  }

  /** A few words that rise over the board and go. They take no clicks. */
  private float(text: string): void {
    if (!text || !effects().messages) return;
    this.floating?.remove();
    const el = this.floating = this.wrap.appendChild(h('div', 'kr-float', text));
    el.setAttribute('role', 'status');
    window.setTimeout(() => el.remove(), MESSAGE_TIME);
  }

  /** Marks the piece of the best move not found yet. */
  private hint(): void {
    const before = this.mistake.parent!;
    const good = answers(this.mistake);
    const left = good.filter(a => this.progress.found.indexOf(a.uci!) < 0);
    const pool = left.length ? left : good;
    const best = pool.find(a => a.info.sf === 1) || pool[0];
    if (!best) return;
    this.hintSeen = true;
    if (!this.progress.found.length) this.progress = { ...this.progress, hinted: true };
    const orig = best.uci!.slice(0, 2) as Key;
    this.marks = [{ orig, brush: 'green' }];
    this.replay(0);
    this.helpButton!.disabled = true;
    this.say('', 'Hint: look at the piece on ' + orig + '.');
  }

  private answer(move: Move): void {
    const before = this.mistake.parent!;
    const verdict = check(this.mistake, move);
    this.progress = tried(this.progress, makeUci(move), verdict === 'right', this.hintSeen);
    const first = recall(this.key) || { uci: makeUci(move), verdict };
    remember(this.key, { uci: first.uci, verdict: first.verdict, progress: this.progress });
    if (window.KnightlyDesktop) send({ op: 'grade', ease: easeOf(this.progress) });
    this.awaiting = false;
    if (this.replayButton) this.replayButton.disabled = true;
    this.helpButton!.textContent = 'Try again';
    this.helpButton!.disabled = false;
    const hit = before.children.find(c => c.uci === makeUci(move));
    if (verdict === 'right') {
      this.board.show(hit!, { movable: false });
      this.showClocks(hit!);
      this.say('good', label(hit!) + ' is right.');
      playSound(soundOf(hit!.san!));
      playSound('right', 0.12);
      if (!this.hintSeen && !this.slipped) this.commend(hit!);
    } else {
      this.board.show(before, { movable: false });
      playSound('wrong');
      this.slipped = true;
      this.say('bad', verdict === 'played' ? 'That is the move you played in the game.' : 'Not one of the ! moves.');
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

  /** The back's first words: how the front went, and the answers. */
  private describe(): void {
    const best = answers(this.mistake).map(label).join(', ');
    const a = recall(this.key);
    const tail = ' In the game: ' + label(this.mistake) + '.' + (best ? ' ! moves: ' + best + '.' : '');
    const ease = a ? easeOf(a.progress) : 1;
    const grade = ' Suggested: ' + GRADES[ease] + '.';
    if (!a) return this.say(`grade-${ease}`, tail.trim() + grade);
    const move = parseUci(a.uci);
    const pos = Chess.fromSetup(parseFen(this.mistake.parent!.fen).unwrap()).unwrap();
    const san = move ? makeSan(pos, move) : a.uci;
    this.say(`grade-${ease}`, 'You played ' + san + '.' + tail + grade);
  }

  private paintArrows(): void {
    const node = this.current;
    const played = new Set(this.played.get(pathTo(node).join(' ')) || []);
    const before = this.mistake.parent!;
    const first = node === before && recall(this.key);
    if (first) played.add(first.uci);
    const live = this.live ? this.live.moves : [];
    const arrows = arrowsAt(node, this.mistake, played, live, this.replies, this.shown);
    draw(this.layer!, [...arrows, ...threatArrows(this.threats, this.shown)], before.turn);
    hover(this.layer!, this.pointer);
    if (this.threatKey) this.threatKey.style.display = this.shown.threats ? '' : 'none';
  }

  /** Arrows, bars and depth for the current position, from the file and from the live search. */
  private paint(): void {
    this.paintArrows();
    const node = this.current;
    const best = this.live?.moves[0];
    let ev: Evaluation | undefined = node.eval;
    if (best && best.mate !== null) ev = { mate: best.mate } as Evaluation;
    else if (best && best.cp !== null) ev = { pawns: best.cp / 100 } as Evaluation;
    this.fillBar(this.sfBar!, ev ? whiteShare(ev) : undefined, ev ? formatEval(ev) : '');
    const wdl = this.live && this.live.wdl !== null ? this.live.wdl : node.info.wdl;
    this.fillBar(this.maiaBar!, wdl, wdl === undefined ? '' : Math.round(wdl * 100) + '%');
    if (this.depth) this.depth.textContent = this.live ? 'Stockfish, depth ' + this.live.depth + ', multipv ' + this.live.moves.length + (this.live.deepening ? ' · deepening ' + this.live.deepening + ' other positions' : '') : '';
  }

  private fillBar(bar: Bar, share: number | undefined, text: string): void {
    bar.el.classList.toggle('kr-evalbar-none', share === undefined);
    bar.fill.style.height = (share === undefined ? 50 : share * 100) + '%';
    bar.text.textContent = text;
  }

  private showBoard(): void {
    this.board.show(this.current, { movable: (!!window.KnightlyDesktop || this.analysing) && !this.busy });
  }

  private go(node: MoveNode): void {
    this.flushNote();
    const old = this.current && this.links.get(this.current);
    if (old) old.classList.remove('kr-active');
    const elsewhere = !this.current || pathTo(this.current).join(' ') !== pathTo(node).join(' ');
    const moved = elsewhere || !this.live;
    if (this.current && node.parent === this.current) {
      if (this.heard !== pathTo(node).join(' ')) playSound(soundOf(node.san!));
      this.heard = undefined;
    }
    this.current = node;
    this.showBoard();
    const link = this.links.get(node);
    if (link && this.moves) {
      link.classList.add('kr-active');
      const box = this.moves.getBoundingClientRect();
      const r = link.getBoundingClientRect();
      if (r.top < box.top || r.bottom > box.bottom) this.moves.scrollTop += r.top - box.top - box.height / 3;
    }
    if (moved) {
      if (this.failed) this.describe();
      this.failed = false;
      this.live = undefined;
      this.replies = [];
      this.threats = [];
      this.showDatabase();
      if (window.KnightlyDesktop) send({ op: 'open', path: pathTo(node) });
      else if (this.analysing) this.analyse();
    }
    this.fillIn();
    this.showClocks(node);
    // Not over what is being written about the same position.
    if (this.note && (elsewhere || document.activeElement !== this.note)) this.note.value = node.comment;
    this.paint();
  }

  prev(): void {
    if (this.side === 'back' && !this.playing && this.current.parent) this.go(this.current.parent);
  }

  next(): void {
    if (this.side === 'back' && !this.playing && this.current.children.length) this.go(this.current.children[0]);
  }

  destroy(): void {
    window.clearTimeout(this.autoTimer);
    window.clearTimeout(this.replayTimer);
    this.gone = true;
    this.playing?.destroy();
    if (this.analysing) window.KnightlyMobile?.stop();
    this.board.destroy();
  }
}

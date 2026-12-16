// One mounted card. Front: the position before the mistake, and your move is checked against the ! moves.
// Back: the annotated game, opened at the mistake.
import { Chess } from 'chessops/chess';
import { parseFen } from 'chessops/fen';
import { makeSan } from 'chessops/san';
import type { Move } from 'chessops/types';
import { makeUci, parseUci } from 'chessops/util';
import { Board } from './board';
import { formatEval, whiteShare } from './eval';
import { cancelZoom } from './zoom';
import { AnnotatedGame, answers, check, mistakeAt, MoveNode, parseGame, Verdict } from './moves';

const GLYPHS: Record<number, [string, string]> = {
  1: ['!', 'good'],
  2: ['?', 'mistake'],
  3: ['!!', 'brilliant'],
  4: ['??', 'blunder'],
  5: ['!?', 'interesting'],
  6: ['?!', 'dubious'],
  7: ['□', 'singular'],
};

export type Side = 'front' | 'back';

/** The add-on's answer to an expansion: the game's new PGN and the move to show (UCIs from the start). */
export type Expanded = { pgn: string; path: string[] } | { error: string };

type Action = 'move' | 'stockfish' | 'maia';

declare global {
  interface Window {
    /** Set by the add-on on Anki desktop, where Stockfish and Maia-3 can be asked. */
    KnightlyDesktop?: boolean;
    pycmd?: (message: string) => void;
  }
}

function pathTo(node: MoveNode): string[] {
  const out: string[] = [];
  for (let n = node; n.parent; n = n.parent) out.unshift(n.uci!);
  return out;
}

interface Attempt {
  uci: string;
  verdict: Verdict;
}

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

function glyph(node: MoveNode): [string, string] | undefined {
  for (const n of node.nags) if (GLYPHS[n]) return GLYPHS[n];
  return undefined;
}

function label(node: MoveNode): string {
  const g = glyph(node);
  return node.san! + (g ? g[0] : '');
}

export class CardView {
  private board!: Board;
  private current!: MoveNode;
  private status!: HTMLElement;
  private moves?: HTMLElement;
  private bar?: HTMLElement;
  private readonly links = new Map<MoveNode, HTMLElement>();
  private readonly engineButtons: HTMLButtonElement[] = [];
  private busy = false;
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
    const row = h('div', 'kr-board-row');
    if (this.side === 'back') {
      this.bar = h('div', 'kr-evalbar' + (before.turn === 'black' ? ' kr-flip' : ''));
      this.bar.appendChild(h('div', 'kr-evalbar-fill'));
      this.bar.appendChild(h('div', 'kr-evalbar-text'));
      row.appendChild(this.bar);
    }
    const wrap = h('div', 'kr-board-wrap');
    const el = h('div', 'kr-board');
    wrap.appendChild(el);
    row.appendChild(wrap);
    col.appendChild(row);
    const controls = h('div', 'kr-controls');
    col.appendChild(controls);
    this.status = h('div', 'kr-status');
    col.appendChild(this.status);
    main.appendChild(col);
    this.root.appendChild(main);
    cancelZoom(wrap, this.root);
    this.board = new Board(el, before.turn, before.fen, m => (this.side === 'front' ? this.answer(m) : this.play(m)));

    if (this.side === 'front') {
      remember(this.key, undefined);
      this.button(controls, 'Try again', () => this.ask());
      this.ask();
      return;
    }
    this.button(controls, '◀', () => this.prev());
    this.button(controls, '▶', () => this.next());
    this.button(controls, 'Back to the mistake', () => this.go(this.mistake));
    if (window.KnightlyDesktop) {
      this.engineButtons.push(
        this.button(controls, 'Stockfish', () => this.expand('stockfish')),
        this.button(controls, 'Maia', () => this.expand('maia')),
      );
    }
    this.moves = h('div', 'kr-moves');
    main.appendChild(this.moves);
    this.writeLine(this.moves, this.game.root);
    this.describe();
    this.go(this.mistake);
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
    const known = this.current.children.find(c => c.uci === uci);
    if (known) this.go(known);
    else this.expand('move', uci);
  }

  private expand(action: Action, move = ''): void {
    if (this.busy || !window.pycmd) return this.go(this.current);
    this.setBusy(true);
    this.say('', action === 'maia' ? 'Asking Maia-3…' : 'Asking Stockfish…');
    window.pycmd('knightly:' + JSON.stringify({ action, move, path: pathTo(this.current) }));
  }

  private setBusy(busy: boolean): void {
    this.busy = busy;
    for (const b of this.engineButtons) b.disabled = busy;
  }

  /** The add-on answered an `expand`. */
  expanded(res: Expanded): void {
    if (this.side !== 'back' || !this.busy) return;
    this.setBusy(false);
    if ('error' in res) {
      this.go(this.current);
      return this.say('bad', res.error);
    }
    const game = parseGame(res.pgn);
    const mistake = game && mistakeAt(game, this.mistake.ply);
    if (!game || !mistake) return this.say('bad', 'The expanded game could not be read.');
    const had = this.links.size;
    this.game = game;
    this.mistake = mistake;
    let node = game.root;
    for (const uci of res.path) node = node.children.find(c => c.uci === uci) || node;
    this.links.clear();
    this.moves!.textContent = '';
    this.writeLine(this.moves!, game.root);
    if (this.links.size === had) this.say('', 'Nothing new: those moves are already here.');
    else this.describe();
    this.go(node);
  }

  private say(kind: '' | 'good' | 'bad', text: string): void {
    this.status.className = 'kr-status' + (kind ? ' kr-' + kind : '');
    this.status.textContent = text;
  }

  private ask(): void {
    const before = this.mistake.parent!;
    this.board.show(before, { movable: true });
    this.say('', (before.turn === 'white' ? 'White' : 'Black') + ' to move. Find a better move than in the game.');
  }

  private answer(move: Move): void {
    const before = this.mistake.parent!;
    const verdict = check(this.mistake, move);
    if (!recall(this.key)) remember(this.key, { uci: makeUci(move), verdict });
    const hit = before.children.find(c => c.uci === makeUci(move));
    if (verdict === 'right') {
      this.board.show(hit!, { movable: false });
      this.say('good', label(hit!) + ' is right.');
    } else {
      this.board.show(before, { movable: false });
      this.say('bad', verdict === 'played' ? 'That is the move you played in the game.' : 'Not one of the ! moves.');
    }
  }

  /** The back's first words: how the front went, and the answers. */
  private describe(): void {
    const best = answers(this.mistake).map(label).join(', ');
    const a = recall(this.key);
    const tail = ' In the game: ' + label(this.mistake) + '.' + (best ? ' ! moves: ' + best + '.' : '');
    if (!a) return this.say('', tail.trim());
    const move = parseUci(a.uci);
    const pos = Chess.fromSetup(parseFen(this.mistake.parent!.fen).unwrap()).unwrap();
    const san = move ? makeSan(pos, move) : a.uci;
    this.say(a.verdict === 'right' ? 'good' : 'bad', 'You played ' + san + '.' + tail);
  }

  private writeMove(into: HTMLElement, node: MoveNode, numbered: boolean): void {
    const wrap = h('span', 'kr-move-wrap');
    const white = node.turn === 'black';
    if (white || numbered) wrap.appendChild(h('span', 'kr-num', Math.ceil(node.ply / 2) + (white ? '.' : '…')));
    const g = glyph(node);
    const link = h('span', 'kr-move' + (g ? ' kr-nag-' + g[1] : '') + (node === this.mistake ? ' kr-puzzle-move' : ''));
    link.appendChild(h('span', 'kr-san', node.san));
    if (g) link.appendChild(h('span', 'kr-glyph', g[0]));
    if (node.eval) link.appendChild(h('span', 'kr-ev', formatEval(node.eval)));
    link.addEventListener('click', () => this.go(node));
    this.links.set(node, link);
    wrap.appendChild(link);
    into.appendChild(wrap);
    if (node.comment) into.appendChild(h('span', 'kr-comment', node.comment));
  }

  /** The moves after `from`: its first child's line, each sibling as a nested variation. */
  private writeLine(into: HTMLElement, from: MoveNode): void {
    let at = from;
    let numbered = true;
    while (at.children.length) {
      const [first, ...rest] = at.children;
      this.writeMove(into, first, numbered);
      numbered = !!first.comment || rest.length > 0;
      for (const alt of rest) {
        const box = h('div', 'kr-var');
        this.writeMove(box, alt, true);
        this.writeLine(box, alt);
        into.appendChild(box);
      }
      at = first;
    }
  }

  private go(node: MoveNode): void {
    const old = this.current && this.links.get(this.current);
    if (old) old.classList.remove('kr-active');
    this.current = node;
    this.board.show(node, { movable: !!window.KnightlyDesktop && !this.busy });
    const link = this.links.get(node);
    if (link && this.moves) {
      link.classList.add('kr-active');
      const box = this.moves.getBoundingClientRect();
      const r = link.getBoundingClientRect();
      if (r.top < box.top || r.bottom > box.bottom) this.moves.scrollTop += r.top - box.top - box.height / 3;
    }
    if (this.bar) {
      const fill = this.bar.firstChild as HTMLElement;
      const text = this.bar.lastChild as HTMLElement;
      this.bar.classList.toggle('kr-evalbar-none', !node.eval);
      fill.style.height = (node.eval ? whiteShare(node.eval) * 100 : 50) + '%';
      text.textContent = node.eval ? formatEval(node.eval) : '';
    }
  }

  prev(): void {
    if (this.side === 'back' && this.current.parent) this.go(this.current.parent);
  }

  next(): void {
    if (this.side === 'back' && this.current.children.length) this.go(this.current.children[0]);
  }

  destroy(): void {
    this.board.destroy();
  }
}

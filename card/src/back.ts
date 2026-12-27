// The back: the position before the mistake with the answer drawn on it, beside the annotated game. On desktop,
// Stockfish and Maia-3 of the add-on follow along; elsewhere the card can run its own (phone.ts).
import type { Move } from 'chessops/types';
import { makeSan } from 'chessops/san';
import { makeUci, parseUci } from 'chessops/util';
import { arrowsAt, draw, hover, LiveMove, newLayer, Threat, threatArrows } from './arrows';
import { recall } from './attempts';
import { showDatabase } from './database-panel';
import { button, h } from './dom';
import { effectsButtons } from './effects-panel';
import { evaluationOf, formatEval } from './eval';
import { Bars, evalBars } from './evalbar';
import { Frame } from './frame';
import { keep, kept, saveArrows, savedArrows, send } from './kept';
import type { Message } from './message';
import type { Assessment } from './mobile/engine';
import { label, writeMoves } from './movelist';
import { addMove, AnnotatedGame, answers, easeOf, fensTo, mistakeAt, MoveNode, parseGame, pathTo } from './moves';
import { kindOf } from './nags';
import { NoteEditor } from './note-editor';
import { loadMobile } from './phone';
import { Engine, PlayView } from './play';
import { make, positionOf } from './position';
import { maiaRatings } from './ratings';
import { playSound, soundOf } from './sound';

const ANALYSE_KEY = 'kr-analyse';
const FILL_WAIT = 600; // ms on a position without moves before the add-on is asked for some
const GRADES = { 1: 'Again', 2: 'Hard', 3: 'Good', 4: 'Easy' };

const at = (node: MoveNode): string => pathTo(node).join(' ');

/** Whether a move is one to ask the add-on for a comment on: not a good one, and not commented yet. */
function unexplained(node: MoveNode | undefined): boolean {
  return !node || (!node.info.why && !node.nags.some(n => kindOf(n) === 'good'));
}

export class Back {
  private readonly frame: Frame;
  private readonly bars: Bars;
  private readonly desktop = !!window.KnightlyDesktop;
  private readonly moves = h('div', 'kr-moves');
  private readonly links = new Map<MoveNode, HTMLElement>();
  private readonly depth = h('span', 'kr-depth');
  private readonly layer = newLayer();
  private pointer?: { x: number; y: number };
  /** The legend's entry for the threats, there while they are shown. */
  private readonly threatKey = h('span', 'kr-legend-item');
  private readonly shown = savedArrows();

  // On desktop.
  private note?: NoteEditor;
  private saveButton?: HTMLButtonElement;
  private database?: HTMLElement;
  private autoTimer?: number;
  /** The positions already asked to be filled in, by path. */
  private readonly filled = new Set<string>();
  /** A move is being added. */
  private busy = false;
  /** The path of a move being added, whose sound was heard when it was made. */
  private heard?: string;
  /** An error is shown. It goes when something is asked again. */
  private failed = false;
  /** What the add-on has been asked to judge, by request. */
  private readonly asked = new Map<number, { ok: (a: Assessment) => void; fail: (e: Error) => void }>();
  private requests = 0;

  // Elsewhere.
  private analyseButton?: HTMLButtonElement;
  /** Stockfish and Maia-3 running in the card. Whatever they find stays on screen: the note is never changed. */
  private analysing = false;

  private current: MoveNode;
  private live?: { depth: number; moves: LiveMove[]; wdl: number | null; deepening: number };
  /** Why the analysis goes on without Maia-3, if it does. */
  private noMaia = '';
  /** Maia-3's likely moves in the position shown. */
  private replies: LiveMove[] = [];
  private threats: Threat[] = [];
  /** The moves played during this review, by the path of the position they were played in. */
  private readonly played = new Map<string, Set<string>>();
  private playing?: PlayView;
  private gone = false;

  /** `key`: what the front's attempt is remembered under. */
  constructor(
    private readonly root: HTMLElement,
    private game: AnnotatedGame,
    private mistake: MoveNode,
    private readonly key: string,
  ) {
    const before = (this.current = mistake.parent!);
    this.bars = evalBars(before.turn === 'black');
    this.frame = new Frame(root, game, mistake, before, m => this.play(m), [this.bars.sf.el, this.bars.maia.el]);
    this.addLayer();
    this.addControls();
    this.addLegend();
    this.frame.main.appendChild(this.desktop ? this.desktopSide() : this.phoneSide());
    this.writeList();
    this.describe();
    this.go(before);
    if (!this.desktop) {
      if (kept(ANALYSE_KEY) === '1') this.setAnalysing(true);
      return;
    }
    // The mistake, and a different wrong try from the front, get their comment if they have none yet.
    const moves = new Set<string>();
    if (unexplained(mistake)) moves.add(mistake.uci!);
    const first = recall(key);
    if (first && unexplained(before.children.find(c => c.uci === first.uci))) moves.add(first.uci);
    if (moves.size) send({ op: 'add', action: 'explain', move: [...moves].join(' '), path: pathTo(before) });
  }

  private addLayer(): void {
    const { wrap } = this.frame;
    // Not in the wrap: the board in it is up to 8 pixels smaller, as chessground wants whole pixels for the squares.
    wrap.querySelector('cg-container')!.appendChild(this.layer);
    wrap.addEventListener('pointermove', e => {
      this.pointer = { x: e.clientX, y: e.clientY };
      hover(this.layer, this.pointer);
    });
    wrap.addEventListener('pointerleave', () => {
      this.pointer = undefined;
      hover(this.layer, undefined);
    });
  }

  private addControls(): void {
    const { controls } = this.frame;
    button(controls, '◀', () => this.prev());
    button(controls, '▶', () => this.next());
    button(controls, 'Puzzle position', () => this.go(this.mistake.parent!));
    for (const [who, text, name] of [
      ['sf', 'SF arrows', 'The moves Stockfish finds good'],
      ['maia', 'Maia arrows', 'The moves Maia-3 expects from players of that rating'],
      [
        'threats',
        'Threats',
        'What the side that is not to move would win by a move now, beyond what any free move does',
      ],
    ] as const) {
      const b = button(controls, text, () => {
        this.shown[who] = !this.shown[who];
        saveArrows(this.shown); // on desktop the add-on then looks for the threats
        show();
        this.paintArrows();
        if (who === 'threats' && !this.desktop) {
          const text = 'Threats are found by the analysis: turn on Stockfish + Maia-3.';
          if (!this.analysing) this.depth.textContent = this.shown.threats ? text : '';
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
    effectsButtons(controls, () => this.frame.showCaptured());
  }

  private addLegend(): void {
    const legend = this.frame.column.appendChild(h('div', 'kr-legend'));
    const entry = (item: HTMLElement, kind: string, text: string) => {
      item.append(h('i', 'kr-swatch kr-swatch-' + kind), text);
      legend.appendChild(item);
    };
    for (const [kind, text] of [
      ['good', 'good'],
      ['neutral', 'playable'],
      ['bad', 'mistake'],
      ['maia', 'expected by Maia-3'],
      ['game', 'played in the game'],
    ])
      entry(h('span', 'kr-legend-item'), kind, text);
    entry(this.threatKey, 'threat', 'threat');
    legend.appendChild(
      h('span', 'kr-legend-keys', 'wider: more players play it · SF rank −win% lost · M Maia rank, % of players'),
    );
  }

  private desktopSide(): HTMLElement {
    const side = h('div', 'kr-side-col');
    const tools = h('div', 'kr-tools');
    button(tools, 'Play from here', () => this.startPlay());
    this.saveButton = button(tools, 'Save analysis', () => {
      this.note!.flush();
      send({ op: 'save' });
    });
    this.saveButton.classList.add('kr-save');
    this.saveButton.hidden = true;
    tools.appendChild(this.depth);
    this.note = new NoteEditor(
      () => pathTo(this.current),
      () => this.busy,
    );
    this.database = h('div', 'kr-db');
    this.database.hidden = true;
    side.append(this.moves, tools, this.note.el, this.database);
    return side;
  }

  private phoneSide(): HTMLElement {
    const side = h('div', 'kr-side-col');
    const tools = h('div', 'kr-tools');
    button(tools, 'Play from here', () => this.startPlay());
    this.analyseButton = button(tools, 'Stockfish + Maia-3', () => this.setAnalysing(!this.analysing));
    tools.appendChild(this.depth);
    side.append(tools, this.moves);
    return side;
  }

  /** The position shown, played out against Maia-3 in place of the back until the player comes back. */
  private startPlay(): void {
    if (this.playing || this.busy) return; // the answer to a move being added would be missed
    this.note?.flush();
    window.clearTimeout(this.autoTimer);
    if (this.desktop) send({ op: 'pause' });
    else window.KnightlyMobile?.stop();
    const hidden = Array.from(this.root.children);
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
    const load = this.desktop ? () => Promise.resolve(desktop) : loadMobile;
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
    this.forget();
    if (!on) window.KnightlyMobile?.stop();
    this.go(this.current); // starts the analysis
  }

  private analyse(): void {
    const node = this.current;
    const here = () => !this.gone && this.current === node;
    const say = (text: string) => {
      if (here() && this.analysing) this.say(text);
    };
    this.noMaia = '';
    say('Loading…');
    loadMobile()
      .then(
        engine => {
          if (!here() || !this.analysing) return;
          return engine.look(
            {
              fens: fensTo(node).slice(-8),
              ratings: maiaRatings(this.game.headers),
              theirs: node.turn !== this.mistake.parent!.turn,
              threats: this.shown.threats,
            },
            {
              live: (depth, moves, wdl) => {
                if (!here()) return;
                this.found({ depth, moves, wdl, deepening: 0 });
              },
              replies: moves => {
                if (!here()) return;
                this.replies = moves;
                this.paint();
              },
              threats: moves => {
                if (!here()) return;
                this.threats = moves;
                this.paintArrows();
              },
              status: say,
              noMaia: why => {
                if (here()) this.noMaia = ' · Maia-3 stopped: ' + why;
              },
            },
          );
        },
        () =>
          say(
            'Stockfish and Maia-3 are not in this collection yet: open Anki with the add-on on the computer, then sync both.',
          ),
      )
      .catch(e => say('Stockfish or Maia-3 stopped: ' + (e instanceof Error ? e.message : String(e))));
  }

  private writeList(): void {
    const top = this.moves.scrollTop;
    writeMoves(
      this.moves,
      this.game.root,
      this.mistake,
      this.links,
      n => formatEval(n.eval!),
      n => this.go(n),
    );
    this.moves.scrollTop = top;
    this.links.get(this.current)?.classList.add('kr-active');
  }

  /** A move made on the board. */
  private play(move: Move): void {
    const uci = makeUci(move);
    const here = at(this.current);
    if (!this.played.has(here)) this.played.set(here, new Set());
    this.played.get(here)!.add(uci);
    const known = this.current.children.find(c => c.uci === uci);
    if (!this.desktop) {
      if (known) return this.go(known);
      // Shown like any other, and gone with the card.
      const node = addMove(this.current, make(positionOf(this.current.fen), move));
      this.writeList();
      return this.go(node);
    }
    if (!known) return this.askToAdd(uci);
    if (unexplained(known)) send({ op: 'add', action: 'explain', move: uci, path: pathTo(this.current) });
    this.go(known);
  }

  private askToAdd(uci: string): void {
    if (this.busy) return this.go(this.current);
    this.note!.flush();
    this.busy = true;
    this.frame.say('', 'Asking Stockfish…');
    const path = pathTo(this.current);
    playSound(soundOf(make(positionOf(this.current.fen), parseUci(uci)!).san));
    this.heard = [...path, uci].join(' ');
    send({ op: 'add', action: 'move', move: uci, path });
  }

  /** A position without a single move known gets Stockfish's and Maia-3's, once the player stays on it. */
  private fillIn(): void {
    window.clearTimeout(this.autoTimer);
    if (!this.desktop || this.current.children.length) return;
    const path = pathTo(this.current);
    this.autoTimer = window.setTimeout(() => {
      const there = path.join(' ');
      if (this.current.children.length || at(this.current) !== there || this.filled.has(there)) return;
      this.filled.add(there);
      send({ op: 'add', action: 'auto', path });
    }, FILL_WAIT);
  }

  message(msg: Message): void {
    if (msg.type === 'assessed') {
      const waiting = this.asked.get(msg.id);
      this.asked.delete(msg.id);
      if (msg.error) return waiting?.fail(new Error(msg.error));
      return waiting?.ok(msg);
    }
    if (msg.type === 'skipped') return void this.filled.delete(msg.path.join(' '));
    if (msg.type === 'from' || this.playing) return;
    if (msg.type === 'error') {
      if (msg.action === 'move') {
        this.busy = false; // other failures don't end the wait for a move
        this.heard = undefined;
      }
      this.showBoard(); // not go(), which would ask again for what just failed, without end
      this.failed = true;
      return this.frame.say('bad', msg.error + (this.busy ? ' Your move is still being added…' : ''));
    }
    if (msg.type === 'game' || msg.type === 'live') return this.update(msg);
    if (msg.path.join(' ') !== at(this.current)) return;
    if (msg.type === 'database') {
      showDatabase(this.database!, msg.data, m => this.play(m));
    } else if (msg.type === 'replies') {
      this.replies = msg.moves;
      this.paint();
    } else {
      this.threats = msg.moves;
      this.paintArrows();
    }
  }

  /** The add-on's game is not the one shown any more. */
  private update(msg: Extract<Message, { pgn: string }>): void {
    const game = parseGame(msg.pgn, this.game.last);
    const mistake = game && mistakeAt(game, this.mistake.ply);
    if (!game || !mistake) return;
    const here = pathTo(this.current);
    this.game = game;
    this.mistake = mistake;
    const find = (path: string[]) => path.reduce((n, uci) => n.children.find(c => c.uci === uci) || n, game.root);
    this.current = find(here);
    if (msg.type === 'game') {
      this.saveButton!.hidden = !msg.dirty;
      this.writeList();
      if (msg.path) {
        this.busy = false;
        this.describe();
        this.go(find(msg.path));
      }
      return;
    }
    if (msg.path.join(' ') !== here.join(' ')) return;
    this.writeList();
    this.found(msg);
  }

  /** The back's first words: how the front went, and the answers. */
  private describe(): void {
    const best = answers(this.mistake).map(label).join(', ');
    const a = recall(this.key);
    const ease = a ? easeOf(a.progress) : 1;
    const said = ['In the game: ' + label(this.mistake) + '.'];
    if (best) said.push('! moves: ' + best + '.');
    said.push('Suggested: ' + GRADES[ease] + '.');
    if (a) {
      const move = parseUci(a.uci);
      said.unshift('You played ' + (move ? makeSan(positionOf(this.mistake.parent!.fen), move) : a.uci) + '.');
    }
    this.frame.say(`grade-${ease}`, said.join(' '));
  }

  private paintArrows(): void {
    const node = this.current;
    const played = new Set(this.played.get(at(node)) || []);
    const before = this.mistake.parent!;
    const first = node === before && recall(this.key);
    if (first) played.add(first.uci);
    const arrows = arrowsAt(node, this.mistake, played, this.live?.moves || [], this.replies, this.shown);
    draw(this.layer, [...arrows, ...threatArrows(this.threats, this.shown)], before.turn);
    hover(this.layer, this.pointer);
    this.threatKey.style.display = this.shown.threats ? '' : 'none';
  }

  /** What the live search has now. */
  private found(live: NonNullable<Back['live']>): void {
    this.live = live;
    this.say(
      'Stockfish, depth ' +
        live.depth +
        ', multipv ' +
        live.moves.length +
        (live.deepening ? ' · deepening ' + live.deepening + ' other positions' : ''),
    );
    this.paint();
  }

  /** How the analysis is going. */
  private say(text: string): void {
    this.depth.textContent = text + this.noMaia;
  }

  /** Arrows and bars for the current position, from the file and from the live search. */
  private paint(): void {
    this.paintArrows();
    const { live, current: node } = this;
    const best = live?.moves[0];
    this.bars.sf.evaluation(best ? evaluationOf(best) : node.eval);
    this.bars.maia.score(live?.wdl ?? node.info.wdl);
  }

  private showBoard(): void {
    this.frame.board.show(this.current, { movable: (this.desktop || this.analysing) && !this.busy });
  }

  /** What the searches said was of another position, or of another search. */
  private forget(): void {
    this.live = undefined;
    this.replies = [];
    this.threats = [];
    this.depth.textContent = '';
  }

  private go(node: MoveNode): void {
    this.note?.flush();
    this.links.get(this.current)?.classList.remove('kr-active');
    const elsewhere = at(this.current) !== at(node);
    if (node.parent === this.current) {
      if (this.heard !== at(node)) playSound(soundOf(node.san!));
      this.heard = undefined;
    }
    const moved = elsewhere || !this.live;
    this.current = node;
    this.showBoard();
    this.follow(node);
    if (moved) {
      if (this.failed) this.describe();
      this.failed = false;
      this.forget();
      if (this.database) showDatabase(this.database, undefined, () => {});
      if (this.desktop) send({ op: 'open', path: pathTo(node) });
      else if (this.analysing) this.analyse();
    }
    this.fillIn();
    this.frame.showPlayers(node);
    this.note?.show(node.comment, elsewhere);
    this.paint();
  }

  /** Marks the move in the list, and brings it into sight. */
  private follow(node: MoveNode): void {
    const link = this.links.get(node);
    if (!link) return;
    link.classList.add('kr-active');
    const box = this.moves.getBoundingClientRect();
    const r = link.getBoundingClientRect();
    if (r.top < box.top || r.bottom > box.bottom) this.moves.scrollTop += r.top - box.top - box.height / 3;
  }

  prev(): void {
    if (!this.playing && this.current.parent) this.go(this.current.parent);
  }

  next(): void {
    if (!this.playing && this.current.children.length) this.go(this.current.children[0]);
  }

  destroy(): void {
    window.clearTimeout(this.autoTimer);
    this.gone = true;
    this.playing?.destroy();
    if (this.analysing) window.KnightlyMobile?.stop();
    this.frame.board.destroy();
  }
}

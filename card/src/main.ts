// Bundle entry. Exposed as the global `KnightlyGame`; the templates call mount().
import css from './styles.css';
import baseCss from 'chessground/assets/chessground.base.css';
import boardCss from 'chessground/assets/chessground.brown.css';
import piecesCss from 'chessground/assets/chessground.cburnett.css';
import { clozeOrdinal, fieldHtmlToText } from './field';
import { PlayState, PlayView } from './play';
import { CardView, Message } from './view';

let current: CardView | undefined;
let keysBound = false;

function injectStyles(): void {
  if (document.getElementById('kr-style')) return;
  const style = document.createElement('style');
  style.id = 'kr-style';
  style.textContent = [baseCss, boardCss, piecesCss, css].join('\n');
  (document.head || document.documentElement).appendChild(style);
}

function bindKeys(): void {
  if (keysBound) return;
  keysBound = true;
  document.addEventListener('keydown', e => {
    if (!current || !document.getElementById('kr-root') || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target instanceof HTMLTextAreaElement) return;
    if (e.key === 'ArrowLeft') {
      current.prev();
      e.preventDefault();
    } else if (e.key === 'ArrowRight') {
      current.next();
      e.preventDefault();
    }
  });
}

/** Mount (or re-mount) the card currently in the DOM. Safe to call repeatedly. */
export function mount(): void {
  if (current) {
    try {
      current.destroy();
    } catch (_) {
      /* the old DOM may be gone */
    }
    current = undefined;
  }
  const root = document.getElementById('kr-root');
  if (!root) return;
  injectStyles();
  bindKeys();
  const fail = (msg: string) => {
    root.textContent = '';
    const box = document.createElement('div');
    box.className = 'kr-error';
    box.textContent = 'Knightly Review: ' + msg;
    root.appendChild(box);
  };
  const cloze = document.querySelector('#kr-cloze');
  const pgn = document.querySelector('#kr-pgn');
  const ply = cloze ? clozeOrdinal(cloze) : undefined;
  if (!pgn || ply === undefined) return fail('could not read this card’s fields.');
  const made = CardView.create(
    root,
    root.getAttribute('data-side') === 'back' ? 'back' : 'front',
    fieldHtmlToText(pgn.innerHTML),
    ply,
  );
  if (typeof made === 'string') return fail(made);
  current = made;
}

/** Called by the add-on with the live analysis and with what the back asked for. */
export function message(msg: Message): void {
  current?.message(msg);
}

let playing: PlayView | undefined;

/** Called by the add-on in its "play from here" window, first without a state and then with each one. */
export function play(state?: PlayState): void {
  if (!playing) {
    injectStyles();
    playing = new PlayView(document.getElementById('kr-play')!);
  }
  if (state) playing.show(state);
}

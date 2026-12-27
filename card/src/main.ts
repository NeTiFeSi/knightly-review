// Bundle entry. Exposed as the global `KnightlyGame`; the templates call mount().
import css from './styles.css';
import baseCss from 'chessground/assets/chessground.base.css';
import boardCss from 'chessground/assets/chessground.brown.css';
import piecesCss from 'chessground/assets/chessground.cburnett.css';
import { clozeOrdinal, fieldHtmlToText } from './field';
import { Back } from './back';
import { h } from './dom';
import { Front } from './front';
import type { Message } from './message';
import { mistakeAt, parseGame } from './moves';

let current: Front | Back | undefined;
let keysBound = false;

function injectStyles(): void {
  if (document.getElementById('kr-style')) return;
  const style = document.createElement('style');
  style.id = 'kr-style';
  // The pieces are also drawn outside the board, beside the players' names.
  const pieces = piecesCss.replace(/\.cg-wrap piece/g, 'piece');
  style.textContent = [baseCss, boardCss, pieces, css].join('\n');
  (document.head || document.documentElement).appendChild(style);
}

function bindKeys(): void {
  if (keysBound) return;
  keysBound = true;
  document.addEventListener('keydown', e => {
    if (!current || !document.getElementById('kr-root') || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target instanceof HTMLTextAreaElement) return;
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    if (current instanceof Back) {
      if (e.key === 'ArrowLeft') current.prev();
      else current.next();
    }
    e.preventDefault();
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
    root.appendChild(h('div', 'kr-error', 'Knightly Review: ' + msg));
  };
  const cloze = document.querySelector('#kr-cloze');
  const pgn = document.querySelector('#kr-pgn');
  const ply = cloze ? clozeOrdinal(cloze) : undefined;
  if (!pgn || ply === undefined) return fail('could not read this card’s fields.');
  const text = fieldHtmlToText(pgn.innerHTML);
  const game = parseGame(text);
  if (!game) return fail('The PGN of this note could not be read.');
  const mistake = mistakeAt(game, ply);
  if (!mistake) return fail('This game has no move ' + ply + ' any more.');
  const key = ply + ':' + (game.headers.get('Site') || '') + ':' + text.length;
  current = new (root.getAttribute('data-side') === 'back' ? Back : Front)(root, game, mistake, key);
}

/** Called by the add-on with the live analysis and with what the back asked for. */
export function message(msg: Message): void {
  current?.message(msg);
}

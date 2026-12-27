// The player's games that reached the position shown, as the add-on finds them.
import type { Move } from 'chessops/types';
import { parseUci } from 'chessops/util';
import { h } from './dom';

/** Results are the player's. */
export interface Database {
  games: number;
  moves: { uci: string; san: string; games: number; win: number; draw: number; loss: number }[];
  list: { white: string; black: string; date: string; score: number | null }[];
}

/** Writes `data` into `box`, which is hidden when no other game got there. */
export function showDatabase(box: HTMLElement, data: Database | undefined, onMove: (move: Move) => void): void {
  box.textContent = '';
  box.hidden = !data || data.games < 2;
  if (!data || box.hidden) return;
  box.appendChild(h('div', 'kr-db-title', 'Your games with this position: ' + data.games));
  for (const m of data.moves) {
    const row = box.appendChild(h('button', 'kr-db-row'));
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
      if (move) onMove(move);
    });
  }
  for (const g of data.list) {
    const score = g.score === null ? '*' : g.score === 1 ? 'won' : g.score === 0 ? 'lost' : 'draw';
    box.appendChild(h('div', 'kr-db-game', [g.date, g.white + ' – ' + g.black, score].filter(x => x).join(' · ')));
  }
}

// What the add-on tells the card, and the globals the two share.
import type { LiveMove, Threat } from './arrows';
import type { Database } from './database-panel';
import type { Assessment } from './mobile/engine';

/** Paths are UCIs from the start of the game. */
export type Message =
  | { type: 'game'; pgn: string; path?: string[]; dirty: boolean }
  | {
      type: 'live';
      pgn: string;
      path: string[];
      depth: number;
      moves: LiveMove[];
      wdl: number | null;
      deepening: number;
    }
  | { type: 'replies'; path: string[]; moves: LiveMove[] }
  | { type: 'threats'; path: string[]; moves: Threat[] }
  | { type: 'database'; path: string[]; data: Database }
  | ({ type: 'assessed'; id: number; error?: string } & Assessment)
  | { type: 'from'; move: string; from: number }
  | { type: 'skipped'; path: string[] }
  | { type: 'error'; error: string; action?: string | null };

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

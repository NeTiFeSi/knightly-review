// Loads the play-out engines (#87) from the media file _kr_playout.js, once per page: AnkiDroid's new study screen
// keeps the page between cards, so they load once per session there.
import type { Engines } from './playout';

const SCRIPT = '_kr_playout.js';

declare global {
  interface Window {
    KRPlayout?: { create: () => Promise<Engines> };
    __krEngines?: Promise<Engines>;
  }
}

function loadScript(): Promise<void> {
  if (window.KRPlayout) return Promise.resolve();
  return new Promise((ok, bad) => {
    const s = document.createElement('script');
    s.src = SCRIPT;
    s.onload = () => (window.KRPlayout ? ok() : bad(new Error(SCRIPT + ' did not load')));
    s.onerror = () => bad(new Error(SCRIPT + ' is missing from the collection media'));
    document.head.appendChild(s);
  });
}

/**
 * The engines, loading them on the first call. A failed load is forgotten, so a later card tries again; so are
 * engines that failed mid-play (a search that timed out leaves lite stopped), so the next card loads fresh ones.
 */
export function loadEngines(): Promise<Engines> {
  if (!window.__krEngines) {
    const loading: Promise<Engines> = loadScript()
      .then(() => window.KRPlayout!.create())
      .then(e => {
        const forget = (err: unknown): never => {
          if (window.__krEngines === loading) window.__krEngines = undefined;
          throw err;
        };
        return {
          judge: fen => e.judge(fen).catch(forget),
          maia: (fen, prior, selfElo, oppoElo) => e.maia(fen, prior, selfElo, oppoElo).catch(forget),
        };
      });
    window.__krEngines = loading;
    loading.catch(() => {
      if (window.__krEngines === loading) window.__krEngines = undefined;
    });
  }
  return window.__krEngines;
}

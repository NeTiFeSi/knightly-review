// Loads the play-out engines (#87) from the media file _kr_playout.js, once per page: AnkiDroid's new study screen
// keeps the page between cards, so they load once per session there.
import type { Engines } from './playout';

const SCRIPT = '_kr_playout.js';

/** The engines as the bundle makes them: `close` frees them. */
type Loaded = Engines & { close?: () => void };

/**
 * Longest wait for the engines to load (about 39 MB to read, two WASM modules to compile): past it the card goes on
 * with the tree's replies rather than wait for ever. Engines that turn up later are freed.
 */
const LOAD_TIMEOUT = 90000;

declare global {
  interface Window {
    KRPlayout?: { create: () => Promise<Loaded> };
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
    const created = loadScript().then(() => window.KRPlayout!.create());
    const loading: Promise<Engines> = new Promise<Loaded>((ok, bad) => {
      let late = false;
      const t = setTimeout(() => {
        late = true;
        bad(new Error('the play-out engines took too long to load'));
      }, LOAD_TIMEOUT);
      created.then(
        e => {
          clearTimeout(t);
          if (late) e.close?.();
          else ok(e);
        },
        err => {
          clearTimeout(t);
          bad(err);
        },
      );
    }).then(e => {
      const forget = (err: unknown): never => {
        if (window.__krEngines === loading) {
          window.__krEngines = undefined;
          e.close?.(); // a stopped lite or a hung Maia-3 is no use to the next card
        }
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

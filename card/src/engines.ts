// Loads the play-out engines (#87) from the media file _kr_playout.js, once per page: AnkiDroid's new study screen
// keeps the page between cards, so they load once per session there.
import type { Engines } from './playout';

const SCRIPT = '_kr_playout.js';

/** The engines as the bundle makes them: `close` frees them; `alive` is false once they can't be used. */
type Loaded = Engines & { close?: () => void; alive?: () => boolean; judgeBest?: Engines['judge'] };

/**
 * Longest wait for the engines to load (about 39 MB to read, two WASM modules to compile): past it the card goes on
 * with the tree's replies rather than wait for ever. Engines that turn up later are freed.
 */
const LOAD_TIMEOUT = 90000;

declare global {
  interface Window {
    KRPlayout?: { create: () => Promise<Loaded> };
    __krEngines?: Promise<Loaded>;
  }
}

/** The engines as one card holds them: `release` (when the card goes) stops its late failures closing them. */
export interface Held {
  ready: Promise<Engines>;
  release(): void;
}

function loadScript(): Promise<void> {
  if (window.KRPlayout) return Promise.resolve();
  return new Promise((ok, bad) => {
    const s = document.createElement('script');
    s.src = SCRIPT;
    const fail = (err: Error) => {
      s.remove(); // the next card adds its own: failed tags don't pile up in the head
      bad(err);
    };
    s.onload = () => (window.KRPlayout ? ok() : fail(new Error(SCRIPT + ' did not load')));
    s.onerror = () => fail(new Error(SCRIPT + ' is missing from the collection media'));
    document.head.appendChild(s);
  });
}

/** Engines being made. One load at a time: a card after a load that took too long waits for it, not a second one. */
let creating: Promise<Loaded> | undefined;
/** Engines a card took. The others turned up after every card had stopped waiting for them, and are freed. */
const taken = new WeakSet<Loaded>();

function create(): Promise<Loaded> {
  if (!creating) {
    const p = loadScript().then(() => window.KRPlayout!.create());
    creating = p;
    p.then(
      e => {
        creating = undefined;
        // after the waiting cards' own handlers on `p`, which all run before this timer
        setTimeout(() => {
          if (!taken.has(e)) e.close?.();
        }, 0);
      },
      () => {
        creating = undefined;
      },
    );
  }
  return creating;
}

/**
 * The engines, loading them on the first call. A failed load is forgotten, so a later card tries again; so are
 * engines that failed mid-play (a search that timed out leaves lite stopped), so the next card loads fresh ones.
 * A card that has gone (`release`) does that only when the engines died (a search timed out): another failure of
 * its late answer is not the next card's, but dead engines are no use to it either.
 */
export function loadEngines(): Held {
  if (!window.__krEngines) {
    const created = create();
    const loading = new Promise<Loaded>((ok, bad) => {
      let late = false;
      const t = setTimeout(() => {
        late = true;
        bad(new Error('the play-out engines took too long to load'));
      }, LOAD_TIMEOUT);
      created.then(
        e => {
          clearTimeout(t);
          if (late) return; // freed by create() unless a later card takes them
          taken.add(e);
          ok(e);
        },
        err => {
          clearTimeout(t);
          bad(err);
        },
      );
    });
    window.__krEngines = loading;
    loading.catch(() => {
      if (window.__krEngines === loading) window.__krEngines = undefined;
    });
  }
  const shared = window.__krEngines;
  let released = false;
  const ready = shared.then((e): Engines => {
    const forget = (err: unknown): never => {
      const dead = e.alive ? !e.alive() : false;
      if ((!released || dead) && window.__krEngines === shared) {
        window.__krEngines = undefined;
        e.close?.(); // a stopped lite or a hung Maia-3 is no use to the next card
      }
      throw err;
    };
    return {
      // engines from before the hints have no judgeBest: their judgement gives no move
      judge: (fen, nodes) => (e.judgeBest ? e.judgeBest(fen, nodes) : e.judge(fen, nodes)).catch(forget),
      maia: (fen, prior, selfElo, oppoElo) => e.maia(fen, prior, selfElo, oppoElo).catch(forget),
    };
  });
  return {
    ready,
    release: () => {
      released = true;
    },
  };
}

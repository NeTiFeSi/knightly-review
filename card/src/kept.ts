// What the player chose on the card, remembered: by the add-on on desktop, on the device elsewhere.
import type { Shown } from './arrows';
import './message';

export function send(message: object): void {
  window.pycmd?.('knightly:' + JSON.stringify(message));
}

/** What `keep` kept on this device. AnkiDroid serves each review from another port, which has a storage of its own but
 * the same cookies. */
export function kept(key: string): string | undefined {
  try {
    const found = document.cookie.split('; ').find(c => c.startsWith(key + '='));
    return found ? decodeURIComponent(found.slice(key.length + 1)) : (localStorage.getItem(key) ?? undefined);
  } catch (_) {
    return undefined; // no storage
  }
}

export function keep(key: string, value: string): void {
  try {
    document.cookie = key + '=' + encodeURIComponent(value) + '; max-age=31536000; path=/; SameSite=Lax';
    localStorage.setItem(key, value);
  } catch (_) {
    /* no storage */
  }
}

const ARROWS_KEY = 'kr-arrows';

/** Whose arrows are shown on the back. */
export function savedArrows(): Shown {
  const on = ((window.KnightlyDesktop ? window.KnightlyArrows : kept(ARROWS_KEY)) ?? 'sf maia').split(' ');
  return { sf: on.includes('sf'), maia: on.includes('maia'), threats: on.includes('threats') };
}

export function saveArrows(shown: Shown): void {
  const on = (['sf', 'maia', 'threats'] as const).filter(k => shown[k]).join(' ');
  window.KnightlyArrows = on;
  if (window.KnightlyDesktop) send({ op: 'arrows', shown: on });
  else keep(ARROWS_KEY, on);
}

const EFFECTS_KEY = 'kr-effects';

export interface Effects {
  sound: boolean;
  /** Of the sounds, up to 100. */
  volume: number;
  /** Whether a good answer can get a message over the board. */
  messages: boolean;
  /** Whether the captured pieces are shown beside the players' names. */
  captured: boolean;
}

export function readEffects(saved: string | undefined): Effects {
  const volume = /\bvolume=(\d+)/.exec(saved || '');
  return {
    sound: !/\bsound=0/.test(saved || ''),
    volume: volume ? Math.min(100, +volume[1]) : 50,
    messages: !/\bmessages=0/.test(saved || ''),
    captured: !/\bcaptured=0/.test(saved || ''),
  };
}

/** Read when first needed: the page lives on from card to card. */
let chosen: Effects | undefined;

export function effects(): Effects {
  return (chosen ??= readEffects(window.KnightlyDesktop ? window.KnightlyEffects : kept(EFFECTS_KEY)));
}

export function setEffects(change: Partial<Effects>): void {
  chosen = { ...effects(), ...change };
  const { sound, volume, messages, captured } = chosen;
  const text = 'sound=' + +sound + ' volume=' + volume + ' messages=' + +messages + ' captured=' + +captured;
  if (window.KnightlyDesktop) send({ op: 'effects', chosen: text });
  else keep(EFFECTS_KEY, text);
}

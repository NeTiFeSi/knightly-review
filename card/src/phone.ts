// Loads `_kr_mobile.js`: Stockfish and Maia-3 in the card itself, for clients without the add-on.

type Mobile = NonNullable<Window['KnightlyMobile']>;

const SCRIPT = '_kr_mobile.js';
let loading: Promise<Mobile> | undefined;

/** The script is run once: a second copy would have engines of its own, which nothing stops. */
export function loadMobile(): Promise<Mobile> {
  if (window.KnightlyMobile) return Promise.resolve(window.KnightlyMobile);
  loading ??= new Promise((ok, fail) => {
    const s = document.createElement('script');
    s.src = SCRIPT;
    s.onload = () => ok(window.KnightlyMobile!);
    s.onerror = () => {
      s.remove();
      loading = undefined;
      fail(new Error('missing'));
    };
    document.head.appendChild(s);
  });
  return loading;
}

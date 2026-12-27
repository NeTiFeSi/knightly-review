// The buttons for the sounds and messages.
import { button, h, ownKeys } from './dom';
import { effects, send, setEffects } from './kept';
import { playSound } from './sound';

// Drawn, as not every device has the characters.
const SPEAKER =
  '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" ' +
  'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path fill="currentColor" d="M4 9v6h4l5 4V5L8 9z"/>';
const SPEAKER_ON = '<path d="M16.5 9a4 4 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11"/>';
const SPEAKER_OFF = '<path d="M17 9.5l5 5M22 9.5l-5 5"/>';

/** A button that turns the sounds on and off, and one that opens the choice of volume and messages. `onCaptured`: the
 * captured pieces were switched on or off. */
export function effectsButtons(controls: HTMLElement, onCaptured: () => void): void {
  const sound = button(controls, '', () => {
    setEffects({ sound: !effects().sound });
    show();
    playSound('move');
  });
  const show = () => {
    const on = effects().sound;
    sound.innerHTML = SPEAKER + (on ? SPEAKER_ON : SPEAKER_OFF) + '</svg>';
    sound.title = on ? 'Turn the sounds off' : 'Turn the sounds on';
    sound.setAttribute('aria-label', 'Sounds');
    sound.setAttribute('aria-pressed', String(on));
  };
  show();
  sound.classList.add('kr-sound');
  const panel = h('div', 'kr-effects');
  panel.hidden = true;
  const b = button(controls, '⚙\uFE0E', () => {
    panel.hidden = !panel.hidden;
    b.setAttribute('aria-expanded', String(!panel.hidden));
  });
  b.title = 'Volume, messages and captured pieces';
  b.setAttribute('aria-label', b.title);
  b.setAttribute('aria-expanded', 'false');
  const input = (type: string, text: string) => {
    const el = panel.appendChild(h('label', 'kr-effect', text)).appendChild(h('input', ''));
    el.type = type;
    ownKeys(el); // the arrow keys and the space bar
    // Anki's own shortcut for the space bar comes before the page: the add-on hands the key over while this has it.
    for (const t of ['focus', 'blur'])
      el.addEventListener(t, () => window.KnightlyDesktop && send({ op: 'keys', here: t === 'focus' }));
    // After the mouse, the keys are the reviewer's again.
    el.addEventListener('pointerup', () => window.setTimeout(() => el.blur()));
    return el;
  };
  const volume = input('range', 'Volume');
  volume.min = '10';
  volume.max = '100';
  volume.step = '10';
  volume.value = String(effects().volume);
  volume.addEventListener('change', () => {
    setEffects({ volume: +volume.value, sound: true });
    show();
    playSound('move');
  });
  const check = (text: string, what: 'messages' | 'captured', then = () => {}) => {
    const box = input('checkbox', text);
    box.checked = effects()[what];
    box.addEventListener('change', () => {
      setEffects({ [what]: box.checked });
      then();
    });
  };
  check('Messages', 'messages');
  check('Captured pieces', 'captured', onCaptured);
  controls.after(panel);
}

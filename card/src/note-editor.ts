// The box where the comment on the position shown is written. It goes to the add-on as it is typed, which answers
// once the player pauses.
import { h, ownKeys } from './dom';
import { send } from './kept';

const WAIT = 300; // ms after the last key until the add-on is asked to answer

export class NoteEditor {
  readonly el = h('textarea', 'kr-note-edit');
  private timer?: number;

  /** `path`: of the position shown. While a move is being added (`busy`) nothing can be written: the text would be split
   * between the two positions. */
  constructor(
    private readonly path: () => string[],
    busy: () => boolean,
  ) {
    this.el.placeholder = 'Comment on this position…';
    this.el.rows = 3;
    let was = '';
    this.el.addEventListener('input', () => {
      if (busy()) return void (this.el.value = was);
      window.clearTimeout(this.timer);
      const path = this.path();
      // At once: the player may leave the card before the pause.
      send({ op: 'comment', path, text: this.el.value, typing: true });
      this.timer = window.setTimeout(() => this.send(path), WAIT);
    });
    // Not `readOnly`: the keys would then be Anki's shortcuts, and grade the card. Composed text can't be cancelled, and
    // is taken out again.
    this.el.addEventListener('beforeinput', e => {
      was = this.el.value;
      if (busy()) e.preventDefault();
    });
    this.el.addEventListener('blur', () => this.flush());
    ownKeys(this.el);
  }

  /** `elsewhere`: the card went to another position; what is being written about the same one is left alone. */
  show(text: string, elsewhere: boolean): void {
    if (elsewhere || document.activeElement !== this.el) this.el.value = text;
  }

  /** Send now what is waiting to be sent. */
  flush(): void {
    if (this.timer === undefined) return;
    window.clearTimeout(this.timer);
    this.send(this.path());
  }

  private send(path: string[]): void {
    this.timer = undefined;
    send({ op: 'comment', path, text: this.el.value });
  }
}

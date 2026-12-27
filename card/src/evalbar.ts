// The two bars beside a board: Stockfish's evaluation and Maia-3's expected score.
import { h } from './dom';
import { Evaluation, formatEval, whiteShare } from './eval';

export class EvalBar {
  readonly el = h('div', 'kr-bar-col');
  private readonly bar = h('div', 'kr-evalbar');
  private readonly fill = h('div', 'kr-evalbar-fill');
  private readonly text = h('div', 'kr-evalbar-text');

  constructor(name: string, flip: boolean, cls = '') {
    if (cls) this.bar.classList.add(cls);
    this.bar.classList.toggle('kr-flip', flip);
    this.bar.append(this.fill, this.text);
    this.el.append(this.bar, h('div', 'kr-bar-name', name));
  }

  evaluation(ev: Evaluation | undefined): void {
    this.show(ev && whiteShare(ev), ev ? formatEval(ev) : '');
  }

  /** `share`: White's expected score, 0 to 1. */
  score(share: number | undefined): void {
    this.show(share, share === undefined ? '' : Math.round(share * 100) + '%');
  }

  private show(share: number | undefined, text: string): void {
    this.bar.classList.toggle('kr-evalbar-none', share === undefined);
    this.fill.style.height = (share === undefined ? 50 : share * 100) + '%';
    this.text.textContent = text;
  }
}

export interface Bars {
  sf: EvalBar;
  maia: EvalBar;
}

/** `flip`: Black is at the bottom. */
export const evalBars = (flip: boolean): Bars => ({
  sf: new EvalBar('SF', flip),
  maia: new EvalBar('Maia', flip, 'kr-evalbar-maia'),
});

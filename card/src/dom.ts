// The few DOM helpers the card needs.

export function h<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, text?: string): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

export function button(parent: HTMLElement, text: string, onClick: () => void): HTMLButtonElement {
  const b = parent.appendChild(h('button', 'kr-btn', text));
  b.type = 'button';
  b.addEventListener('click', onClick);
  return b;
}

/** The keys typed in `el` are its own, not the reviewer's shortcuts. */
export function ownKeys(el: HTMLElement): void {
  for (const t of ['keydown', 'keypress', 'keyup']) el.addEventListener(t, e => e.stopPropagation());
}

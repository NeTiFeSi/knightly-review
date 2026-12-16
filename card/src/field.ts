// Reading what the Anki template rendered.

export function fieldHtmlToText(html: string): string {
  const withBreaks = html
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(div|p)>/gi, '\n')
    .replace(/<[^>]*>/g, '');
  const ta = document.createElement('textarea');
  ta.innerHTML = withBreaks;
  return ta.value.replace(/ /g, ' ');
}

export function clozeOrdinal(el: ParentNode): number | undefined {
  const span = el.querySelector('.cloze');
  if (!span) return undefined;
  const attr = span.getAttribute('data-ordinal');
  if (attr && /^\d+$/.test(attr)) return parseInt(attr, 10);
  const m = /\d+/.exec(span.textContent || '');
  return m ? parseInt(m[0], 10) : undefined;
}

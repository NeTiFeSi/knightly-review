
/** The judged lines synced in the note's hidden `Judged` element for this card: {line: {moves, loss, count}}. */
export function syncedJudged(cardKey: string, root: Document = document): Record<string, JudgedLine> {
  const el = root.getElementById('kr-judged');
  if (!el) return {};
  const ta = root.createElement('textarea');
  ta.innerHTML = (el.innerHTML || '').replace(/<[^>]*>/g, '');
  try {
    const all = JSON.parse(ta.value || '{}') as Record<string, Record<string, JudgedLine>>;
    return (all && typeof all === 'object' && all[cardKey]) || {};
  } catch (_) {
    return {};
  }
}

export interface JudgedLine {
  moves: string[];
  loss: number;
  count: number;
}

/**
 * The record the desktop add-on writes for a judged line (`kr:judged:` JSON): the line's moves, the loss lite gave,
 * and how often it was played through, one more than the count synced before (#138).
 */
export function judgedPayload(cardKey: string, moves: string[], loss: number, synced: Record<string, JudgedLine>): string {
  const line = moves.join(' ');
  const count = (synced[line]?.count ?? 0) + 1;
  return JSON.stringify({ key: cardKey, line, moves, loss, count });
}

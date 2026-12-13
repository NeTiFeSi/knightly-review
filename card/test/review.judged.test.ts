// The judged lines (#138): the payload the desktop add-on writes, with the count one more than the count synced.
import { describe, expect, it } from 'vitest';
import { judgedPayload } from '../src/review';

describe('judged lines', () => {
  it('the payload is the line, its loss, and one more than the count synced before', () => {
    const synced = { 'd2d4 c7c5': { moves: ['d2d4', 'c7c5'], loss: 2, count: 4 } };
    const p = JSON.parse(judgedPayload('K', ['d2d4', 'c7c5'], 2, synced));
    expect(p).toEqual({ key: 'K', line: 'd2d4 c7c5', moves: ['d2d4', 'c7c5'], loss: 2, count: 5 });
    expect(JSON.parse(judgedPayload('K', ['a2a3'], 1, {})).count).toBe(1);
  });
});

// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { NoteEditor } from '../src/note-editor';

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  delete window.pycmd;
});

it('sends what is typed at once, and asks for an answer after a pause', () => {
  const sent: object[] = [];
  window.pycmd = (m: string) => void sent.push(JSON.parse(m.slice('knightly:'.length)));
  const editor = new NoteEditor(
    () => ['e2e4'],
    () => false,
  );
  const comment = (text: string) => ({ op: 'comment', path: ['e2e4'], text });
  for (const text of ['M', 'My']) {
    editor.el.value = text;
    editor.el.dispatchEvent(new Event('input'));
    expect(sent[sent.length - 1]).toEqual({ ...comment(text), typing: true });
  }
  vi.advanceTimersByTime(1000);
  expect(sent.slice(2)).toEqual([comment('My')]);
});

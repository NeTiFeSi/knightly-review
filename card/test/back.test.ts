// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Back } from '../src/back';
import type { Listener } from '../src/mobile/engine';
import { keep } from '../src/kept';
import { mistakeAt, parseGame } from '../src/moves';

const game = parseGame('1. e4 e5 2. Qh5 $2 ( 2. Nf3 $1 ) 2... Nc6 *')!;

describe('the analysis on the phone', () => {
  let asked: Listener[];
  const line = () => document.querySelector('.kr-depth')!.textContent;
  const bar = () => document.querySelector('.kr-evalbar-text')!.textContent;
  const click = (text: string) =>
    [...document.querySelectorAll('button')].find(b => b.textContent === text)!.dispatchEvent(new Event('click'));

  beforeEach(async () => {
    asked = [];
    keep('kr-analyse', '0');
    keep('kr-arrows', 'sf maia');
    document.body.innerHTML = '<div id="kr-root"></div>';
    const look = vi.fn(async (_position: unknown, to: Listener) => void asked.push(to));
    window.KnightlyMobile = { look, stop: vi.fn(), assess: vi.fn() };
    new Back(document.getElementById('kr-root')!, game, mistakeAt(game, 3)!, 'key');
    click('Stockfish + Maia-3');
  });

  it('says that it is loading until there is a result', async () => {
    expect(line()).toBe('Loading…');
    await vi.waitFor(() => expect(asked).toHaveLength(1));
    asked[0].status('Loading Stockfish…');
    asked[0].replies([]);
    expect(line()).toBe('Loading Stockfish…');
    asked[0].live(12, [], null);
    expect(line()).toBe('Stockfish, depth 12, multipv 0');
  });

  it('says so again at another move, and nothing once it is off', async () => {
    await vi.waitFor(() => expect(asked).toHaveLength(1));
    asked[0].live(12, [], null);
    click('▶');
    expect(line()).toBe('Loading…');
    click('Stockfish + Maia-3');
    expect(line()).toBe('');
  });

  it('says so when it starts again for the threats, and keeps what it had', async () => {
    await vi.waitFor(() => expect(asked).toHaveLength(1));
    asked[0].live(20, [{ uci: 'g1f3', san: 'Nf3', cp: 777, mate: null, nag: 1, info: {} }], null);
    expect(bar()).toBe('+7.8');
    click('Threats');
    expect(line()).toBe('Loading…');
    await vi.waitFor(() => expect(asked).toHaveLength(2));
    asked[1].replies([]);
    expect(line()).toBe('Loading…');
    expect(bar()).toBe('+7.8');
    asked[1].live(3, [], null);
    expect(line()).toBe('Stockfish, depth 3, multipv 0');
  });

  it('says all the time that Maia-3 is missing, until it is asked again', async () => {
    await vi.waitFor(() => expect(asked).toHaveLength(1));
    asked[0].noMaia('no such file');
    asked[0].status('Loading Stockfish…');
    expect(line()).toBe('Loading Stockfish… · Maia-3 stopped: no such file');
    asked[0].live(12, [], null);
    expect(line()).toBe('Stockfish, depth 12, multipv 0 · Maia-3 stopped: no such file');
    click('▶');
    expect(line()).toBe('Loading…');
  });

  it('says so when the engines cannot start', async () => {
    await vi.waitFor(() => expect(asked).toHaveLength(1));
    vi.mocked(window.KnightlyMobile!.look).mockImplementation(() => {
      throw new Error('no workers here');
    });
    click('▶');
    await vi.waitFor(() => expect(line()).toBe('Stockfish or Maia-3 stopped: no workers here'));
  });
});

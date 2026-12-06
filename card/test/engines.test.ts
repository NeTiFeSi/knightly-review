import { afterEach, describe, expect, it, vi } from 'vitest';

/** Fake engines whose judge fails: count how often they are closed. */
function fake() {
  const e = {
    closed: 0,
    dead: false,
    alive: () => !e.dead,
    judge: () => Promise.reject(new Error('Stockfish lite gave no WDL')),
    maia: () => Promise.resolve({ uci: 'e2e4', win: 0.5 }),
    close() {
      e.closed++;
    },
  };
  return e;
}

async function setup(create: () => Promise<ReturnType<typeof fake>>) {
  vi.resetModules();
  const w = { KRPlayout: { create } } as unknown as Window;
  vi.stubGlobal('window', w);
  const mod = await import('../src/engines');
  return { w, loadEngines: mod.loadEngines };
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('the play-out engines (#87)', () => {
  it("a card that has gone doesn't close the engines the next card uses", async () => {
    const e = fake();
    const { w, loadEngines } = await setup(() => Promise.resolve(e));
    const a = loadEngines();
    const ea = await a.ready;
    const b = loadEngines();
    await b.ready;
    a.release(); // card A replaced by card B
    await expect(ea.judge('fen')).rejects.toThrow('no WDL');
    expect(e.closed).toBe(0);
    expect(w.__krEngines).toBeDefined();
    // B's own failure does close them, so the card after it loads fresh ones
    await expect((await b.ready).judge('fen')).rejects.toThrow('no WDL');
    expect(e.closed).toBe(1);
    expect(w.__krEngines).toBeUndefined();
  });

  it('a card that has gone still drops engines that died, so the next card loads fresh ones', async () => {
    const e = fake();
    const { w, loadEngines } = await setup(() => Promise.resolve(e));
    const a = loadEngines();
    const ea = await a.ready;
    loadEngines(); // card B
    a.release();
    e.dead = true; // A's lite search timed out: the worker is gone for everyone
    await expect(ea.judge('fen')).rejects.toThrow();
    expect(e.closed).toBe(1);
    expect(w.__krEngines).toBeUndefined();
  });

  it('a card after a load that took too long waits for that load, not a second one', async () => {
    vi.useFakeTimers();
    let done!: (e: ReturnType<typeof fake>) => void;
    const create = vi.fn(() => new Promise<ReturnType<typeof fake>>(ok => (done = ok)));
    const { loadEngines } = await setup(create);
    const a = loadEngines().ready.catch(err => err);
    await vi.advanceTimersByTimeAsync(90000);
    expect(String(await a)).toContain('too long');
    const b = loadEngines().ready;
    expect(create).toHaveBeenCalledTimes(1);
    const e = fake();
    done(e);
    await b;
    await vi.advanceTimersByTimeAsync(1);
    expect(e.closed).toBe(0); // taken by the second card
  });

  it('engines that turn up after every card stopped waiting are freed', async () => {
    vi.useFakeTimers();
    let done!: (e: ReturnType<typeof fake>) => void;
    const { loadEngines } = await setup(() => new Promise(ok => (done = ok)));
    const a = loadEngines().ready.catch(err => err);
    await vi.advanceTimersByTimeAsync(90000);
    await a;
    const e = fake();
    done(e);
    await vi.advanceTimersByTimeAsync(1);
    expect(e.closed).toBe(1);
  });
});

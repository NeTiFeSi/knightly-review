import { describe, expect, it } from 'vitest';
import { readEffects } from '../src/kept';
import { gain, parseInfo, praise } from '../src/moves';
import { soundOf } from '../src/sound';

describe('the message for a good move', () => {
  it('names the rating that finds it', () => {
    expect(praise(parseInfo('[%kr sf=2 from=2200]'))).toBe('Played like a 2200!');
    expect([800, 1100, 1700, 1800, 2100].map(from => praise({ from }).split(' ')[2])).toEqual([
      'an',
      'an',
      'a',
      'an',
      'a',
    ]);
  });

  it('names the machine only for Stockfish’s best move', () => {
    expect(praise({ sf: 1, from: 0 })).toBe('Played like a machine!');
    expect(praise({ sf: 2, from: 0 })).toBe('');
  });

  it('is nothing for a move that is no surprise, or not known to be', () => {
    expect(praise(parseInfo('[%kr sf=1 from=-1]'))).toBe('');
    expect(praise({ sf: 1 })).toBe('');
  });
});

describe('the message for a better move than in the game', () => {
  it('is the accuracy gained, by Lichess’s formula', () => {
    expect(gain({ loss: 12 }, { loss: 0 })).toBe('+42% accuracy');
    expect(gain({ loss: 60 }, { loss: 1.5 })).toBe('+89% accuracy');
  });

  it('is nothing without a gain, or in a file without the numbers', () => {
    expect(gain({ loss: 0 }, { loss: 0 })).toBe('');
    expect(gain({}, { loss: 0 })).toBe('');
  });
});

describe('the sound of a move', () => {
  it('is that of what it does', () => {
    expect(['e4', 'Nxe5', 'O-O', 'O-O-O+', 'Qxf7#', 'exd8=Q'].map(soundOf)).toEqual([
      'move',
      'capture',
      'castle',
      'check',
      'check',
      'capture',
    ]);
  });
});

describe('the choice of effects', () => {
  it('is on until changed', () => {
    expect(readEffects(undefined)).toEqual({ sound: true, volume: 50, messages: true, captured: true });
    expect(readEffects('sound=0 volume=30 messages=0')).toEqual({
      sound: false,
      volume: 30,
      messages: false,
      captured: true,
    });
    expect(readEffects('volume=900 captured=0')).toEqual({ sound: true, volume: 100, messages: true, captured: false });
  });
});

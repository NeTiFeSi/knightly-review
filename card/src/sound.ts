// The sounds, made here with Web Audio: nothing to download, license or sync. Knocks of wood for the moves, tones for
// the rest.
import { effects } from './kept';

export type Sound = 'move' | 'capture' | 'castle' | 'check' | 'right' | 'wrong' | 'end';

/** The sound of a move, from its SAN. */
export function soundOf(san: string): Sound {
  if (/[+#]/.test(san)) return 'check';
  if (san.startsWith('O-O')) return 'castle';
  return san.includes('x') ? 'capture' : 'move';
}

const LATE = 250; // ms: a sound that could not start by then is dropped
const IDLE = 3000; // ms without a sound after which the audio device is let go

let context: AudioContext | undefined;
let noise: AudioBuffer | undefined;
let idle: number | undefined;

function knock(ctx: BaseAudioContext, out: AudioNode, at: number, pitch: number, loud: number): void {
  if (!noise) {
    noise = ctx.createBuffer(1, 4800, 48000);
    const data = noise.getChannelData(0);
    for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
  }
  const click = ctx.createBufferSource();
  click.buffer = noise;
  const band = ctx.createBiquadFilter();
  band.type = 'bandpass';
  band.frequency.value = pitch * 6;
  band.Q.value = 1.2;
  click.connect(band).connect(fade(ctx, out, at, loud, 0.035));
  click.start(at);
  click.stop(at + 0.08);
  tone(ctx, out, at, pitch, loud * 0.8, 0.07);
}

function tone(ctx: BaseAudioContext, out: AudioNode, at: number, pitch: number, loud: number, length: number): void {
  const wave = ctx.createOscillator();
  wave.type = pitch > 350 ? 'triangle' : 'sine';
  wave.frequency.value = pitch;
  wave.connect(fade(ctx, out, at, loud, length));
  wave.start(at);
  wave.stop(at + length * 1.5);
}

/** A gain that jumps to `loud` at `at` and has faded away after `length` seconds. */
function fade(ctx: BaseAudioContext, out: AudioNode, at: number, loud: number, length: number): GainNode {
  const gain = ctx.createGain();
  gain.gain.setValueAtTime(0.0001, at);
  gain.gain.exponentialRampToValueAtTime(loud, at + 0.003);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + length);
  gain.connect(out);
  return gain;
}

/** Puts `sound` on `ctx` at the time `at`. */
export function compose(ctx: BaseAudioContext, out: AudioNode, sound: Sound, at: number): void {
  if (sound === 'move') knock(ctx, out, at, 210, 0.6);
  else if (sound === 'capture') {
    knock(ctx, out, at, 320, 0.7);
    knock(ctx, out, at + 0.035, 190, 0.6);
  } else if (sound === 'castle') {
    knock(ctx, out, at, 210, 0.6);
    knock(ctx, out, at + 0.12, 240, 0.6);
  } else if (sound === 'check') {
    knock(ctx, out, at, 230, 0.6);
    tone(ctx, out, at + 0.02, 988, 0.22, 0.18);
  } else if (sound === 'right') {
    tone(ctx, out, at, 659, 0.25, 0.16);
    tone(ctx, out, at + 0.09, 988, 0.25, 0.32);
  } else if (sound === 'wrong') {
    tone(ctx, out, at, 233, 0.45, 0.16);
    tone(ctx, out, at + 0.11, 175, 0.45, 0.28);
  } else {
    for (const [i, pitch] of [392, 494, 587].entries()) tone(ctx, out, at + i * 0.1, pitch, 0.25, 0.5);
  }
}

/** Plays `sound`, `delay` seconds from now. Silent where the browser wants a touch before the first sound. */
export function playSound(sound: Sound, delay = 0): void {
  const { sound: on, volume } = effects();
  if (!on || typeof AudioContext === 'undefined') return;
  try {
    const ctx = (context ??= new AudioContext());
    const start = () => {
      const out = ctx.createGain();
      out.gain.value = (volume / 100) ** 2;
      out.connect(ctx.destination);
      compose(ctx, out, sound, ctx.currentTime + delay + 0.005);
      window.clearTimeout(idle);
      idle = window.setTimeout(() => void ctx.suspend(), IDLE);
    };
    if (ctx.state === 'running') return start();
    const asked = Date.now();
    ctx.resume().then(
      () => {
        if (Date.now() - asked <= LATE) start();
      },
      () => undefined,
    );
  } catch (_) {
    /* no audio device: the card goes on without */
  }
}

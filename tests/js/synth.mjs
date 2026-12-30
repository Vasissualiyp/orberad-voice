// Synthetic microphone frames: room noise plus events made by formula. The snap, clap and knock
// have the shapes of orberad_voice.testing.bursts_wav: a snap is a high-pass noise burst (4 ms rise,
// gone within 25 ms), a clap 60 ms of 300-3000 Hz noise, a knock 80 ms of decaying 150 Hz.

import { FRAME } from '../../src/orberad_voice/static/logic/gestures-logic.js';

export const RATE = 48000;
export const FRAME_MS = (FRAME * 1000) / RATE;

function random(seed) {
  let state = seed;
  return () => {
    state = (state * 1664525 + 1013904223) % 4294967296;
    return (state / 4294967296) * 2 - 1;
  };
}

const pole = (hz) => 1 - Math.exp((-2 * Math.PI * hz) / RATE);
const sine = (hz, ms) => Math.sin((2 * Math.PI * hz * ms) / 1000);

// Each event is {at (ms), len (ms), make(seeded) -> sample(msSinceStart)}.
export const snap = (at, amplitude = 0.4) => ({
  at,
  len: 25,
  make(noise) {
    let previous = 0;
    return (t) => {
      const white = noise();
      const step = white - previous;
      previous = white;
      return amplitude * (t < 4 ? t / 4 : Math.exp(-(t - 4) / 5)) * step;
    };
  },
});

export const clap = (at, amplitude = 0.9) => ({
  at,
  len: 60,
  make(noise) {
    let first = 0;
    let second = 0;
    let slow = 0;
    return (t) => {
      first += pole(3000) * (noise() - first);
      second += pole(3000) * (first - second);
      slow += pole(300) * (second - slow);
      const fade = t < 35 ? 1 : Math.exp(-(t - 35) / 7);
      return amplitude * Math.min(1, t / 2) * fade * (second - slow);
    };
  },
});

export const knock = (at, amplitude = 0.6) => ({
  at,
  len: 80,
  make: () => (t) => amplitude * Math.min(1, t / 2) * Math.exp(-t / 22) * sine(150, t),
});

/** A key click: short, bright and very quiet. */
export const click = (at, amplitude = 0.04) => ({
  at,
  len: 10,
  make: (noise) => (t) => amplitude * Math.exp(-t / 2) * noise(),
});

/** Speech-like: a low fundamental with harmonics. */
export const voice = (at, len, amplitude = 0.25) => ({
  at,
  len,
  make: () => (t) => amplitude * (sine(140, t) + 0.5 * sine(280, t) + 0.3 * sine(1500, t)),
});

export const hiss = (at, len) => ({ at, len, make: (noise) => () => 0.08 * noise() });

export const hum = (at, len) => ({ at, len, make: () => (t) => 0.12 * sine(200, t) });

/** Consecutive frames of `ms` milliseconds holding the events over a background of noise. */
export function frames(ms, events = [], { background = 0.003, seed = 7 } = {}) {
  const noise = random(seed);
  const playing = events.map((event) => ({ ...event, sample: event.make(noise) }));
  return Array.from({ length: Math.ceil(ms / FRAME_MS) }, (_, f) => {
    const frame = new Float32Array(FRAME);
    for (let i = 0; i < FRAME; i += 1) {
      const t = ((f * FRAME + i) * 1000) / RATE;
      let value = noise() * background;
      for (const { at, len, sample } of playing) {
        if (t >= at && t < at + len) value += sample(t - at);
      }
      frame[i] = value;
    }
    return frame;
  });
}

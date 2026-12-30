import assert from 'node:assert/strict';
import test from 'node:test';

import {
  CLAP_NOSPEECH_MS,
  FRAME,
  GAP_MAX_MS,
  GAP_MIN_MS,
  SEND_CANCEL_MS,
  TRIPLE_MS,
  createDetector,
  frameStats,
  hintText,
  levelOf,
  stripGestureNoise,
} from '../../src/orberad_voice/static/logic/gestures-logic.js';
import { RATE, clap, click, frames, hiss, hum, knock, snap, voice } from './synth.mjs';

/** The results of a detector over a synthetic recording, as "kind count" words. */
function run(options, ms, events, synth) {
  const detector = createDetector({ sampleRate: RATE, ...options });
  return frames(ms, events, synth)
    .map((frame) => detector.feed(frame))
    .filter(Boolean)
    .map(({ kind, count }) => `${kind}${count}`);
}

const ALL = { snap: 'normal', clap: 'normal', knock: 'normal' };
const NOT_GESTURES = [voice(100, 1500), hiss(1700, 400), click(2300), click(2500)];

test('the constants of the gestures', () => {
  assert.deepEqual(
    [FRAME, GAP_MIN_MS, GAP_MAX_MS, SEND_CANCEL_MS, CLAP_NOSPEECH_MS, TRIPLE_MS],
    [512, 150, 700, 1500, 5000, 450],
  );
  assert.equal(levelOf('high'), 'high');
  assert.equal(levelOf('loud'), 'off');
  assert.equal(levelOf(null), 'off');
});

test('frame statistics separate the high and the low band', () => {
  const [dull] = frames(10, [voice(0, 20)], { background: 0 });
  const [bright] = frames(10, [hiss(0, 20)], { background: 0 });
  const low = frameStats(dull);
  const high = frameStats(bright);
  assert.ok(low.lf / low.rms > high.lf / high.rms);
  assert.ok(high.hf / high.rms > low.hf / low.rms);
});

test('two snaps make a double, one alone does not', () => {
  assert.deepEqual(run(ALL, 2000, [snap(1000), snap(1300)]), ['snap1', 'snap2']);
  assert.deepEqual(run(ALL, 2500, [snap(1000)]), ['snap1']);
});

test('snaps too close or too far apart make no double', () => {
  assert.ok(!run(ALL, 2000, [snap(1000), snap(1080)]).includes('snap2'));
  assert.ok(!run(ALL, 3000, [snap(1000), snap(2000)]).includes('snap2'));
});

test('a double clap and a double knock', () => {
  assert.deepEqual(run(ALL, 2500, [clap(1000), clap(1350)]), ['clap1', 'clap2']);
  assert.deepEqual(run(ALL, 2500, [knock(1000), knock(1350)]), ['knock1', 'knock2']);
});

test('one gesture is never taken for another', () => {
  assert.deepEqual(run({ snap: 'normal' }, 2500, [clap(1000), clap(1350)]), []);
  assert.deepEqual(run({ clap: 'normal' }, 2500, [snap(1000), snap(1300)]), []);
  assert.deepEqual(run({ knock: 'normal' }, 2500, [snap(1000), clap(1400), snap(1800)]), []);
  // a single knock may sound like the start of a clap; it never makes a pair
  const knocks = run({ snap: 'normal', clap: 'normal' }, 2500, [knock(1000), knock(1350)]);
  assert.ok(!knocks.some((hit) => hit.endsWith('2')), knocks.join());
  const mixed = run(ALL, 2500, [clap(1000), snap(1350)]);
  assert.deepEqual(mixed, ['clap1', 'snap1']);
});

test('speech, hiss and key clicks are no gesture', () => {
  assert.deepEqual(run(ALL, 3000, NOT_GESTURES), []);
});

test('snaps over speech or a hum still count', () => {
  assert.ok(run(ALL, 2500, [voice(0, 1000), snap(1200), snap(1500)]).includes('snap2'));
  assert.deepEqual(run(ALL, 2500, [hum(0, 3000), snap(1000), snap(1300)]), ['snap1', 'snap2']);
});

test('a lower sensitivity wants a louder gesture', () => {
  const cases = [
    ['snap', snap, 0.04],
    ['clap', clap, 0.2],
    ['knock', knock, 0.09],
  ];
  for (const [kind, make, amplitude] of cases) {
    const soft = [make(1000, amplitude), make(1350, amplitude)];
    assert.ok(!run({ [kind]: 'low' }, 2500, soft).includes(`${kind}2`), `${kind} low`);
    assert.ok(run({ [kind]: 'high' }, 2500, soft).includes(`${kind}2`), `${kind} high`);
  }
});

test('a third clap counts only when triples are asked for', () => {
  const three = [clap(1000), clap(1300), clap(1600)];
  assert.deepEqual(run({ clap: 'normal', triple: true }, 2500, three), ['clap1', 'clap2', 'clap3']);
  assert.deepEqual(run({ clap: 'normal' }, 2500, three), ['clap1', 'clap2', 'clap1']);
});

test('why() says once why a sharp sound was not the gesture', () => {
  const reasons = (options, events) => {
    const detector = createDetector({ sampleRate: RATE, ...options });
    const told = [];
    for (const frame of frames(1200, events)) {
      detector.feed(frame);
      const why = detector.why();
      if (why) told.push(`${why.kind} ${why.reason}`);
    }
    return told;
  };
  assert.deepEqual(reasons({ snap: 'normal' }, [click(500, 0.05)]), ['snap quiet']);
  assert.ok(reasons({ knock: 'normal' }, [hiss(500, 30)]).includes('knock bright'));
  // with a clap also listened for, a clap must not be reported as a bad snap
  assert.deepEqual(reasons({ snap: 'normal', clap: 'normal' }, [clap(500)]), []);
});

test('hint sentences', () => {
  assert.equal(
    hintText({ kind: 'snap', reason: 'quiet' }),
    'too quiet for a snap: snap closer or raise the sensitivity',
  );
  assert.equal(hintText({ kind: 'snap', reason: 'dull' }), 'too dull for a snap');
  assert.equal(hintText({ kind: 'knock', reason: 'bright' }), 'not a knock: too bright');
  assert.equal(hintText(null), null);
});

test('stripGestureNoise drops bracketed notes at the end only', () => {
  assert.equal(stripGestureNoise('run the tests [click] (snaps fingers)'), 'run the tests');
  assert.equal(stripGestureNoise('run the tests *snap*'), 'run the tests');
  assert.equal(stripGestureNoise('use *args* here'), 'use *args* here');
  assert.equal(stripGestureNoise('call f(x) please'), 'call f(x) please');
  assert.equal(stripGestureNoise('[click]'), '');
  assert.equal(stripGestureNoise('a [1] [2] [3] [4] [5]'), 'a [1]');
});

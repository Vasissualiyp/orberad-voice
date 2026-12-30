import assert from 'node:assert/strict';
import test from 'node:test';

import { rmsDb, speechHeard, utteranceEnd } from '../../src/orberad_voice/static/logic/levels.js';

const ticks = (db, ms) => Array(ms / 100).fill(db);
const quiet = (ms) => ticks(-70, ms);
const loud = (ms) => ticks(-20, ms);

test('rmsDb', () => {
  assert.equal(rmsDb([0, 0, 0]), -Infinity);
  assert.equal(rmsDb([]), -Infinity);
  assert.equal(rmsDb([1, -1, 1, -1]), 0);
  assert.equal(rmsDb([0.5, -0.5]), -6);
});

test('speechHeard wants 300 ms above the gate', () => {
  assert.equal(speechHeard([...quiet(1000), ...loud(200)]), false);
  assert.equal(speechHeard([...loud(100), ...quiet(500), ...loud(200)]), true);
  assert.equal(speechHeard(ticks(-45, 1000)), false);
  assert.equal(speechHeard(loud(200), 200), true);
});

test('utteranceEnd: done after speech and then quiet', () => {
  assert.equal(utteranceEnd([...loud(500), ...quiet(800)]), null);
  assert.equal(utteranceEnd([...loud(500), ...quiet(900)]), 'done');
  assert.equal(utteranceEnd([...loud(200), ...quiet(900)]), 'done');
});

test('utteranceEnd: nobody spoke', () => {
  assert.equal(utteranceEnd(quiet(5900)), null);
  assert.equal(utteranceEnd(quiet(6000)), 'nobody');
  assert.equal(utteranceEnd([...quiet(5900), ...loud(100)]), null);
  assert.equal(utteranceEnd(quiet(2000), { maxWaitMs: 2000 }), 'nobody');
});

test('utteranceEnd: the longest an utterance may be', () => {
  assert.equal(utteranceEnd(loud(9900)), null);
  assert.equal(utteranceEnd(loud(10000)), 'done');
  assert.equal(utteranceEnd(quiet(1000), { maxMs: 1000 }), 'nobody');
});

import assert from 'node:assert/strict';
import test from 'node:test';

import { keysOf, match, normalise } from '../../src/orberad_voice/static/logic/matcher.js';

test('normalise', () => {
  assert.equal(normalise('  Yes, DO it!  '), 'yes do it');
  assert.equal(normalise('Été — déjà?'), 'été déjà');
});

test('keysOf turns spoken letters into keys', () => {
  const table = [
    ['G', ['g']],
    ['Gee.', ['g']],
    ['jay, kay.', ['j', 'k']],
    ['double u', ['w']],
    ['Double-you', ['w']],
    ['x-ray', ['x']],
    ['the letter queue', ['q']],
    ['Alpha Bravo Charlie Delta Echo', ['a', 'b', 'c', 'd']],
    ['escape', ['Escape']],
    ['cancel', ['Escape']],
    ['undo', ['Backspace']],
    ['I think so', []],
    ['Are you sure about that', []],
    ['5', []],
    ['', []],
  ];
  for (const [said, keys] of table) assert.deepEqual(keysOf(said), keys, said);
});

test('keysOf honours the alphabet, the length and the filler words', () => {
  assert.deepEqual(keysOf('a s', { alphabet: 'asdf' }), ['a', 's']);
  assert.deepEqual(keysOf('g', { alphabet: 'a-f' }), []);
  assert.deepEqual(keysOf('a b c', { max: 2 }), ['a', 'b']);
  assert.deepEqual(keysOf('choose b', { filler: ['choose'] }), ['b']);
});

test('match', () => {
  const phrases = [
    { id: 'run', say: ['run the tests', 'start the tests'] },
    { id: 'stop', say: ['stop'] },
  ];
  assert.deepEqual(match('Run the tests.', phrases), { id: 'run', score: 1 });
  const near = match('please run the tests', phrases);
  assert.equal(near.id, 'run');
  assert.ok(near.score >= 0.8 && near.score < 1);
  assert.equal(match('runs the tests', phrases), null); // "runs" is too short for an edit
  assert.equal(match('start the testz', phrases).id, 'run'); // five letters may differ by one
  assert.equal(match('open the window', phrases), null);
  assert.equal(match('', phrases), null);
  assert.equal(match('run tests', phrases, { min: 0.9 }), null);
});

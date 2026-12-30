import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DOWN_MS,
  PREFETCH,
  errorKind,
  next,
  sentences,
  start,
  toFetch,
} from '../../src/orberad_voice/static/logic/speak-logic.js';

test('sentences splits after punctuation and drops what is not for reading', () => {
  assert.deepEqual(sentences('One. Two! Three? Four… five'), [
    'One.',
    'Two!',
    'Three?',
    'Four…',
    'five',
  ]);
  assert.deepEqual(sentences('Version 1.5 is **out** in `main`.'), ['Version 1.5 is out in main.']);
  assert.deepEqual(
    sentences('## Done\n- see [the notes](https://example.com/a) at https://example.com/b.'),
    ['Done see the notes at .'],
  );
  assert.deepEqual(sentences('```\ncode here\n```\nAfter.'), ['After.']);
  assert.deepEqual(sentences('commit 1a2b3c4d9 fixed 1234567 lines, defaced'), [
    'commit fixed 1234567 lines, defaced',
  ]);
  assert.deepEqual(sentences('  ...  '), []);
});

test('sentences cuts long pieces at a space', () => {
  const cut = sentences('word '.repeat(200));
  assert.ok(cut.length > 2);
  assert.ok(cut.every((piece) => piece.length <= 400 && !piece.startsWith(' ')));
  assert.equal(cut.join(' '), 'word '.repeat(200).trim());
  assert.deepEqual(
    sentences('a'.repeat(900)).map((piece) => piece.length),
    [400, 400, 100],
  );
});

test('the queue plays in order', () => {
  assert.equal(PREFETCH, 2);
  assert.equal(DOWN_MS, 60000);
  let q = start(['a', 'b', 'c', 'd', 'e'], 1);
  assert.deepEqual(toFetch(q), [0, 1, 2]);
  q = next(q, { type: 'loaded', i: 1 });
  assert.equal(q.s, 'loading');
  q = next(q, { type: 'loaded', i: 0 });
  assert.equal(q.s, 'playing');
  q = next(q, { type: 'ended', i: 0 });
  assert.deepEqual([q.i, q.s], [1, 'playing']);
  assert.deepEqual(toFetch(q), [2, 3]);
  assert.equal(start([], 2).s, 'done');
});

test('the queue and failures', () => {
  const q = start(['a', 'b'], 1);
  const failed = (from, status, i = 0) => next(from, { type: 'failed', i, status });
  assert.equal(failed(q, 502).s, 'down');
  assert.equal(failed(q, 404).s, 'off');
  assert.equal(failed(q, 403).s, 'stopped');
  assert.equal(failed(q, 504).i, 1);
  const once = failed(q, 429);
  assert.deepEqual([once.i, once.s, toFetch(once)], [0, 'loading', [0, 1]]);
  assert.equal(failed(once, 429).i, 1); // the second failure skips the sentence
  assert.equal(failed(failed(q, 400, 1), 400).s, 'done');
  assert.equal(next(q, { type: 'stop' }).s, 'stopped');
  assert.equal(next(q, { type: 'loaded', i: 0, gen: 9 }), q);
  assert.deepEqual(toFetch(next(q, { type: 'stop' })), []);
});

test('errorKind', () => {
  const table = [
    [504, 'skip'],
    [400, 'skip'],
    [413, 'skip'],
    [502, 'down'],
    [503, 'down'],
    [0, 'down'],
    [404, 'off'],
    [401, 'stop'],
    [403, 'stop'],
    [402, 'stop'],
    [424, 'stop'],
    [429, 'retry'],
    [500, 'retry'],
  ];
  for (const [status, kind] of table) assert.equal(errorKind(status), kind, String(status));
});

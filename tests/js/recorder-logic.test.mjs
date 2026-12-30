import assert from 'node:assert/strict';
import test from 'node:test';

import {
  LIVE_MAX_S,
  MIMES,
  acceptPreview,
  clock,
  errorText,
  insertText,
  keyAction,
  micTitle,
  whereWord,
  next,
  pickMime,
  shouldPreview,
  spaced,
  supported,
  transcribePath,
} from '../../src/actl_voice/static/logic/recorder-logic.js';

const at = (s, t0 = 0) => ({ s, t0, why: '', by: 'button' });

test('the state machine, one row at a time', () => {
  const rows = [
    ['idle', { type: 'start', by: 'key' }, 'asking'],
    ['error', 'start', 'asking'],
    ['asking', { type: 'granted', now: 10 }, 'recording'],
    ['asking', { type: 'denied', why: 'no' }, 'error'],
    ['asking', 'cancel', 'idle'],
    ['recording', 'stop', 'sending'],
    ['recording', 'cancel', 'idle'],
    ['sending', 'done', 'idle'],
    ['sending', { type: 'failed', why: 'no' }, 'error'],
    ['sending', 'cancel', 'idle'],
  ];
  for (const [from, event, to] of rows) {
    assert.equal(next(at(from), event).s, to, `${from} + ${JSON.stringify(event)}`);
  }
  assert.equal(next(at('asking'), { type: 'granted', now: 10 }).t0, 10);
  assert.equal(next(at('idle'), { type: 'start', by: 'key' }).by, 'key');
  assert.equal(next(at('sending'), { type: 'failed', why: 'no' }).why, 'no');
});

test('a tick stops a recording that reached its length', () => {
  const recording = at('recording', 1000);
  assert.equal(next(recording, { type: 'tick', now: 120999 }), recording);
  assert.equal(next(recording, { type: 'tick', now: 121000 }).s, 'sending');
  assert.equal(next(recording, { type: 'tick', now: 6000, maxMs: 5000 }).s, 'sending');
});

test('an event that does not apply returns the same object', () => {
  for (const [s, event] of [
    ['idle', 'stop'],
    ['recording', 'start'],
    ['sending', 'stop'],
    ['error', 'done'],
    ['idle', 'nonsense'],
  ]) {
    const state = at(s);
    assert.equal(next(state, event), state);
  }
});

test('pickMime takes the first the browser supports', () => {
  assert.equal(
    pickMime(() => true),
    MIMES[0],
  );
  assert.equal(
    pickMime((mime) => mime === 'audio/mp4'),
    'audio/mp4',
  );
  assert.equal(
    pickMime(() => false),
    '',
  );
  assert.equal(pickMime(undefined), '');
});

test('supported says why not', () => {
  const all = { secure: true, getUserMedia() {}, MediaRecorder: class {}, configured: true };
  assert.deepEqual(supported(all), { ok: true, why: null });
  assert.equal(supported({ ...all, configured: false }).why, 'Voice input is off');
  assert.match(supported({ ...all, secure: false }).why, /only on HTTPS or on localhost/);
  assert.equal(
    supported({ ...all, MediaRecorder: undefined }).why,
    'This browser cannot record audio',
  );
});

test('spaced adds what the place needs', () => {
  assert.equal(spaced('', 0, 0, ' hello '), 'hello');
  assert.equal(spaced('Please', 6, 6, 'run'), ' run');
  assert.equal(spaced('Please ', 7, 7, 'run'), 'run');
  assert.equal(spaced('a b', 1, 1, 'x'), ' x');
  assert.equal(spaced('ab', 1, 1, 'x'), ' x ');
  assert.equal(spaced('(', 1, 1, 'x'), 'x');
  assert.equal(spaced('see .', 4, 4, 'this'), 'this');
  assert.equal(spaced('a', 1, 1, '  '), '');
});

test('insertText: at the start, the middle, over a selection, before punctuation, empty', () => {
  assert.deepEqual(insertText('world', 0, 0, 'hello'), { value: 'hello world', caret: 6 });
  assert.deepEqual(insertText('one three', 3, 3, 'two'), { value: 'one two three', caret: 7 });
  assert.deepEqual(insertText('one XX end', 4, 6, 'two'), { value: 'one two end', caret: 7 });
  assert.deepEqual(insertText('stop!', 4, 4, 'now'), { value: 'stop now!', caret: 8 });
  assert.deepEqual(insertText('keep', 2, 3, ' '), { value: 'keep', caret: 3 });
});

test('clock', () => {
  assert.deepEqual([7000, 119999, 120000, 600000].map(clock), ['0:07', '1:59', '2:00', '10:00']);
});

test('errorText', () => {
  const table = [
    ['NotAllowedError', /Microphone blocked/],
    [{ name: 'SecurityError' }, /Microphone blocked/],
    [{ name: 'NotFoundError' }, /^No microphone found$/],
    [{ name: 'NotReadableError' }, /another app/],
    [{ status: 413 }, /^Recording too long$/],
    [{ status: 415 }, /^Could not decode the recording$/],
    [{ status: 422 }, /^Could not decode the recording$/],
    [{ status: 429 }, /^Transcriber busy, try again$/],
    [{ status: 502 }, /^Transcriber unavailable$/],
    [{ status: 503 }, /^Transcriber unavailable$/],
    [{ status: 504 }, /^Transcriber unavailable$/],
    [{ status: 0 }, /^Transcriber unavailable$/],
    [{ status: 404 }, /^Voice input is off$/],
    [{ status: 403 }, /^Not allowed on this device$/],
    [{ status: 500 }, /^Transcription failed$/],
    [new Error('x'), /^Transcription failed$/],
  ];
  for (const [error, text] of table) assert.match(errorText(error), text);
});

test('transcribePath', () => {
  assert.equal(
    transcribePath('audio/webm;codecs=opus', 1234.6),
    '/api/x/voice/transcribe?mime=audio%2Fwebm%3Bcodecs%3Dopus&ms=1235',
  );
  assert.equal(transcribePath('', -1, true), '/api/x/voice/preview?mime=&ms=0');
});

test('preview timing and order', () => {
  assert.equal(shouldPreview(2500, 0, false, 2500), true);
  assert.equal(shouldPreview(2499, 0, false, 2499), false);
  assert.equal(shouldPreview(9000, 0, true, 9000), false);
  assert.equal(shouldPreview(100000, 0, false, LIVE_MAX_S * 1000), false);
  assert.equal(acceptPreview(2, 1), true);
  assert.equal(acceptPreview(1, 1), false);
});

test('keyAction', () => {
  const env = { configured: true, recState: 'idle', boxHasText: true, canSubmit: true };
  assert.equal(keyAction('v', env), 'toggle');
  assert.equal(keyAction('v', { ...env, configured: false }), null);
  assert.equal(keyAction('S', env), 'send');
  assert.equal(keyAction('S', { ...env, recState: 'error' }), 'send');
  assert.equal(keyAction('S', { ...env, recState: 'recording' }), null);
  assert.equal(keyAction('S', { ...env, boxHasText: false }), null);
  assert.equal(keyAction('S', { ...env, canSubmit: false }), null);
  for (const recState of ['asking', 'recording', 'sending']) {
    assert.equal(keyAction('Escape', { ...env, recState }), 'cancel');
  }
  assert.equal(keyAction('Escape', env), null);
  assert.equal(keyAction('x', env), null);
});

test('the microphone says where the audio goes', () => {
  assert.equal(micTitle(''), 'Dictate (v)');
  assert.equal(
    micTitle('the computer that runs agentctl'),
    'Dictate (v): audio stays on the computer that runs agentctl',
  );
  assert.equal(micTitle('your own network'), 'Dictate (v): audio goes to your own network');
  assert.equal(
    micTitle('OpenAI (api.openai.com)'),
    'Dictate (v): audio goes to OpenAI (api.openai.com)',
  );
});

test('the recording line names a remote place only', () => {
  assert.equal(whereWord(''), '');
  assert.equal(whereWord('the computer that runs agentctl'), '');
  assert.equal(whereWord('your own network'), '');
  assert.equal(whereWord('OpenAI (api.openai.com)'), 'to OpenAI');
  assert.equal(whereWord('speech.example.com'), 'to speech.example.com');
});

test('a refusal of the speech service has its own sentence', () => {
  assert.equal(errorText({ status: 502, code: 'refused' }), 'The speech service refused the key');
  assert.match(errorText({ status: 402, code: 'quota' }), /allowance or credit/);
  assert.match(errorText({ status: 424, code: 'model' }), /model or voice, or the address/);
  assert.equal(errorText({ status: 502, code: 'bad_answer' }), 'Transcriber unavailable');
});

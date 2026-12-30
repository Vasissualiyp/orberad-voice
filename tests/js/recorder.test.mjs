import assert from 'node:assert/strict';
import test from 'node:test';

import { createMedia, createRig, createSdk, createTarget, settle } from './fakes.mjs';
import { clap, frames, hiss, snap, voice } from './synth.mjs';

const speech = (ms = 1000) => frames(ms, [voice(0, ms)]);
const silence = (ms = 1000) => frames(ms);

/** Start a dictation into a new target and let `audio` be heard. */
async function dictate(rig, audio = speech(), by = 'button', target = createTarget()) {
  await rig.recorder.toggle(target, by);
  await rig.media.play(audio);
  return target;
}

const stopped = (rig) => rig.media.streams.every((stream) => stream.track.stopped);

test('speech is uploaded once and inserted with spacing', async () => {
  const rig = await createRig();
  const box = { value: 'Please', start: 6, end: 6 };
  const target = await dictate(rig, speech(), 'button', createTarget('chat:a', box));
  assert.equal(rig.recorder.state(), 'recording');
  assert.equal(rig.recorder.holder(), 'chat:a');
  const result = await rig.recorder.toggle(target);
  assert.deepEqual(result, { text: 'run the tests', dropped: null, by: 'button' });
  assert.deepEqual(target.inserted, [{ text: ' run the tests', focus: true }]);
  assert.equal(target.finals[0].text, 'run the tests');
  assert.equal(rig.transport.audio.length, 1);
  assert.match(rig.transport.audio[0].path, /^\/api\/x\/voice\/transcribe\?mime=audio%2Fwebm/);
  assert.equal(await rig.transport.audio[0].blob.text(), 'chunk-1chunk-2');
  assert.equal(rig.recorder.state(), 'idle');
  assert.equal(rig.recorder.holder(), null);
  assert.ok(stopped(rig));
  assert.ok(rig.media.contexts.every((context) => context.closed));
  assert.equal(rig.media.document.count('keydown'), 0);
});

test('silence is not uploaded', async () => {
  const rig = await createRig();
  const target = await dictate(rig, silence());
  const result = await rig.recorder.toggle(target);
  assert.equal(result.dropped, 'silence');
  assert.equal(rig.transport.audio.length, 0);
  assert.equal(target.inserted.length, 0);
  assert.deepEqual(rig.sdk.toasts, [{ text: 'No speech heard', tone: 'warn' }]);
});

test('an empty transcript inserts nothing', async () => {
  const rig = await createRig();
  rig.transport.answer = async () => ({ text: '', dropped: 'silence' });
  const target = await dictate(rig);
  await rig.recorder.toggle(target);
  assert.equal(target.inserted.length, 0);
  assert.equal(rig.sdk.toasts[0].text, 'No speech recognised');
});

test('cancel uploads nothing and stops the tracks', async () => {
  const rig = await createRig();
  const target = await dictate(rig);
  const waiting = rig.recorder.finish('chat:other');
  rig.recorder.cancel(target.id);
  await settle();
  assert.equal(await waiting, null);
  assert.equal(rig.transport.audio.length, 0);
  assert.equal(rig.recorder.state(), 'idle');
  assert.ok(stopped(rig));
});

test('Escape cancels and goes no further', async () => {
  const rig = await createRig();
  await dictate(rig);
  let halted = false;
  const event = { key: 'Escape', preventDefault() {}, stopPropagation: () => (halted = true) };
  rig.media.document.fire('keydown', event);
  assert.equal(rig.recorder.state(), 'idle');
  assert.ok(halted && stopped(rig));
});

test('a recording stops itself after max_s', async () => {
  const sdk = createSdk({ state: { stt: true, max_s: 3 } });
  const rig = await createRig({ sdk });
  const target = await dictate(rig, speech(3500));
  await settle();
  assert.equal(rig.transport.audio.length, 1);
  assert.match(rig.transport.audio[0].path, /ms=3000$/);
  assert.equal(target.finals[0].dictation.by, 'auto');
  assert.equal(rig.recorder.state(), 'idle');
});

test('a second target cancels the first', async () => {
  const rig = await createRig();
  const first = await dictate(rig);
  const second = await dictate(rig, speech(), 'button', createTarget('chat:b'));
  assert.equal(rig.recorder.holder(), 'chat:b');
  assert.ok(rig.media.streams[0].track.stopped);
  await rig.recorder.toggle(second);
  assert.equal(first.inserted.length, 0);
  assert.equal(second.inserted.length, 1);
});

test('503 marks voice input offline; a success clears it', async () => {
  const rig = await createRig();
  rig.transport.answer = async () => {
    throw { status: 503, code: 'down' };
  };
  const target = await dictate(rig);
  assert.equal(await rig.recorder.toggle(target), null);
  assert.equal(rig.recorder.offline().offline, true);
  assert.equal(rig.recorder.state(), 'error');
  assert.deepEqual(rig.sdk.toasts, [{ text: 'Transcriber unavailable', tone: 'error' }]);
  rig.transport.answer = async () => ({ text: 'yes' });
  await dictate(rig, speech(), 'button', target);
  await rig.recorder.toggle(target);
  assert.equal(rig.recorder.offline().offline, false);
});

test('finish resolves after the insert, and rejects when the transcription fails', async () => {
  const rig = await createRig();
  const target = await dictate(rig);
  const result = await rig.recorder.finish(target.id);
  assert.equal(result.by, 'send');
  assert.equal(target.inserted.length, 1);
  assert.equal(await rig.recorder.finish(target.id), null);

  rig.transport.answer = async () => {
    throw { status: 429, code: 'busy' };
  };
  await dictate(rig, speech(), 'button', target);
  await assert.rejects(rig.recorder.finish(target.id), { status: 429, code: 'busy' });
});

test('a denied microphone is explained', async () => {
  const rig = await createRig();
  rig.media.refuse = 'NotAllowedError';
  await rig.recorder.toggle(createTarget());
  assert.equal(rig.recorder.state(), 'error');
  assert.match(rig.sdk.toasts[0].text, /Microphone blocked/);
});

test('an insecure page cannot record and says why', async () => {
  const rig = await createRig({ media: createMedia({ secure: false }) });
  assert.equal(rig.recorder.available(), false);
  assert.match(rig.recorder.why(), /HTTPS or on localhost/);
  await rig.recorder.toggle(createTarget());
  assert.equal(rig.media.requests.length, 0);
  await assert.rejects(rig.recorder.utterance(), { code: 'off' });
});

test('by key and on a touch device the box is not focused', async () => {
  for (const [touch, by] of [
    [false, 'key'],
    [true, 'button'],
  ]) {
    const rig = await createRig({ media: createMedia({ touch }) });
    const target = await dictate(rig, speech(), by);
    await rig.recorder.toggle(target);
    assert.equal(target.inserted[0].focus, false);
  }
});

test('the snap ends a dictation: inserted without focus, the click stripped', async () => {
  const rig = await createRig({ device: { end_snap: 'normal' } });
  rig.transport.answer = async () => ({ text: 'run the tests [click]' });
  const audio = frames(3000, [voice(0, 800), snap(1600), snap(1900)]);
  const target = await dictate(rig, audio);
  await settle();
  assert.deepEqual(target.inserted, [{ text: 'run the tests', focus: false }]);
  assert.equal(target.finals[0].dictation.by, 'gesture');
  assert.equal(rig.recorder.state(), 'idle');
  const [constraints] = rig.media.requests;
  assert.equal(constraints.audio.noiseSuppression, false);
  assert.equal(constraints.audio.autoGainControl, false);
});

test('with no ending gesture a snap ends nothing and suppression stays on', async () => {
  const rig = await createRig();
  await dictate(rig, frames(2500, [voice(0, 800), snap(1600), snap(1900)]));
  assert.equal(rig.recorder.state(), 'recording');
  assert.equal(rig.media.requests[0].audio.noiseSuppression, true);
});

test('a snap in the first second is not taken for the end', async () => {
  const rig = await createRig({ device: { end_snap: 'normal' } });
  await dictate(rig, frames(2000, [snap(200), snap(500)]));
  assert.equal(rig.recorder.state(), 'recording');
});

test('a clap-started dictation also ends with a snap, and stops when nobody speaks', async () => {
  const rig = await createRig();
  const target = await dictate(rig, speech(500), 'gesture');
  assert.deepEqual(rig.gestures.ending(), ['snap']);
  await rig.recorder.toggle(target);

  const quiet = await dictate(rig, silence(5200), 'gesture');
  assert.equal(rig.recorder.state(), 'idle');
  assert.equal(quiet.inserted.length, 0);
  assert.equal(rig.sdk.toasts.at(-1).text, 'No speech heard');
});

test('subscribers see levels, gestures and why a sound was no gesture', async () => {
  const rig = await createRig({ device: { end_snap: 'normal' } });
  const seen = [];
  rig.recorder.subscribe((state) => seen.push(state));
  await dictate(rig, frames(1500, [voice(0, 500), hiss(900, 200)]));
  assert.ok(seen.some((s) => s.state === 'recording' && s.level > 0 && s.elapsedMs > 0));
  assert.deepEqual(seen.at(-1).gestures, ['snap']);
  assert.equal(seen.at(-1).maxMs, 120000);
  assert.equal(seen[0].state, 'asking');
});

test('the preview follows the recording and pauses after 90 s', async () => {
  const sdk = createSdk({ state: { stt: true, live: true, max_s: 120 } });
  const rig = await createRig({ sdk });
  let text = null;
  rig.recorder.subscribe((state) => (text = state.preview));
  await dictate(rig, speech(3000));
  assert.match(rig.transport.audio[0].path, /^\/api\/x\/voice\/preview\?/);
  assert.equal(text, 'run the tests');
  await rig.media.clock.advance(90000);
  assert.equal(text, 'Live preview paused');
});

test('hiding the tab stops and transcribes; leaving the page cancels', async () => {
  const rig = await createRig();
  const target = await dictate(rig);
  rig.media.document.hidden = true;
  rig.media.document.fire('visibilitychange');
  await settle();
  assert.equal(target.inserted.length, 1);

  rig.media.document.hidden = false;
  await dictate(rig);
  rig.media.window.fire('pagehide');
  assert.equal(rig.recorder.state(), 'idle');
  assert.equal(rig.transport.audio.length, 1);
});

test('cancel while sending drops the answer and aborts the request', async () => {
  const rig = await createRig();
  let release;
  rig.transport.answer = () => new Promise((resolve) => (release = resolve));
  const target = await dictate(rig);
  const waiting = rig.recorder.finish(target.id);
  await settle();
  rig.recorder.cancel(target.id);
  release({ text: 'late' });
  await assert.rejects(waiting, { code: 'cancelled' });
  assert.equal(target.inserted.length, 0);
  assert.ok(rig.transport.audio[0].signal.aborted);
});

test('an utterance ends after a pause and needs no target', async () => {
  const rig = await createRig();
  const heard = rig.recorder.utterance();
  await rig.media.play(frames(2000, [voice(0, 600)]));
  assert.deepEqual(await heard, { text: 'run the tests', dropped: null });
  assert.equal(rig.recorder.state(), 'idle');
});

test('an utterance nobody speaks into is silence, and a failure rejects', async () => {
  const rig = await createRig();
  const nobody = rig.recorder.utterance({ maxWaitMs: 1000 });
  await rig.media.play(silence(1500));
  assert.deepEqual(await nobody, { text: '', dropped: 'silence' });
  assert.equal(rig.transport.audio.length, 0);

  rig.media.refuse = 'NotFoundError';
  await assert.rejects(rig.recorder.utterance(), { message: 'No microphone found' });
  assert.equal(rig.sdk.toasts.length, 0);
});

test('clap start arms only after activity, records nothing, and starts on a double clap', async () => {
  const fired = [];
  const items = [
    { id: 'x', gestures: ['double-clap'], when: () => true, on: (name) => fired.push(name) },
  ];
  const rig = await createRig({ sdk: createSdk({ items }), device: { clap_start: 'normal' } });
  rig.gestures.start();
  await rig.media.clock.advance(5000);
  assert.equal(rig.media.requests.length, 0);
  rig.media.document.fire('pointerdown');
  await rig.media.clock.advance(2000);
  assert.equal(rig.gestures.armed(), true);
  assert.equal(rig.media.recorders.length, 0);
  await rig.media.play(frames(2000, [clap(500), clap(850)]));
  assert.deepEqual(fired, ['double-clap']);
  assert.ok(rig.media.streams[0].track.stopped);
  rig.gestures.stop();
  assert.equal(rig.gestures.armed(), false);
});

test('a third clap makes it a triple clap, and nothing else fires', async () => {
  const fired = [];
  const item = (gesture) => ({
    id: gesture,
    gestures: [gesture],
    when: () => true,
    on: (name) => fired.push(name),
  });
  const items = [item('double-clap'), item('triple-clap')];
  const rig = await createRig({ sdk: createSdk({ items }), device: { clap_start: 'normal' } });
  rig.gestures.start();
  rig.media.document.fire('keydown', { key: 'a' });
  await rig.media.clock.advance(2000);
  await rig.media.play(frames(2500, [clap(500), clap(800), clap(1100)]));
  assert.deepEqual(fired, ['triple-clap']);
  rig.gestures.stop();
});

test('clap start lets go while a dictation runs, and never arms on touch', async () => {
  const items = [{ id: 'x', gestures: ['double-clap'], when: () => true, on() {} }];
  const rig = await createRig({ sdk: createSdk({ items }), device: { clap_start: 'high' } });
  rig.gestures.start();
  rig.media.document.fire('keydown', { key: 'a' });
  await rig.media.clock.advance(2000);
  await rig.recorder.toggle(createTarget());
  assert.equal(rig.gestures.armed(), false);
  rig.gestures.stop();

  const touch = createMedia({ touch: true });
  const phone = await createRig({
    media: touch,
    sdk: createSdk({ items }),
    device: { clap_start: 'high' },
  });
  phone.gestures.start();
  touch.document.fire('pointerdown');
  await touch.clock.advance(5000);
  assert.equal(touch.requests.length, 0);
  phone.gestures.stop();
});

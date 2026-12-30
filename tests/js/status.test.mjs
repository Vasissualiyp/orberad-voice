import assert from 'node:assert/strict';
import test from 'node:test';

import { createDeviceSettings } from '../../src/orberad_voice/static/services/devicesettings.js';
import { createStatus } from '../../src/orberad_voice/static/services/status.js';
import { createTransport } from '../../src/orberad_voice/static/services/transport.js';
import { openCapture } from '../../src/orberad_voice/static/services/capture.js';
import { createClock, createSdk, createStorage } from './fakes.mjs';

test('a refused state is off', async () => {
  for (const status of [403, 404]) {
    const sdk = createSdk({ state: { status } });
    const made = createStatus(sdk, null, createClock());
    const state = await made.load();
    assert.deepEqual([state.stt, state.tts, state.loaded], [false, false, true]);
  }
});

test('an unreachable server is off now and asked again later', async () => {
  const sdk = createSdk({ state: { status: 0 } });
  const made = createStatus(sdk, null, createClock());
  assert.equal((await made.load()).stt, false);
  sdk.stateAnswer = { stt: true };
  assert.equal((await made.load()).stt, true);
});

test('offline marks come from the server and pass', async () => {
  const sdk = createSdk({ state: { stt: true, tts: true, tts_down_s: 5 } });
  const clock = createClock();
  const made = createStatus(sdk, null, clock);
  let changes = 0;
  made.subscribe(() => (changes += 1));
  await made.load();
  assert.equal(made.offline('tts').offline, true);
  sdk.events.emit('x.voice.status', { stt: 'down', tts: 'up', retry_s: 30 });
  assert.deepEqual(made.offline('stt'), { offline: true, until: clock.now() + 30000 });
  assert.equal(made.offline('tts').offline, false);
  const before = changes;
  await clock.advance(30000);
  assert.equal(made.offline('stt').offline, false);
  assert.equal(changes, before + 1);
  made.markOffline('stt');
  made.markOffline('stt', 0);
  assert.equal(made.offline('stt').offline, false);
});

test('device settings: defaults, localStorage, subscribers', () => {
  const storage = createStorage();
  const settings = createDeviceSettings(createSdk(), storage);
  assert.deepEqual(settings.get(), {
    end_snap: 'off',
    end_clap: 'off',
    end_knock: 'off',
    clap_start: 'off',
    send_after_gesture: true,
  });
  let seen = null;
  settings.subscribe((values) => (seen = values));
  settings.set({ end_snap: 'high', send_after_gesture: false });
  assert.equal(seen.end_snap, 'high');
  assert.equal(JSON.parse(storage.getItem('orberad.x.voice.device')).end_snap, 'high');
  storage.setItem('orberad.x.voice.device', 'not json');
  assert.equal(settings.get().end_snap, 'off');
});

test('device settings use core.device_settings once the shell offers it', () => {
  const kept = { end_clap: 'low' };
  let provided = null;
  const sdk = createSdk();
  sdk.services.get = () => provided;
  const settings = createDeviceSettings(sdk, createStorage());
  assert.equal(settings.get().end_clap, 'off');
  let listener = null;
  provided = {
    get: () => kept,
    set: (owner, values) => Object.assign(kept, values) && listener(),
    subscribe: (owner, fn) => (listener = fn),
  };
  assert.equal(settings.get().end_clap, 'low');
  settings.set({ clap_start: 'high' });
  assert.equal(kept.clap_start, 'high');
});

test('transport goes through api.raw, which adds the CSRF header and reports refusals', async () => {
  const sdk = createSdk();
  const calls = [];
  let response = Response.json({ text: 'yes' });
  sdk.api.raw = async (...args) => {
    calls.push(args);
    if (response instanceof Response) return response;
    throw response;
  };
  const transport = createTransport(sdk);
  assert.deepEqual(await transport.postAudio('/p', 'bytes'), { text: 'yes' });
  assert.deepEqual(calls[0].slice(0, 3), ['POST', '/p', 'bytes']);
  assert.equal(calls[0][3].headers['content-type'], 'application/octet-stream');

  response = new Response('abc', { headers: { 'content-type': 'audio/mpeg' } });
  const audio = await transport.postJson('/s', { text: 'a' }, { raw: true });
  assert.deepEqual([audio.byteLength, audio.type], [3, 'audio/mpeg']);

  response = { status: 429, code: 'busy', retryAfter: 1 };
  await assert.rejects(transport.postAudio('/p', 'bytes'), { status: 429, code: 'busy' });
});

test('capture: the worklet where there is one, else a ScriptProcessor', async () => {
  const node = () => ({ connect() {}, disconnect() {} });
  const loaded = [];
  const context = {
    createMediaStreamSource: node,
    createScriptProcessor: node,
    destination: {},
    audioWorklet: { addModule: async (url) => loaded.push(url) },
  };
  class WorkletNode {
    port = {};
    connect() {}
    disconnect() {}
  }
  const frames = [];
  const options = { context, stream: {}, onFrame: (f) => frames.push(f), WorkletNode };
  assert.equal((await openCapture(options)).kind, 'worklet');
  assert.match(loaded[0], /\/static\/worklet\/frames\.js$/);
  context.audioWorklet.addModule = async () => {
    throw new Error('refused');
  };
  assert.equal((await openCapture(options)).kind, 'processor');
});

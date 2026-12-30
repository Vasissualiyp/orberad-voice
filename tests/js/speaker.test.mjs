import assert from 'node:assert/strict';
import test from 'node:test';

import { createSpeaker } from '../../src/orberad_voice/static/services/speaker.js';
import { createStatus } from '../../src/orberad_voice/static/services/status.js';
import { createMedia, createSdk, createTransport, settle } from './fakes.mjs';

async function rig(state = { stt: false, tts: true }) {
  const media = createMedia();
  const sdk = createSdk({ state });
  const transport = createTransport();
  const status = createStatus(sdk, transport, media.clock);
  await status.load();
  const speaker = createSpeaker({ transport, status, media });
  const sources = () => media.contexts[0]?.sources ?? [];
  /** End what plays now, as the browser would. */
  const finishSentence = async () => {
    sources().at(-1).onended();
    await settle();
  };
  return { media, transport, status, speaker, sources, finishSentence };
}

test('sentences are fetched ahead and played in order', async () => {
  const { speaker, transport, sources, finishSentence, media } = await rig();
  const seen = [];
  speaker.subscribe((info) => seen.push(`${info.state} ${info.index}/${info.count}`));
  const done = speaker.speak('One. Two. Three. Four. Five.', { voice: 'calm' });
  await settle();
  assert.deepEqual(
    transport.json.map((request) => request.body),
    ['One.', 'Two.', 'Three.'].map((text) => ({ text, voice: 'calm' })),
  );
  assert.equal(speaker.state(), 'playing');
  for (let i = 0; i < 5; i += 1) await finishSentence();
  assert.equal(await done, 'done');
  assert.deepEqual(
    sources().map((source) => source.buffer.text),
    ['One.', 'Two.', 'Three.', 'Four.', 'Five.'],
  );
  assert.equal(media.contexts.length, 1);
  assert.equal(speaker.state(), 'idle');
  assert.equal(seen.at(-1), 'idle 0/0');
});

test('a server that is down stops playback and is marked offline', async () => {
  const { speaker, transport, status } = await rig();
  transport.speech = async () => {
    throw { status: 503 };
  };
  assert.equal(await speaker.speak('One. Two.'), 'down');
  assert.equal(status.offline('tts').offline, true);
  assert.equal(speaker.offline().offline, true);
  const before = transport.json.length;
  assert.equal(await speaker.speak('Three.'), 'down');
  assert.equal(transport.json.length, before);
});

test('stop aborts the fetches and stops the sound', async () => {
  const { speaker, transport, sources } = await rig();
  const done = speaker.speak(['One.', 'Two.']);
  await settle();
  speaker.stop();
  assert.equal(await done, 'stopped');
  assert.ok(transport.json[0].signal.aborted);
  assert.ok(sources()[0].stopped);
  assert.equal(speaker.state(), 'idle');
});

test('a new call replaces the old one', async () => {
  const { speaker, finishSentence } = await rig();
  const first = speaker.speak('Old.');
  await settle();
  const second = speaker.speak('New.');
  assert.equal(await first, 'stopped');
  await settle();
  await finishSentence();
  assert.equal(await second, 'done');
});

test('a sentence that times out is skipped; a busy server is asked once more', async () => {
  const { speaker, transport, sources, finishSentence, media } = await rig();
  let busy = 0;
  transport.speech = async ({ text }) => {
    if (text === 'One.') throw { status: 504 };
    if (text === 'Two.' && (busy += 1) === 1) throw { status: 429, retryAfter: 1 };
    return new TextEncoder().encode(text).buffer;
  };
  const done = speaker.speak('One. Two.');
  await settle();
  assert.equal(sources().length, 0);
  await media.clock.advance(1000);
  await finishSentence();
  assert.equal(await done, 'done');
  assert.equal(busy, 2);
});

test('off and nothing to say', async () => {
  const off = await rig({ tts: false });
  assert.equal(off.speaker.available(), false);
  assert.equal(await off.speaker.speak('One.'), 'off');
  const on = await rig();
  assert.equal(await on.speaker.speak('```\ncode\n```'), 'done');
  on.transport.speech = async () => {
    throw { status: 404 };
  };
  assert.equal(await on.speaker.speak('One.'), 'off');
});

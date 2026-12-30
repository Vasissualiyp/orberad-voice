import assert from 'node:assert/strict';
import test from 'node:test';

import { createDeviceSettings } from '../../src/orberad_voice/static/services/devicesettings.js';
import {
  createMedia,
  createRig,
  createSdk,
  createStorage,
  createTarget,
  settle,
} from './fakes.mjs';
import { clap, frames, snap, voice } from './synth.mjs';

/** Media that also notes vibrations and tones, and in which order things happened. */
function noisyMedia() {
  const media = createMedia();
  media.felt = [];
  media.order = [];
  media.vibrate = (ms) => media.felt.push(ms);
  const Base = media.AudioContext;
  media.AudioContext = class extends Base {
    currentTime = 0;
    createOscillator() {
      return {
        frequency: {},
        connect() {},
        start: () => media.order.push('tone'),
        stop() {},
      };
    }
    createGain() {
      return { gain: {}, connect() {} };
    }
  };
  return media;
}

const hintsOf = (rig) => {
  const seen = [];
  rig.recorder.subscribe((state) => state.hint && seen.push(state.hint));
  return seen;
};

test('the first hit of an ending gesture says so and buzzes; the second too', async () => {
  const media = noisyMedia();
  const rig = await createRig({ media, device: { end_snap: 'normal' } });
  const seen = hintsOf(rig);
  rig.recorder.toggle(createTarget(), 'button');
  await settle();
  await media.play(frames(2500, [voice(0, 800), snap(1600)]));
  assert.equal(seen.at(-1), 'Snap heard: snap again');
  assert.deepEqual(media.felt, [25]);
  await media.play(frames(1000, [snap(100), snap(400)]));
  await settle();
  assert.ok(seen.includes('Snap heard'));
});

test('clap start on and end_clap never chosen: a double clap also ends; "off" turns it off', () => {
  const settings = createDeviceSettings(createSdk(), createStorage());
  settings.set({ clap_start: 'normal' });
  assert.equal(settings.get().end_clap, 'normal');
  settings.set({ end_clap: 'off' });
  assert.equal(settings.get().end_clap, 'off');
  const off = createDeviceSettings(createSdk(), createStorage());
  assert.notEqual(off.get().end_clap, 'normal');
});

test('the first clap of a clap start says so; the second sounds a tone, then records', async () => {
  const fired = [];
  const media = noisyMedia();
  const items = [
    {
      id: 'x',
      gestures: ['double-clap'],
      when: () => true,
      on: () => media.order.push('start'),
    },
  ];
  const rig = await createRig({
    media,
    sdk: createSdk({ items }),
    device: { clap_start: 'normal' },
  });
  rig.gestures.heard((text) => text && fired.push(text));
  rig.gestures.start();
  media.document.fire('pointerdown');
  await media.clock.advance(2000);
  await media.play(frames(700, [clap(300)]));
  assert.deepEqual(fired, ['Clap heard: clap again']);
  assert.deepEqual(media.order, []);
  await media.play(frames(1500, [clap(100), clap(450)]));
  await media.clock.advance(500);
  assert.deepEqual(media.order, ['tone', 'start']);
  assert.ok(fired.includes('Clap heard: starting the microphone…'));
  rig.gestures.stop();
});

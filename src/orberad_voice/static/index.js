// Voice: the entry module. It builds the services from the browser's own objects, offers them to
// other plugins and puts the microphone into the chat.

import * as matcher from './logic/matcher.js';
import { createDeviceSettings } from './services/devicesettings.js';
import { createGestures } from './services/gestures.js';
import { createRecorder } from './services/recorder.js';
import { createSpeaker } from './services/speaker.js';
import { createStatus } from './services/status.js';
import { createTransport } from './services/transport.js';
import { contributeCommands } from './ui/keys.js';
import { mountMic } from './ui/mic.js';
import { contributeSlots } from './ui/slots.js';

/** A device whose only pointer is a finger: no keys, and a focused box opens the keyboard. */
export function touchOnly() {
  return (
    window.matchMedia('(any-pointer: coarse)').matches &&
    !window.matchMedia('(any-pointer: fine)').matches
  );
}

/** What the recorder, the gestures and the speaker use of the browser. */
function browserMedia() {
  const devices = navigator.mediaDevices;
  return {
    isSecureContext: window.isSecureContext,
    getUserMedia: devices?.getUserMedia ? (c) => devices.getUserMedia(c) : undefined,
    MediaRecorder: window.MediaRecorder,
    AudioContext: window.AudioContext ?? window.webkitAudioContext,
    now: () => performance.now(),
    setTimeout: (fn, ms) => window.setTimeout(fn, ms),
    clearTimeout: (id) => window.clearTimeout(id),
    document,
    touchOnly,
    vibrate: (ms) => navigator.vibrate?.(ms),
  };
}

export function register(sdk) {
  const transport = createTransport(sdk);
  const status = createStatus(sdk, transport);
  const settings = createDeviceSettings(sdk);
  const media = browserMedia();
  const gestures = createGestures({ sdk, settings, media });
  const recorder = createRecorder({ sdk, status, transport, settings, media, gestures });
  const speaker = createSpeaker({ transport, status, media });
  const deps = { sdk, status, settings, media, gestures, recorder };

  sdk.services.provide(
    'voice.recorder',
    {
      ...recorder,
      mount: (host, target, opts = {}) => mountMic(host, target, { ...deps, ...opts }),
    },
    '1.0.0',
  );
  sdk.services.provide('voice.speaker', speaker, '1.0.0');
  sdk.services.provide('voice.matcher', { ...matcher }, '1.0.0');

  sdk.points.define('voice.gestures', {
    key: 'id',
    doc: 'Clap gestures heard while the page listens',
  });
  const chats = contributeSlots(sdk, deps);
  sdk.points.contribute('voice.gestures', {
    id: 'voice.clap-start',
    gestures: ['double-clap'],
    when: () => Boolean(status.get()?.stt) && chats.any(),
    on: () => chats.startInFocused(),
  });
  contributeCommands(sdk, { ...deps, chats });

  // nothing shows until the server says that it can transcribe; clap start waits for that too
  status.load().then(
    (state) => (state ?? status.get())?.stt && gestures.start(),
    (error) => console.warn('voice: cannot read the state', error.message),
  );
}

// Fakes of everything the services get injected: a clock, the microphone, MediaRecorder,
// AudioContext, the document, core's sdk and the transport. No real browser, no network.

import { createDeviceSettings } from '../../src/orberad_voice/static/services/devicesettings.js';
import { createGestures } from '../../src/orberad_voice/static/services/gestures.js';
import { createRecorder } from '../../src/orberad_voice/static/services/recorder.js';
import { createStatus } from '../../src/orberad_voice/static/services/status.js';
import { FRAME_MS } from './synth.mjs';

/** Let promises that are ready run to their end. */
export async function settle() {
  for (let i = 0; i < 20; i += 1) await new Promise((resolve) => setImmediate(resolve));
}

export function createClock() {
  let time = 100000;
  let ids = 0;
  const timers = new Map();
  const clock = {
    now: () => time,
    setTimeout(fn, ms) {
      ids += 1;
      timers.set(ids, { fn, at: time + ms });
      return ids;
    },
    clearTimeout(id) {
      timers.delete(id);
    },
    /** Move the clock on, running what falls due in order. */
    async advance(ms) {
      const end = time + ms;
      await settle();
      for (;;) {
        const due = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        const [id, timer] = due;
        timers.delete(id);
        time = Math.max(time, timer.at);
        timer.fn();
        await settle();
      }
      time = end;
    },
  };
  return clock;
}

function emitter() {
  const listeners = new Map();
  return {
    addEventListener(name, fn) {
      listeners.set(name, [...(listeners.get(name) ?? []), fn]);
    },
    removeEventListener(name, fn) {
      listeners.set(
        name,
        (listeners.get(name) ?? []).filter((other) => other !== fn),
      );
    },
    fire(name, event = {}) {
      for (const fn of listeners.get(name) ?? []) fn(event);
    },
    count: (name) => (listeners.get(name) ?? []).length,
  };
}

export function createMedia({ secure = true, touch = false } = {}) {
  const clock = createClock();
  const document = Object.assign(emitter(), { hidden: false });
  const window = emitter();
  const streams = [];
  const recorders = [];
  const contexts = [];
  const requests = [];

  class MediaRecorder {
    static isTypeSupported = (mime) => mime.startsWith('audio/webm');
    constructor(stream, options) {
      this.stream = stream;
      this.options = options;
      this.mimeType = options.mimeType;
      this.state = 'inactive';
      recorders.push(this);
    }
    start() {
      this.state = 'recording';
      this.ondataavailable({ data: new Blob(['chunk-1']) });
    }
    stop() {
      this.state = 'inactive';
      this.ondataavailable({ data: new Blob(['chunk-2']) });
      queueMicrotask(() => this.onstop?.());
    }
  }

  class AudioContext {
    constructor() {
      this.sampleRate = 48000;
      this.state = 'running';
      this.destination = {};
      this.nodes = [];
      this.sources = [];
      this.closed = false;
      contexts.push(this);
    }
    createMediaStreamSource() {
      return { connect() {}, disconnect() {} };
    }
    createScriptProcessor() {
      const node = { connect() {}, disconnect() {}, onaudioprocess: null };
      this.nodes.push(node);
      return node;
    }
    createBufferSource() {
      const source = { connect() {}, started: false, stopped: false, onended: null };
      source.start = () => (source.started = true);
      source.stop = () => (source.stopped = true);
      this.sources.push(source);
      return source;
    }
    async decodeAudioData(bytes) {
      return { text: new TextDecoder().decode(bytes) };
    }
    resume() {
      return Promise.resolve();
    }
    close() {
      this.closed = true;
      return Promise.resolve();
    }
  }

  const media = {
    ...clock,
    clock,
    isSecureContext: secure,
    touchOnly: () => touch,
    document,
    window,
    MediaRecorder,
    AudioContext,
    streams,
    recorders,
    contexts,
    requests,
    refuse: null, // an error name getUserMedia rejects with
    async getUserMedia(constraints) {
      requests.push(constraints);
      if (media.refuse) throw Object.assign(new Error('refused'), { name: media.refuse });
      const track = { stopped: false, stop: () => (track.stopped = true) };
      const stream = { track, getTracks: () => [track] };
      streams.push(stream);
      return stream;
    },
    /** Give frames to whoever listens, one frame time apart. */
    async play(frames) {
      await settle();
      for (const frame of frames) {
        for (const context of contexts) {
          if (context.closed) continue;
          for (const node of context.nodes) {
            node.onaudioprocess?.({ inputBuffer: { getChannelData: () => frame } });
          }
        }
        await clock.advance(FRAME_MS);
      }
    },
  };
  return media;
}

export function createSdk({ state = { stt: true, tts: true }, items = [] } = {}) {
  const toasts = [];
  const events = new Map();
  const sdk = {
    toasts,
    stateAnswer: state,
    items,
    api: {
      async get() {
        if ('status' in sdk.stateAnswer) throw sdk.stateAnswer;
        return sdk.stateAnswer;
      },
    },
    events: {
      on(name, fn) {
        events.set(name, fn);
      },
      emit: (name, data) => events.get(name)?.(data),
    },
    services: { get: () => null },
    state: { get: () => ({ session: { csrf: 'token' } }) },
    points: { items: () => sdk.items },
    ui: { toast: (text, opts) => toasts.push({ text, tone: opts?.tone }) },
  };
  return sdk;
}

export function createStorage() {
  const values = new Map();
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
  };
}

/** A transport that records what it was asked; `answer` says what the next request gets. */
export function createTransport() {
  const transport = {
    audio: [],
    json: [],
    answer: async () => ({ text: 'run the tests' }),
    speech: async (body) => new TextEncoder().encode(body.text).buffer,
    async postAudio(path, blob, { signal } = {}) {
      transport.audio.push({ path, blob, signal });
      return transport.answer(path);
    },
    async postJson(path, body, { signal } = {}) {
      transport.json.push({ path, body, signal });
      return transport.speech(body);
    },
  };
  return transport;
}

export function createTarget(id = 'chat:box1/agent', box = null) {
  const target = {
    id,
    inserted: [],
    finals: [],
    insert: (text, opts) => target.inserted.push({ text, ...opts }),
    onFinal: (text, dictation) => target.finals.push({ text, dictation }),
  };
  if (box) target.text = () => box;
  return target;
}

/** The recorder with all its real neighbours, over fake browser objects. */
export async function createRig({ media = createMedia(), sdk = createSdk(), device = {} } = {}) {
  const transport = createTransport();
  const status = createStatus(sdk, transport, media.clock);
  await status.load();
  const settings = createDeviceSettings(sdk, createStorage());
  settings.set(device);
  const gestures = createGestures({ sdk, settings, media });
  const recorder = createRecorder({ sdk, status, transport, settings, media, gestures });
  return { media, sdk, transport, status, settings, gestures, recorder };
}

// The voice.speaker service: text is split into sentences, each is fetched as audio a little
// ahead, and they are played in order through one AudioContext.

import { errorKind, next, sentences, start, toFetch } from '../logic/speak-logic.js';

const PATH = '/api/x/voice/speak';
const RETRY_MS = 1500;
const MAX_CHARS = 400;

/** A list is taken as it is, but for what the server would refuse. */
function pieces(text) {
  if (!Array.isArray(text)) return sentences(text);
  return text
    .map((item) => String(item ?? '').trim())
    .flatMap((item) => (item.length > MAX_CHARS ? sentences(item) : [item]))
    .filter(Boolean);
}

export function createSpeaker({ transport, status, media }) {
  const listeners = new Set();
  let context = null;
  let job = null;
  let generation = 0;

  function state() {
    if (!job) return 'idle';
    return job.queue?.s === 'playing' ? 'playing' : 'loading';
  }

  const offline = () => status.offline('tts');

  function emit() {
    const info = {
      state: state(),
      index: job?.queue?.i ?? 0,
      count: job?.queue?.items.length ?? 0,
      offline: offline().offline,
    };
    for (const fn of listeners) fn(info);
  }

  function audio() {
    context ??= new media.AudioContext();
    if (context.state === 'suspended') context.resume()?.catch(() => {});
    return context;
  }

  function settle(done, outcome) {
    if (job !== done) return;
    job = null;
    done.abort.abort();
    for (const timer of done.timers) media.clearTimeout(timer);
    if (done.source) {
      done.source.onended = null;
      done.source.stop();
    }
    emit();
    done.resolve(outcome);
  }

  function play(current) {
    const { queue } = current;
    const buffer = current.buffers.get(queue.i);
    if (queue.s !== 'playing' || current.source || !buffer) return;
    const player = audio();
    const source = player.createBufferSource();
    source.buffer = buffer;
    source.connect(player.destination);
    source.onended = () => {
      current.source = null;
      current.buffers.delete(queue.i);
      apply(current, { type: 'ended', i: queue.i });
    };
    current.source = source;
    source.start();
  }

  function pump(current) {
    for (const i of toFetch(current.queue)) if (!current.pending.has(i)) fetchOne(current, i);
    play(current);
  }

  function apply(current, event) {
    if (job !== current) return;
    current.queue = next(current.queue, event);
    const { s } = current.queue;
    if (s === 'down') status.markOffline('tts');
    if (s === 'done' || s === 'down' || s === 'off' || s === 'stopped') return settle(current, s);
    emit();
    pump(current);
  }

  async function fetchOne(current, i) {
    current.pending.add(i);
    const { voice, abort } = current;
    const text = current.queue.items[i].text;
    let bytes;
    try {
      const body = voice ? { text, voice } : { text };
      bytes = await transport.postJson(PATH, body, { signal: abort.signal, raw: true });
    } catch (error) {
      if (job !== current) return;
      return refused(current, i, error);
    }
    if (job !== current) return;
    status.markOffline('tts', 0);
    try {
      current.buffers.set(i, await audio().decodeAudioData(bytes));
    } catch {
      return apply(current, { type: 'failed', i, status: 504 }); // skip what cannot be played
    }
    apply(current, { type: 'loaded', i });
  }

  function refused(current, i, error) {
    // a refused key is an answer: the server is there, and the next sentence would fare no better
    const code = error?.code === 'refused' ? 403 : (error?.status ?? 0);
    const again = errorKind(code) === 'retry' && !current.queue.items[i].retried;
    if (again) {
      // it stays pending until the pause is over
      const wait = error?.retryAfter ? error.retryAfter * 1000 : RETRY_MS;
      current.timers.push(
        media.setTimeout(() => {
          current.pending.delete(i);
          if (job === current) pump(current);
        }, wait),
      );
    } else current.pending.delete(i);
    apply(current, { type: 'failed', i, status: code });
  }

  function stop() {
    if (job) settle(job, 'stopped');
  }

  /**
   * @param {string|string[]} text @param {{voice?: string}} [options]
   * @returns {Promise<'done'|'stopped'|'down'|'off'>}
   */
  async function speak(text, options = {}) {
    stop();
    const mine = (generation += 1);
    if (!status.get().loaded) await status.load();
    if (mine !== generation) return 'stopped';
    if (!status.get().tts) return 'off';
    if (offline().offline) return 'down';
    const queue = start(pieces(text), mine);
    if (queue.s === 'done') return 'done';
    return new Promise((resolve) => {
      job = {
        queue,
        resolve,
        voice: options.voice,
        abort: new AbortController(),
        pending: new Set(),
        buffers: new Map(),
        timers: [],
        source: null,
      };
      emit();
      pump(job);
    });
  }

  return {
    available: () => status.get().tts,
    offline,
    state,
    speak,
    stop() {
      generation += 1; // a speak that still waits for the server's state is over too
      stop();
    },
    /** Call inside a click or key press: iOS plays nothing without one. */
    unlock() {
      audio();
    },
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}

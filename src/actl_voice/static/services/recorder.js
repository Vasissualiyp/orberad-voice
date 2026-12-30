// The voice.recorder service without its button: one recording per page, from the microphone to
// the text in a box. Every browser object comes in through `media`, so node tests can drive it.

import {
  LEVEL_DB,
  LIVE_MAX_S,
  MAX_S,
  SPEECH_MS,
  TICK_MS,
  acceptPreview,
  errorText,
  next,
  shouldPreview,
  spaced,
  supported,
  transcribePath,
} from '../logic/recorder-logic.js';
import { speechHeard, utteranceEnd } from '../logic/levels.js';
import { CLAP_NOSPEECH_MS, stripGestureNoise } from '../logic/gestures-logic.js';
import { openSession, stopTracks } from './session.js';

const UTTERANCE_ID = 'utterance';
const UTTERANCE_SPEECH_MS = 200;
const UNREACHABLE = [0, 502, 503, 504];
// started or ended by these, the box is not given the focus: the next key stays a command
const NO_FOCUS = ['key', 'gesture'];
const IDLE = { s: 'idle', t0: 0, why: '', by: '' };

function makeJob(kind, target, by, options = {}) {
  const job = { kind, target, by, startBy: by, options, levels: [], seq: 0, shown: 0 };
  job.result = new Promise((resolve, reject) => {
    job.resolve = resolve;
    job.reject = reject;
  });
  job.result.catch(() => {}); // a failure is told by toast; not every caller waits for it
  return job;
}

/**
 * @param {{sdk: any, status: any, transport: any, settings: any, media: any, gestures: any}} deps
 *   media: {isSecureContext, getUserMedia, MediaRecorder, AudioContext, now, setTimeout,
 *   clearTimeout, document, window?, touchOnly}
 */
export function createRecorder({ sdk, status, transport, media, gestures }) {
  const listeners = new Set();
  let st = IDLE;
  let job = null;
  let view = { level: 0, elapsedMs: 0, preview: null, hint: null };

  const maxMs = () => (status.get().max_s || MAX_S) * 1000;
  const holder = () => job?.target.id ?? null;
  const limit = (of) => (of?.kind === 'utterance' ? of.options.maxMs : maxMs());
  const offline = () => status.offline('stt');

  function snapshot() {
    return {
      ...view,
      state: st.s,
      holder: holder(),
      maxMs: limit(job),
      gestures: job?.kind === 'utterance' ? [] : gestures.ending(),
      offline: offline().offline,
      label: job?.options.label ?? null,
    };
  }

  function emit() {
    if (!listeners.size) return;
    const now = snapshot();
    for (const fn of listeners) fn(now);
  }

  function dispatch(event) {
    st = next(st, event);
    emit();
  }

  function environment() {
    return supported({
      secure: media.isSecureContext,
      getUserMedia: media.getUserMedia,
      MediaRecorder: media.MediaRecorder,
      configured: status.get().stt,
    });
  }

  /** Release everything of the current job and go to the state the event leads to. */
  function end(ended, event) {
    if (job !== ended) return;
    job = null;
    media.clearTimeout(ended.timer);
    ended.abort?.abort();
    ended.previewAbort?.abort();
    ended.session?.discard();
    view = { level: 0, elapsedMs: 0, preview: null, hint: null };
    gestures.end();
    media.document.removeEventListener('keydown', ended.onKey, true);
    dispatch(event);
  }

  function settle(done, value) {
    end(done, 'done');
    done.resolve(value);
  }

  function fail(failed, error, message = errorText(error)) {
    if (job !== failed) return;
    // a refused key is an answer: the server is there
    if (UNREACHABLE.includes(error?.status) && error.code !== 'refused') status.markOffline('stt');
    if (st.s === 'recording') dispatch('stop');
    end(failed, { type: st.s === 'asking' ? 'denied' : 'failed', why: message });
    if (failed.kind === 'dictation') sdk.ui.toast(message, { tone: 'error' });
    failed.reject({ status: error?.status ?? 0, code: error?.code ?? error?.name, message });
  }

  function cancel(targetId) {
    const dropped = job;
    if (!dropped || (targetId != null && dropped.target.id !== targetId)) return;
    end(dropped, 'cancel');
    dropped.reject({ status: 0, code: 'cancelled', message: 'Dictation cancelled' });
  }

  async function begin(started) {
    if (job) cancel(holder());
    job = started;
    started.onKey = (event) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      cancel(started.target.id);
    };
    media.document.addEventListener('keydown', started.onKey, true);
    dispatch({ type: 'start', by: started.by });
    const dictation = started.kind === 'dictation';
    const clapStarted = dictation && started.startBy === 'gesture';
    // noise suppression and auto gain remove the sharp sounds a gesture is made of
    const keepSharp = clapStarted || (dictation && gestures.ending().length > 0);
    let stream;
    try {
      stream = await media.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: !keepSharp,
          autoGainControl: !keepSharp,
        },
      });
    } catch (error) {
      return fail(started, error);
    }
    if (job !== started) return stopTracks(stream);
    try {
      started.session = openSession({
        media,
        stream,
        onFrame: (frame) => dictation && job === started && gestures.frame(frame),
        onError: (error) => fail(started, { name: error?.name }),
      });
    } catch (error) {
      stopTracks(stream);
      return fail(started, { name: error?.name });
    }
    started.clapStarted = clapStarted;
    started.lastSent = media.now();
    if (dictation) {
      const { sampleRate } = started.session;
      gestures.begin({ clapStarted, target: started.target, sampleRate });
    }
    dispatch({ type: 'granted', now: media.now() });
    schedule(started);
  }

  function schedule(running) {
    running.timer = media.setTimeout(() => tick(running), TICK_MS);
  }

  function tick(running) {
    if (job !== running || st.s !== 'recording') return;
    const db = running.session.takeLevel();
    running.levels.push(db);
    const elapsed = Math.min(media.now() - st.t0, limit(running));
    view = { ...view, elapsedMs: elapsed, level: Math.min(1, Math.max(0, (db + 60) / 60)) };
    if (running.kind === 'utterance') listenForEnd(running, elapsed);
    else dictationTick(running, elapsed);
    if (job !== running || st.s !== 'recording') return;
    emit();
    schedule(running);
  }

  function listenForEnd(running, elapsed) {
    const { silenceMs, maxWaitMs, maxMs: longest } = running.options;
    const limits = { tickMs: TICK_MS, silenceMs, maxWaitMs, maxMs: longest, gateDb: LEVEL_DB };
    let verdict = utteranceEnd(running.levels, limits);
    if (running.session.deaf()) verdict = elapsed >= longest ? 'done' : null;
    if (verdict === 'nobody') settle(running, { text: '', dropped: 'silence' });
    else if (verdict === 'done') stop(running, 'auto');
  }

  function dictationTick(running, elapsed) {
    if (elapsed >= maxMs()) return stop(running, 'auto');
    const silentClap =
      running.clapStarted &&
      elapsed >= CLAP_NOSPEECH_MS &&
      !running.session.deaf() &&
      !speechHeard(running.levels);
    if (silentClap) {
      cancel(running.target.id);
      sdk.ui.toast('No speech heard', { tone: 'warn' });
      return;
    }
    preview(running, elapsed);
  }

  /** The recording so far, transcribed again for the grey text; failures are ignored. */
  function preview(running, elapsed) {
    if (!status.get().live) return;
    if (elapsed >= LIVE_MAX_S * 1000) {
      running.previewAbort?.abort();
      view.preview = 'Live preview paused';
      return;
    }
    const now = media.now();
    if (!shouldPreview(now, running.lastSent, running.inFlight, elapsed)) return;
    if (!speechHeard(running.levels)) return;
    const seq = (running.seq += 1);
    running.inFlight = true;
    running.lastSent = now;
    running.previewAbort = new AbortController();
    const { signal } = running.previewAbort;
    const path = transcribePath(running.session.mime(), elapsed, true);
    transport
      .postAudio(path, running.session.blob(), { signal })
      .then((answer) => {
        if (job !== running || st.s !== 'recording' || signal.aborted) return;
        if (!acceptPreview(seq, running.shown)) return;
        running.shown = seq;
        view.preview = answer.text || null;
        emit();
      })
      .catch(() => {})
      .finally(() => {
        running.inFlight = false;
      });
  }

  function stop(running, by) {
    running.by = by;
    running.gestured = by === 'gesture';
    const elapsed = media.now() - st.t0;
    media.clearTimeout(running.timer);
    running.previewAbort?.abort();
    // after a gesture the line still says what it heard
    const hint = by === 'gesture' ? view.hint : null;
    view = { ...view, level: 0, preview: null, hint };
    gestures.end();
    // the part of a tick that has passed counts too
    const last = running.session.takeLevel();
    if (last > -Infinity) running.levels.push(last);
    dispatch('stop');
    transcribe(running, Math.round(Math.min(elapsed, limit(running))));
  }

  async function transcribe(sent, ms) {
    const blob = await sent.session.stop();
    if (job !== sent) return;
    const need = sent.kind === 'utterance' ? UTTERANCE_SPEECH_MS : SPEECH_MS;
    if (!sent.session.deaf() && !speechHeard(sent.levels, TICK_MS, LEVEL_DB, need)) {
      if (sent.kind === 'dictation') sdk.ui.toast('No speech heard', { tone: 'warn' });
      return settle(sent, answerOf(sent, '', 'silence'));
    }
    sent.abort = new AbortController();
    let answer;
    try {
      const path = transcribePath(sent.session.mime(), ms);
      answer = await transport.postAudio(path, blob, { signal: sent.abort.signal });
      if (typeof answer?.text !== 'string') throw { status: 502, code: 'bad_answer' };
    } catch (error) {
      return fail(sent, error);
    }
    if (job !== sent) return;
    status.markOffline('stt', 0);
    deliver(sent, answer);
  }

  const answerOf = (of, text, dropped) =>
    of.kind === 'utterance' ? { text, dropped } : { text, dropped, by: of.by };

  function deliver(sent, answer) {
    const text = (sent.gestured ? stripGestureNoise(answer.text) : answer.text).trim();
    const dictation = answerOf(sent, text, text ? null : (answer.dropped ?? 'empty'));
    end(sent, 'done');
    if (sent.kind === 'dictation') {
      if (!text) sdk.ui.toast('No speech recognised', { tone: 'warn' });
      else insert(sent, text, dictation);
    }
    sent.resolve(dictation);
  }

  function insert({ target, startBy, by }, text, dictation) {
    try {
      const box = target.text?.();
      const piece = box ? spaced(box.value, box.start, box.end, text) : text;
      const focus = !media.touchOnly() && !NO_FOCUS.includes(startBy) && !NO_FOCUS.includes(by);
      target.insert(piece, { focus });
      // the second argument tells a consumer how the dictation ended
      target.onFinal?.(text, dictation);
    } catch (error) {
      console.warn('voice: the text could not be inserted', error?.message);
    }
  }

  const outcome = (of) => of.result.catch(() => null);

  function toggle(target, by = 'button') {
    if (job && job.target.id === target.id) {
      if (st.s !== 'recording') return Promise.resolve(null);
      const running = job;
      stop(running, by);
      return outcome(running);
    }
    const check = environment();
    if (!check.ok) {
      sdk.ui.toast(check.why, { tone: 'warn' });
      return Promise.resolve(null);
    }
    return begin(makeJob('dictation', target, by)).then(() => null);
  }

  function finish(targetId) {
    const current = job;
    if (!current || current.target.id !== targetId || st.s === 'asking') {
      return Promise.resolve(null);
    }
    if (st.s === 'recording') stop(current, 'send');
    else current.by = 'send'; // it is being sent now: a gesture must not send it a second time
    return current.result;
  }

  function utterance(options = {}) {
    const check = environment();
    if (!check.ok) return Promise.reject({ status: 0, code: 'off', message: check.why });
    const limits = {
      silenceMs: 900,
      maxWaitMs: 6000,
      maxMs: 10000,
      label: 'Listening',
      ...options,
    };
    const listening = makeJob('utterance', { id: UTTERANCE_ID }, 'auto', limits);
    begin(listening);
    return listening.result;
  }

  media.document.addEventListener('visibilitychange', () => {
    if (!media.document.hidden || !job) return;
    // a phone screen that locks keeps the words
    if (st.s === 'recording') stop(job, 'auto');
    else if (st.s === 'asking') cancel(holder());
  });
  const page = media.window ?? media.document.defaultView ?? media.document;
  page.addEventListener('pagehide', () => cancel(holder()));

  const recorder = {
    available: () => environment().ok,
    why: () => environment().why,
    state: () => st.s,
    holder,
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    toggle,
    finish,
    cancel,
    utterance,
    offline,
  };

  status.subscribe(emit);
  gestures.hint((hint) => {
    if (view.hint === hint) return;
    view = { ...view, hint };
    emit();
  });
  gestures.attach(recorder);
  return recorder;
}

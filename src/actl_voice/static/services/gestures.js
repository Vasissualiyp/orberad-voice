// Listening for hand gestures: the ones that end a dictation (on the recorder's frames) and the
// double clap that starts one (on a microphone stream of its own, which records nothing).
//
// The second is armed only while the device asks for it, on a pointer device, with the tab
// visible, a key or pointer used in the last ten minutes, no dictation running, and some item of
// the point voice.gestures wanting it.

import { TRIPLE_MS, createDetector, hintText, levelOf } from '../logic/gestures-logic.js';
import { errorText } from '../logic/recorder-logic.js';
import { openCapture } from './capture.js';
import { stopTracks } from './session.js';

const ARM_MS = 1000; // the first second of a recording ends nothing: the starting gesture rings on
const HINT_EVERY_MS = 1200;
const HINT_MS = 2500;
const HEARD_MS = 1200;
const AGAIN_MS = 900;
const TONE_S = 0.08;
const TONE_MS = 130; // the tone must be over before the recording starts
const IDLE_MS = 10 * 60 * 1000;
const SYNC_MS = 2000;
const DENIED_MS = 60000;
const ACTIVITY = ['keydown', 'pointerdown', 'pointermove', 'touchstart'];

export function createGestures({ sdk, settings, media }) {
  let recorder = null;
  let running = null; // the ending gestures of the dictation being recorded
  const hints = new Set();
  let hintAt = -Infinity;
  let hintTimer = null;

  let started = false;
  let listening = null; // the armed clap-start microphone
  let starting = false;
  let deniedUntil = 0;
  let lastActivity = -Infinity;
  let loop = null;
  let lastState = 'idle';
  const watchers = new Set();
  const unsubscribe = [];

  function choose(clapStarted) {
    const device = settings.get();
    const levels = {
      snap: levelOf(device.end_snap),
      clap: levelOf(device.end_clap),
      knock: levelOf(device.end_knock),
    };
    if (clapStarted && levels.snap === 'off') levels.snap = 'normal';
    return levels;
  }

  function ending() {
    const levels = running?.levels ?? choose(false);
    return Object.keys(levels).filter((kind) => levels[kind] !== 'off');
  }

  const tell = (text) => {
    for (const fn of hints) fn(text);
  };

  const buzz = (ms) => media.vibrate?.(ms);

  /** "Snap heard: snap again": said at once, whatever else the line was about to say. */
  function acknowledge(text, ms) {
    hintAt = media.now();
    tell(text);
    buzz(25);
    media.clearTimeout(hintTimer);
    hintTimer = media.setTimeout(() => tell(null), ms);
  }

  // what clap start heard: shown by the chat that would record
  const previews = new Set();
  let previewTimer = null;
  function preview(text, ms = 0) {
    media.clearTimeout(previewTimer);
    for (const fn of previews) fn(text);
    if (ms) previewTimer = media.setTimeout(() => preview(null), ms);
  }

  /** A short soft tone, for a person who looks away; silent where there is no audio output. */
  function tone(context) {
    try {
      const oscillator = context.createOscillator();
      const volume = context.createGain();
      oscillator.frequency.value = 880;
      volume.gain.value = 0.08;
      oscillator.connect(volume);
      volume.connect(context.destination);
      oscillator.start();
      oscillator.stop(context.currentTime + TONE_S);
    } catch {
      // no tone, the line says it too
    }
  }

  function showHint(why) {
    const text = hintText(why);
    if (!text || media.now() - hintAt < HINT_EVERY_MS) return;
    hintAt = media.now();
    tell(text);
    media.clearTimeout(hintTimer);
    hintTimer = media.setTimeout(() => tell(null), HINT_MS);
  }

  /** @param {{clapStarted?: boolean, target: any, sampleRate?: number}} options */
  function begin({ clapStarted = false, target, sampleRate }) {
    const levels = choose(clapStarted);
    const wanted = Object.values(levels).some((level) => level !== 'off');
    const detector = wanted ? createDetector({ sampleRate, ...levels }) : null;
    running = { levels, detector, target, since: media.now(), fired: false };
  }

  function frame(samples) {
    const now = running;
    if (!now?.detector || now.fired) return;
    const heard = now.detector.feed(samples);
    if (!heard) {
      showHint(now.detector.why());
      return;
    }
    if (recorder.holder() !== now.target.id || recorder.state() !== 'recording') return;
    const word = heard.kind[0].toUpperCase() + heard.kind.slice(1);
    if (heard.count < 2) return acknowledge(`${word} heard: ${heard.kind} again`, HEARD_MS);
    if (media.now() - now.since <= ARM_MS) return;
    acknowledge(`${word} heard`, HEARD_MS);
    now.fired = true;
    recorder.toggle(now.target, 'gesture');
  }

  function end() {
    const fired = running?.fired;
    running = null;
    hintAt = -Infinity;
    if (fired) return; // "Snap heard" stays for its moment
    media.clearTimeout(hintTimer);
    tell(null);
  }

  // --- clap start -------------------------------------------------------------------------

  function armedItems() {
    try {
      return sdk.points.items('voice.gestures').filter((item) => item.when());
    } catch (error) {
      console.warn('voice: a gesture consumer failed', error?.message);
      return [];
    }
  }

  /** What the listener should be like now; null when it should not listen. */
  function wanted() {
    if (!started) return null;
    const level = levelOf(settings.get().clap_start);
    if (level === 'off' || media.touchOnly() || media.document.hidden) return null;
    if (media.now() - lastActivity >= IDLE_MS || !recorder.available()) return null;
    if (!['idle', 'error'].includes(recorder.state())) return null;
    const items = armedItems();
    if (!items.length) return null;
    return { level, triple: items.some((item) => item.gestures.includes('triple-clap')) };
  }

  const armed = () => listening !== null;

  function changed() {
    for (const fn of watchers) fn(armed());
  }

  function release() {
    const old = listening;
    if (!old) return;
    listening = null;
    media.clearTimeout(old.pending);
    old.capture?.close();
    stopTracks(old.stream);
    old.context.close()?.catch(() => {});
    changed();
  }

  function fire(gesture) {
    const mine = listening;
    mine.fired = true;
    preview('Clap heard: starting the microphone…');
    buzz(40);
    tone(mine.context);
    media.setTimeout(() => {
      if (listening !== mine) return preview(null);
      const items = armedItems().filter((item) => item.gestures.includes(gesture));
      release(); // the recorder that may start now takes the microphone itself
      preview(null);
      for (const item of items) {
        try {
          item.on(gesture);
        } catch (error) {
          console.warn('voice: a gesture consumer failed', error?.message);
        }
      }
    }, TONE_MS);
  }

  function clapFrame(mine, samples) {
    if (listening !== mine || mine.fired || media.document.hidden) return;
    const heard = mine.detector.feed(samples);
    if (!heard) return;
    if (heard.count < 2) return preview('Clap heard: clap again', AGAIN_MS);
    media.clearTimeout(mine.pending);
    if (heard.count === 3) fire('triple-clap');
    else if (mine.triple) mine.pending = media.setTimeout(() => fire('double-clap'), TRIPLE_MS);
    else fire('double-clap');
  }

  async function listen(want) {
    starting = true;
    let stream = null;
    let context = null;
    try {
      stream = await media.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: false,
          autoGainControl: false,
        },
      });
      if (!wanted()) return stopTracks(stream);
      context = new media.AudioContext();
      context.resume?.()?.catch(() => {});
      const { sampleRate } = context;
      const detector = createDetector({ sampleRate, clap: want.level, triple: want.triple });
      const mine = { ...want, stream, context, detector, capture: null, pending: null };
      listening = mine;
      const capture = await openCapture({
        context,
        stream,
        onFrame: (samples) => clapFrame(mine, samples),
      });
      if (listening !== mine) return capture.close();
      mine.capture = capture;
      changed();
    } catch (error) {
      deniedUntil = media.now() + DENIED_MS; // no storm of permission prompts
      if (listening) release();
      else {
        if (stream) stopTracks(stream);
        context?.close()?.catch(() => {});
      }
      sdk.ui.toast(`Clap to start: ${errorText(error)}`, { tone: 'warn' });
    } finally {
      starting = false;
    }
  }

  function sync() {
    const want = wanted();
    if (listening && (want?.level !== listening.level || want.triple !== listening.triple)) {
      release();
    }
    if (want && !listening && !starting && media.now() >= deniedUntil) listen(want);
  }

  function tick() {
    sync();
    loop = media.setTimeout(tick, SYNC_MS);
  }

  const touched = () => {
    lastActivity = media.now();
  };
  const passive = { capture: true, passive: true };

  function start() {
    if (started) return;
    started = true;
    for (const name of ACTIVITY) media.document.addEventListener(name, touched, passive);
    media.document.addEventListener('visibilitychange', sync);
    unsubscribe.push(
      settings.subscribe(() => {
        deniedUntil = 0;
        sync();
      }),
      recorder.subscribe(({ state }) => {
        if (state === lastState) return;
        lastState = state;
        sync();
      }),
    );
    tick();
  }

  function stop() {
    if (!started) return;
    started = false;
    for (const name of ACTIVITY) media.document.removeEventListener(name, touched, passive);
    media.document.removeEventListener('visibilitychange', sync);
    for (const off of unsubscribe.splice(0)) off();
    media.clearTimeout(loop);
    release();
  }

  return {
    attach(made) {
      recorder = made;
    },
    start,
    stop,
    begin,
    frame,
    end,
    ending,
    /** @param {(text: string|null) => void} fn */
    hint(fn) {
      hints.add(fn);
      return () => hints.delete(fn);
    },
    /** Whether the clap-start microphone is open ("Listening for a double clap"). */
    armed,
    /** What clap start heard, for the line of the chat that would record.
     * @param {(text: string|null) => void} fn */
    heard(fn) {
      previews.add(fn);
      return () => previews.delete(fn);
    },
    /** @param {(armed: boolean) => void} fn */
    subscribe(fn) {
      watchers.add(fn);
      return () => watchers.delete(fn);
    },
  };
}

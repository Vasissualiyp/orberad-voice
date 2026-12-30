// Pure rules of dictation: which container to record, whether the browser can record at all, the
// recorder's states, spacing of inserted text, error sentences and the key bindings. No DOM.

export const MAX_S = 120;
export const LEVEL_DB = -45;
export const SPEECH_MS = 300;
export const TICK_MS = 100;
export const LIVE_MS = 2500;
export const LIVE_MAX_S = 90;
export const MIMES = [
  'audio/webm;codecs=opus',
  'audio/webm',
  'audio/ogg;codecs=opus',
  'audio/mp4;codecs=mp4a.40.2',
  'audio/mp4',
];

const INSECURE =
  'The browser allows the microphone only on HTTPS or on localhost. Open this page over HTTPS ' +
  '(see the deployment recipes: Tailscale serve or a reverse proxy) or through an SSH tunnel to ' +
  'localhost.';

/** The first container the recorder supports, else '' (the browser chooses). */
export function pickMime(isSupported) {
  return MIMES.find((mime) => typeof isSupported === 'function' && isSupported(mime)) ?? '';
}

/**
 * Whether this page can record, and if not the sentence that says why.
 * @param {{secure?: boolean, getUserMedia?: any, MediaRecorder?: any, configured?: boolean}} env
 * @returns {{ok: boolean, why: string|null}}
 */
export function supported({ secure, getUserMedia, MediaRecorder, configured } = {}) {
  if (!configured) return { ok: false, why: 'Voice input is off' };
  if (!secure) return { ok: false, why: INSECURE };
  if (!getUserMedia || !MediaRecorder)
    return { ok: false, why: 'This browser cannot record audio' };
  return { ok: true, why: null };
}

/**
 * The recorder's state machine. An event that does not apply returns the same object.
 * @param {{s: string, t0: number, why: string, by: string}} state
 * @param {string|{type: string, by?: string, now?: number, maxMs?: number, why?: string}} event
 */
export function next(state, event) {
  const e = typeof event === 'string' ? { type: event } : event;
  const to = (s, extra = {}) => ({ s, t0: 0, why: '', by: state.by ?? '', ...extra });
  switch (`${state.s}+${e.type}`) {
    case 'idle+start':
    case 'error+start':
      return to('asking', { by: e.by ?? 'button' });
    case 'asking+granted':
      return to('recording', { t0: e.now ?? 0 });
    case 'asking+denied':
    case 'sending+failed':
      return to('error', { why: e.why ?? '' });
    case 'recording+stop':
      return to('sending');
    case 'recording+tick':
      return (e.now ?? 0) - state.t0 >= (e.maxMs ?? MAX_S * 1000) ? to('sending') : state;
    case 'asking+cancel':
    case 'recording+cancel':
    case 'sending+cancel':
    case 'sending+done':
      return to('idle');
    default:
      return state;
  }
}

/** A duration as m:ss. */
export function clock(ms) {
  const seconds = Math.max(0, Math.floor((Number(ms) || 0) / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

/** `text`, trimmed, with the spaces it needs to stand where `value[start, end)` is now. */
export function spaced(value, start, end, text) {
  const body = String(text ?? '').trim();
  if (!body) return '';
  const lead = start === 0 || /[\s(]/.test(value[start - 1] ?? ' ') ? '' : ' ';
  const tail = end >= value.length || /[\s.,;:!?)]/.test(value[end]) ? '' : ' ';
  return lead + body + tail;
}

/** Replace `value[start, end)` with the spaced text; empty text changes nothing. */
export function insertText(value, start, end, text) {
  const piece = spaced(value, start, end, text);
  if (!piece) return { value, caret: end };
  return { value: value.slice(0, start) + piece + value.slice(end), caret: start + piece.length };
}

const BY_NAME = {
  NotAllowedError: "Microphone blocked: allow it in the browser's site settings",
  SecurityError: "Microphone blocked: allow it in the browser's site settings",
  NotFoundError: 'No microphone found',
  NotReadableError: 'The microphone is in use by another app',
};

const BY_STATUS = {
  0: 'Transcriber unavailable',
  403: 'Not allowed on this device',
  404: 'Voice input is off',
  413: 'Recording too long',
  415: 'Could not decode the recording',
  422: 'Could not decode the recording',
  429: 'Transcriber busy, try again',
  502: 'Transcriber unavailable',
  503: 'Transcriber unavailable',
  504: 'Transcriber unavailable',
};

// the server's words (providers.HERE and NEARBY) for an address that is not a remote host
const HERE = 'the computer that runs agentctl';
const NEARBY = 'your own network';

/** The microphone's title; `destination` is the server's word for where the audio goes. */
export function micTitle(destination) {
  if (!destination) return 'Dictate (v)';
  const stays = destination === HERE;
  return `Dictate (v): audio ${stays ? 'stays on' : 'goes to'} ${destination}`;
}

/** "to OpenAI" for the recording line when the audio leaves for a remote host, else ''. A phone
 * shows no title, so this is where it reads where its audio goes. */
export function whereWord(destination) {
  if (!destination || destination === HERE || destination === NEARBY) return '';
  return `to ${destination.split(' (')[0]}`;
}

// what the speech service said about the request itself: the HTTP status would not tell it
const BY_CODE = {
  refused: 'The speech service refused the key',
  quota: 'The allowance or credit at the speech service is used up',
  model: 'The speech service does not know this model or voice, or the address is wrong',
};

/** One sentence for a microphone DOMException (or its name) or a refused request {status, code}. */
export function errorText(err) {
  const name = typeof err === 'string' ? err : err?.name;
  return BY_NAME[name] ?? BY_CODE[err?.code] ?? BY_STATUS[err?.status] ?? 'Transcription failed';
}

export function transcribePath(mime, ms, preview = false) {
  const route = preview ? 'preview' : 'transcribe';
  const duration = Math.max(0, Math.round(Number(ms) || 0));
  return `/api/x/voice/${route}?mime=${encodeURIComponent(mime ?? '')}&ms=${duration}`;
}

export function shouldPreview(now, lastSent, inFlight, elapsedMs) {
  return !inFlight && now - lastSent >= LIVE_MS && elapsedMs < LIVE_MAX_S * 1000;
}

export function acceptPreview(seq, newestShown) {
  return seq > newestShown;
}

/**
 * What a key of the chat does: 'toggle', 'send', 'cancel' or null.
 * @param {string} key
 * @param {{configured?: boolean, recState?: string, boxHasText?: boolean, canSubmit?: boolean}} env
 */
export function keyAction(key, { configured, recState = 'idle', boxHasText, canSubmit } = {}) {
  if (key === 'v') return configured ? 'toggle' : null;
  // a failed dictation is over: it does not hold Send back
  const resting = recState === 'idle' || recState === 'error';
  if (key === 'S') return canSubmit && boxHasText && resting ? 'send' : null;
  if (key === 'Escape') return resting ? null : 'cancel';
  return null;
}

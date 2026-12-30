// Hand gestures heard by the microphone: a finger snap, a clap, a knock on the desk, each counted
// only in pairs (or threes). Pure: the detector is fed consecutive mono frames of FRAME samples
// (Float32 in [-1, 1]).
//
// A snap is a sharp, bright burst that is gone about 30 ms later. A clap is told from it by body:
// it lasts 20-80 ms, keeps energy below 1 kHz and is duller. A knock is the dull cousin: nearly
// everything below 800 Hz, gone within 100 ms. Speech, hiss, hum and typing fail at least one test.

export const FRAME = 512;
export const GAP_MIN_MS = 150;
export const GAP_MAX_MS = 700;
export const SEND_CANCEL_MS = 1500;
export const CLAP_NOSPEECH_MS = 5000;
export const TRIPLE_MS = 450;
export const LEVELS = ['off', 'low', 'normal', 'high'];

// per sensitivity: [times above the background, absolute floor]; "low" wants a louder, closer one
const THRESHOLDS = {
  snap: { low: [14, 0.03], normal: [9, 0.02], high: [6, 0.012] }, // measured on the high-pass level
  clap: { low: [14, 0.05], normal: [9, 0.035], high: [6, 0.02] },
  knock: { low: [18, 0.07], normal: [12, 0.04], high: [9, 0.025] },
};
const LOW_BAND_HZ = 800;
const REFRACTORY_MS = 100;
const START_BACKGROUND = 0.003;
const HISTORY = 16;

export function levelOf(value) {
  return LEVELS.includes(value) ? value : 'off';
}

/**
 * The figures of one frame: RMS of the first difference (high-pass), plain RMS, RMS below about
 * 800 Hz (a one-pole low-pass whose value `st.y` carries over) and peak.
 * @param {Float32Array} x @param {{y: number, a: number}} st
 */
export function frameStats(x, st = { y: 0, a: 0.1 }) {
  let high = 0;
  let all = 0;
  let low = 0;
  let pk = 0;
  let previous = 0;
  let { y } = st;
  for (const sample of x) {
    const v = sample || 0;
    const step = v - previous;
    previous = v;
    y += st.a * (v - y);
    high += step * step;
    all += v * v;
    low += y * y;
    pk = Math.max(pk, Math.abs(v));
  }
  st.y = y;
  const n = x.length || 1;
  return { hf: Math.sqrt(high / n), rms: Math.sqrt(all / n), lf: Math.sqrt(low / n), pk };
}

/** What a frame added over the one before it, so that a voice or hum underneath does not count. */
function gain(now, before) {
  const added = (a, b) => Math.sqrt(Math.max(0, a * a - b * b));
  return {
    hf: added(now.hf, before.hf),
    rms: added(now.rms, before.rms),
    lf: added(now.lf, before.lf),
  };
}

// Each judge looks at a frame `at` some frames back, so that its decay can be seen, and says
// {hit, why}: `why` names the reason a sharp sound was not this gesture.

/** Judged three frames after it started. */
function judgeSnap(hist, at, [relative, floor], background) {
  const k = hist[at];
  const threshold = Math.max(floor, relative * background);
  // a burst over two frames starts in a part-full one: only the frames before that must be quiet
  const before = Math.max(hist[at - 2]?.hf ?? 0, hist[at - 3]?.hf ?? 0);
  const g = gain(k, hist[at - 1]);
  const loud = k.hf > threshold;
  const sharp = before < 0.35 * k.hf && hist[at - 1].hf < 0.9 * k.hf;
  const bright = g.hf > 0.18 * g.rms;
  const dark = g.lf > 0.45 * g.rms;
  const short = hist[at + 3].hf < 0.4 * k.hf;
  const hit = loud && sharp && bright && short && !dark;
  let why = null;
  if (!hit && sharp && k.hf > 0.4 * threshold) {
    why = !loud ? 'quiet' : !bright || dark ? 'dull' : 'long';
  }
  return { hit, why };
}

/** A clap and a knock are both judged nine frames after they started. */
function lowSound(hist, at, [relative, floor], background) {
  const k = hist[at];
  const g = gain(k, hist[at - 1]);
  const before = Math.max(hist[at - 2].rms, hist[at - 3].rms);
  const threshold = Math.max(floor, relative * background);
  return {
    level: k.rms,
    threshold,
    loud: k.rms > threshold,
    sharp: before < 0.35 * k.rms && hist[at - 1].rms < 0.9 * k.rms,
    bright: g.hf / (g.rms || 1),
    low: g.lf / (g.rms || 1),
    lasting: hist[at + 2].rms > 0.2 * k.rms,
    gone: hist[at + 9].rms < 0.25 * k.rms,
  };
}

function judgeClap(hist, at, thresholds, background) {
  const s = lowSound(hist, at, thresholds, background);
  const body = s.bright >= 0.15 && s.bright <= 0.85;
  return { hit: s.loud && s.sharp && body && s.low >= 0.3 && s.lasting && s.gone, why: null };
}

function judgeKnock(hist, at, thresholds, background) {
  const s = lowSound(hist, at, thresholds, background);
  const dull = s.bright < 0.15;
  const low = s.low >= 0.7;
  const hit = s.loud && s.sharp && dull && low && s.gone;
  let why = null;
  if (!hit && s.sharp && s.level > 0.4 * s.threshold) {
    why = !s.loud ? 'quiet' : !dull ? 'bright' : !low ? 'high' : 'long';
  }
  return { hit, why };
}

const JUDGES = [
  { kind: 'snap', lag: 3, first: 1, judge: judgeSnap, background: 'hf' },
  { kind: 'clap', lag: 9, first: 3, judge: judgeClap, background: 'rms' },
  { kind: 'knock', lag: 9, first: 3, judge: judgeKnock, background: 'rms' },
];

/**
 * @returns {{feed(frame: Float32Array): null|{kind: 'snap'|'clap'|'knock', count: 1|2|3},
 *   why(): null|{kind: string, reason: string}, reset(): void}} feed frames in order, no gaps
 */
export function createDetector(options = {}) {
  const { sampleRate = 48000, snap = 'off', clap = 'off', knock = 'off', triple = false } = options;
  const wanted = { snap: levelOf(snap), clap: levelOf(clap), knock: levelOf(knock) };
  const frameMs = (FRAME * 1000) / sampleRate;
  const refractory = Math.ceil(REFRACTORY_MS / frameMs);
  const a = 1 - Math.exp((-2 * Math.PI * LOW_BAND_HZ) / sampleRate);
  let hist;
  let background;
  let n;
  let lastOnset;
  let pairs; // kind -> {first: ms|null, second: ms|null}
  let why;
  let filter;

  function reset() {
    hist = [];
    background = { hf: START_BACKGROUND, rms: START_BACKGROUND };
    n = 0;
    lastOnset = -Infinity;
    pairs = { snap: {}, clap: {}, knock: {} };
    why = null;
    filter = { y: 0, a };
  }

  /** Count a hit that began at frame `onset` towards a pair or a triple of its kind. */
  function accept(kind, onset) {
    lastOnset = onset;
    const at = onset * frameMs;
    const { first, second } = pairs[kind];
    if (second !== undefined && at - second <= TRIPLE_MS) {
      pairs[kind] = {};
      return { kind, count: 3 };
    }
    if (first !== undefined && at - first >= GAP_MIN_MS && at - first <= GAP_MAX_MS) {
      pairs[kind] = triple ? { second: at } : {};
      return { kind, count: 2 };
    }
    pairs[kind] = { first: at };
    return { kind, count: 1 };
  }

  /** The hints: snaps are only explained when nothing else could have been meant. */
  function note(kind, reason) {
    if (kind === 'snap' && (wanted.clap !== 'off' || wanted.knock !== 'off')) return;
    why = { kind, reason };
  }

  function feed(frame) {
    const stats = frameStats(frame, filter);
    const now = n * frameMs;
    hist.push(stats);
    n += 1;
    if (hist.length > HISTORY) hist.shift();
    let out = null;
    for (const { kind, lag, first, judge, background: band } of JUDGES) {
      const at = hist.length - 1 - lag;
      const onset = n - 1 - lag;
      if (out || wanted[kind] === 'off' || at < first || onset - lastOnset <= refractory) continue;
      const verdict = judge(hist, at, THRESHOLDS[kind][wanted[kind]], background[band]);
      if (verdict.why) note(kind, verdict.why);
      if (verdict.hit) out = accept(kind, onset);
    }
    for (const pair of Object.values(pairs)) {
      if (pair.first !== undefined && now - pair.first > GAP_MAX_MS + 150) delete pair.first;
    }
    // the background follows the room, not the gestures
    for (const band of ['hf', 'rms']) {
      if (stats[band] < 3 * background[band]) {
        background[band] = background[band] * 0.98 + stats[band] * 0.02;
      }
    }
    return out;
  }

  reset();
  return {
    feed,
    reset,
    /** Why the latest sharp sound was not the gesture; each reason is told once. */
    why() {
      const told = why;
      why = null;
      return told;
    },
  };
}

/** Recognisers write a gesture as "[click]" or "*snap*": drop short bracketed notes at the end. */
export function stripGestureNoise(text) {
  let out = String(text ?? '');
  for (let i = 0; i < 4; i += 1) {
    const shorter = out.replace(/\s*(?:\[[^\]]{0,30}\]|\([^)]{0,30}\)|\*[^*]{0,30}\*)\s*$/, '');
    if (shorter === out) break;
    out = shorter;
  }
  return out.trim();
}

const HINTS = {
  snap: {
    quiet: 'too quiet for a snap: snap closer or raise the sensitivity',
    dull: 'too dull for a snap',
    long: 'too long for a snap',
  },
  knock: {
    quiet: 'too quiet for a knock: knock harder or raise the sensitivity',
    bright: 'not a knock: too bright',
    high: 'not a knock: not enough low thump',
    long: 'not a knock: it rings too long',
  },
};

export function hintText(why) {
  return HINTS[why?.kind]?.[why.reason] ?? null;
}

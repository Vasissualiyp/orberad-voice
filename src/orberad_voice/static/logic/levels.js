// Loudness of recorded frames and what it says about speech. Pure.

/** RMS of samples in [-1, 1] as dBFS, rounded to 0.1; silence is -Infinity. */
export function rmsDb(samples) {
  let sum = 0;
  for (const v of samples) sum += v * v;
  if (!(sum > 0)) return -Infinity;
  return Math.round(10 * Math.log10(sum / samples.length) * 10) / 10;
}

/** Whether the ticks above the gate add up to `needMs`. */
export function speechHeard(levels, tickMs = 100, gateDb = -45, needMs = 300) {
  return levels.filter((db) => db > gateDb).length * tickMs >= needMs;
}

// one short word, such as a spoken letter, is shorter than a dictation has to be
const UTTERANCE_SPEECH_MS = 200;

/**
 * Whether a single utterance is over.
 * @param {number[]} levels one dBFS value per tick since the start
 * @returns {null|'done'|'nobody'} null: go on
 */
export function utteranceEnd(levels, options = {}) {
  const { tickMs = 100, silenceMs = 900, maxWaitMs = 6000, maxMs = 10000, gateDb = -45 } = options;
  const elapsed = levels.length * tickMs;
  const heard = speechHeard(levels, tickMs, gateDb, UTTERANCE_SPEECH_MS);
  if (elapsed >= maxMs) return heard ? 'done' : 'nobody';
  if (heard) {
    const lastLoud = levels.findLastIndex((db) => db > gateDb);
    return (levels.length - 1 - lastLoud) * tickMs >= silenceMs ? 'done' : null;
  }
  // somebody who has just begun is not "nobody"
  const speaking = levels.at(-1) > gateDb;
  return elapsed >= maxWaitMs && !speaking ? 'nobody' : null;
}

// Matching what was said against what was expected: spoken letter names become keys, and a
// sentence is compared with a list of phrases. Pure.

// the letter itself, the ways a recogniser spells its name, and its NATO word
const NAMES = {
  a: 'a ay eh alpha alfa',
  b: 'b bee be bravo',
  c: 'c see sea charlie',
  d: 'd dee delta',
  e: 'e ee echo',
  f: 'f ef eff foxtrot',
  g: 'g gee ji golf',
  h: 'h aitch hotel',
  i: 'i eye ai india',
  j: 'j jay juliet juliett',
  k: 'k kay kilo',
  l: 'l el ell lima',
  m: 'm em mike',
  n: 'n en november',
  o: 'o oh oscar',
  p: 'p pee pea papa',
  q: 'q queue cue kyu quebec',
  r: 'r are ar romeo',
  s: 's es ess sierra',
  t: 't tee tea tango',
  u: 'u you yu uniform',
  v: 'v vee victor',
  w: 'w dub whiskey whisky',
  x: 'x ex xray',
  y: 'y why wye yankee',
  z: 'z zee zed zulu',
};
const LETTERS = new Map(
  Object.entries(NAMES).flatMap(([key, words]) => words.split(' ').map((word) => [word, key])),
);
const COMMANDS = new Map([
  ['escape', 'Escape'],
  ['cancel', 'Escape'],
  ['back', 'Backspace'],
  ['undo', 'Backspace'],
]);
const FILLER = 'letter the uh um and then press pick open please'.split(' ');

/** Lower case, accents kept, punctuation to spaces, whitespace collapsed. */
export function normalise(text) {
  return String(text ?? '')
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ')
    .trim();
}

/** "a-z" or "asdf-h": the letters an alphabet allows. */
function lettersOfAlphabet(alphabet) {
  const out = new Set();
  for (const [, from, to, single] of alphabet.matchAll(/(.)-(.)|(.)/g)) {
    if (single) out.add(single);
    else
      for (let c = from.charCodeAt(0); c <= to.charCodeAt(0); c += 1)
        out.add(String.fromCharCode(c));
  }
  return out;
}

/**
 * The keys an utterance names: "G" -> ['g'], "jay kay" -> ['j', 'k'], "double u" -> ['w'].
 * A sentence that merely contains "you" or "I" is no key press: any other word gives [].
 */
export function keysOf(text, { alphabet = 'a-z', max = 4, filler = FILLER } = {}) {
  const said = normalise(text)
    .replace(/\bdouble (?:u|you)\b/g, 'w')
    .replace(/\bx ray\b/g, 'x');
  const allowed = lettersOfAlphabet(alphabet);
  const skipped = new Set(filler);
  const keys = [];
  for (const word of said.split(' ').filter(Boolean)) {
    if (skipped.has(word)) continue;
    const key = COMMANDS.get(word) ?? (allowed.has(LETTERS.get(word)) ? LETTERS.get(word) : null);
    if (!key) return [];
    keys.push(key);
  }
  return keys.slice(0, max);
}

/** Whether two words differ by at most one insertion, deletion or substitution. */
function oneEdit(a, b) {
  if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0;
  while (i < a.length && a[i] === b[i]) i += 1;
  const skipA = a.length >= b.length ? 1 : 0;
  const skipB = b.length >= a.length ? 1 : 0;
  return a.slice(i + skipA) === b.slice(i + skipB);
}

const alike = (a, b) => a === b || (a.length >= 5 && b.length >= 5 && oneEdit(a, b));

function overlap(said, expected) {
  if (said === expected) return 1;
  const a = [...new Set(said.split(' '))];
  const b = [...new Set(expected.split(' '))];
  const free = [...b];
  let shared = 0;
  for (const word of a) {
    let at = free.indexOf(word);
    if (at < 0) at = free.findIndex((other) => alike(word, other));
    if (at < 0) continue;
    free.splice(at, 1);
    shared += 1;
  }
  return (2 * shared) / (a.length + b.length);
}

/**
 * The phrase that was said: {id, score} with the best score of at least `min`, else null.
 * @param {string} text @param {{id: string, say: string[]}[]} phrases
 */
export function match(text, phrases, { min = 0.8 } = {}) {
  const said = normalise(text);
  if (!said) return null;
  let best = null;
  for (const { id, say } of phrases) {
    for (const phrase of say) {
      const score = overlap(said, normalise(phrase));
      if (score >= min && score > (best?.score ?? 0)) best = { id, score };
    }
  }
  return best;
}

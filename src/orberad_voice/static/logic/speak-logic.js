// Speech playback: text into sentences, the queue of what to fetch and play, and what a failed
// request means. Pure.

export const PREFETCH = 2;
export const DOWN_MS = 60000;
const MAX_CHARS = 400; // the server refuses longer sentences

const UUID = /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi;
// commit ids and the like: digits and letters mixed, so that words and plain numbers stay
const HEX_ID = /\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,64}\b/gi;

/** What should not be read out: code blocks, addresses, ids and markdown markers. */
function readable(text) {
  return String(text ?? '')
    .replace(/```[\s\S]*?(?:```|$)/g, ' ')
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/https?:\/\/[^\s<>()]*[^\s<>().,;:!?]/g, ' ')
    .replace(UUID, ' ')
    .replace(HEX_ID, ' ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/__([^_]+)__/g, '$1')
    .replace(/\*([^*\n]+)\*/g, '$1')
    .replace(/(^|\s)_([^_\n]+)_(?=\s|[.,;:!?]|$)/g, '$1$2')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s*(?:[-*•>]|\d+[.)])\s+/gm, '')
    .replace(/\|/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Cut a sentence that is too long at the last space that fits. */
function cut(sentence) {
  const pieces = [];
  let rest = sentence;
  while (rest.length > MAX_CHARS) {
    const space = rest.lastIndexOf(' ', MAX_CHARS);
    const at = space > 0 ? space : MAX_CHARS;
    pieces.push(rest.slice(0, at).trim());
    rest = rest.slice(at).trim();
  }
  pieces.push(rest);
  return pieces;
}

export function sentences(text) {
  return readable(text)
    .split(/(?<=[.!?…])(?=\s|$)/)
    .flatMap((piece) => cut(piece.trim()))
    .filter((piece) => /[\p{L}\p{N}]/u.test(piece));
}

export function errorKind(status) {
  if (status === 504 || status === 400 || status === 413) return 'skip';
  if (status === 502 || status === 503 || status === 0) return 'down';
  if (status === 404) return 'off';
  // no key, no credit, no such voice: asking again changes nothing
  if ([401, 402, 403, 424].includes(status)) return 'stop';
  return 'retry';
}

const OVER = new Set(['done', 'down', 'off', 'stopped']);

/** The queue of a list of sentences, tagged with its generation. */
export function start(list, gen) {
  const items = list.map((text) => ({ text, st: 'new' }));
  return { gen, i: 0, items, s: items.length ? 'loading' : 'done' };
}

/** Move to the first sentence from `from` that is not skipped. */
function advance(q, items, from) {
  let i = from;
  while (items[i]?.st === 'skip') i += 1;
  if (i >= items.length) return { ...q, items, i: items.length, s: 'done' };
  if (items[i].st !== 'ready') return { ...q, items, i, s: 'loading' };
  const playing = items.with(i, { ...items[i], st: 'playing' });
  return { ...q, items: playing, i, s: 'playing' };
}

/**
 * The queue after an event: {type: 'loaded'|'ended', i} | {type: 'failed', i, status} |
 * {type: 'stop'}. Events of another generation change nothing.
 */
export function next(q, event) {
  if (event.gen !== undefined && event.gen !== q.gen) return q;
  if (OVER.has(q.s)) return q;
  if (event.type === 'stop') return { ...q, s: 'stopped' };
  const { i, type } = event;
  const item = q.items[i];
  if (!item) return q;
  const set = (change) => q.items.with(i, { ...item, ...change });
  if (type === 'loaded' && item.st === 'new') {
    const now = i === q.i && q.s === 'loading';
    return { ...q, items: set({ st: now ? 'playing' : 'ready' }), s: now ? 'playing' : q.s };
  }
  if (type === 'ended' && i === q.i) return advance(q, set({ st: 'done' }), i + 1);
  if (type !== 'failed') return q;
  let kind = errorKind(event.status);
  // one more try, then give the sentence up
  if (kind === 'retry' && !item.retried) return { ...q, items: set({ retried: true }) };
  if (kind === 'retry') kind = 'skip';
  if (kind !== 'skip') return { ...q, s: kind === 'stop' ? 'stopped' : kind };
  const items = set({ st: 'skip' });
  return i === q.i ? advance(q, items, i + 1) : { ...q, items };
}

/** The sentences to fetch now: the current one and a few ahead. */
export function toFetch(q) {
  if (OVER.has(q.s)) return [];
  const end = Math.min(q.items.length, q.i + PREFETCH + 1);
  const wanted = [];
  for (let i = q.i; i < end; i += 1) if (q.items[i].st === 'new') wanted.push(i);
  return wanted;
}

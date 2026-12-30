// What the server offers (GET /api/x/voice/state) and whether its speech servers can be reached.

const OFF = {
  v: 1,
  stt: false,
  tts: false,
  live: false,
  max_s: 120,
  max_bytes: 0,
  voices: [],
  default_voice: '',
  stt_destination: '',
};
const DEFAULT_DOWN_S = 60;

export function createStatus(sdk, transport, clock = globalThis) {
  const now = () => (clock.now ? clock.now() : Date.now());
  const listeners = new Set();
  const marks = { stt: { until: 0, timer: null }, tts: { until: 0, timer: null } };
  let state = { ...OFF, loaded: false };
  let loading = null;

  const emit = () => {
    for (const fn of listeners) fn(state);
  };

  /** Mark a server unreachable for a while; zero seconds clears the mark. */
  function markOffline(kind, seconds = DEFAULT_DOWN_S) {
    const mark = marks[kind];
    const was = mark.until > now();
    clock.clearTimeout(mark.timer);
    mark.until = seconds > 0 ? now() + seconds * 1000 : 0;
    if (seconds > 0) mark.timer = clock.setTimeout(emit, seconds * 1000);
    if (was || seconds > 0) emit();
  }

  function offline(kind) {
    const { until } = marks[kind];
    return until > now() ? { offline: true, until } : { offline: false, until: 0 };
  }

  async function fetchState() {
    try {
      const answer = await sdk.api.get('/api/x/voice/state');
      state = { ...OFF, ...answer, loaded: true };
      for (const kind of ['stt', 'tts']) {
        if (answer[`${kind}_down_s`] > 0) markOffline(kind, answer[`${kind}_down_s`]);
      }
    } catch (error) {
      state = { ...OFF, loaded: true };
      // a viewer (403) or no plugin (404) stays off; anything else is asked again later
      if (error?.status !== 403 && error?.status !== 404) {
        state.loaded = false;
        loading = null;
      }
    }
    emit();
    return state;
  }

  const load = () => (loading ??= fetchState());

  sdk.events.on('x.voice.status', (data) => {
    for (const kind of ['stt', 'tts']) {
      if (data?.[kind] === 'down') markOffline(kind, data.retry_s || DEFAULT_DOWN_S);
      else if (data?.[kind] === 'up') markOffline(kind, 0);
    }
  });
  sdk.events.on('hello', () => {
    if (!state.loaded) load();
  });

  return {
    get: () => state,
    load,
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    markOffline,
    offline,
  };
}

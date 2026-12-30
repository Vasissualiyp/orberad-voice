// The two kinds of request that core's JSON api does not cover: audio as the raw body, and audio
// as the answer. Both go through api.raw, which adds the CSRF header and reports refusals.

export function createTransport(sdk) {
  const send = (path, body, type, signal) =>
    sdk.api.raw('POST', path, body, { headers: { 'content-type': type }, signal });

  async function json(response) {
    try {
      return await response.json();
    } catch {
      throw { status: 502, code: 'bad_answer', message: 'the server sent a bad answer' };
    }
  }

  return {
    /** @returns {Promise<object>} the JSON answer; rejects with {status, code, message, retryAfter} */
    async postAudio(path, blob, { signal } = {}) {
      return json(await send(path, blob, 'application/octet-stream', signal));
    },
    /** With `raw`, the answer's bytes as an ArrayBuffer that also has `.type`. */
    async postJson(path, body, { signal, raw = false } = {}) {
      const response = await send(path, JSON.stringify(body), 'application/json', signal);
      if (!raw) return json(response);
      const bytes = await response.arrayBuffer();
      return Object.assign(bytes, { type: response.headers?.get('content-type') ?? '' });
    },
  };
}

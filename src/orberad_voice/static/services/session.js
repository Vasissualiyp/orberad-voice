// One recording: the MediaRecorder that makes the upload, the frames that are listened to, and
// the loudness of each tick.

import { openCapture } from './capture.js';
import { pickMime } from '../logic/recorder-logic.js';
import { rmsDb } from '../logic/levels.js';

const BITS_PER_SECOND = 32000;
const STOP_WAIT_MS = 500;

export function stopTracks(stream) {
  for (const track of stream.getTracks()) track.stop();
}

function newContext(media) {
  try {
    const context = new media.AudioContext();
    if (context.state === 'suspended') context.resume()?.catch(() => {});
    return context;
  } catch (error) {
    console.warn('voice: no audio context', error?.message);
    return null;
  }
}

/**
 * @param {{media: any, stream: any, onFrame: (frame: Float32Array) => void,
 *   onError: (error: any) => void}} options throws when the stream cannot be recorded
 */
export function openSession({ media, stream, onFrame, onError }) {
  const { MediaRecorder } = media;
  const mimeType = pickMime((mime) => MediaRecorder.isTypeSupported(mime));
  const options = { audioBitsPerSecond: BITS_PER_SECOND, ...(mimeType && { mimeType }) };
  const recorder = new MediaRecorder(stream, options);
  const chunks = [];
  recorder.ondataavailable = (event) => {
    if (event.data?.size) chunks.push(event.data);
  };
  recorder.onerror = (event) => onError(event.error);
  recorder.start(1000);

  const context = newContext(media);
  let capture = null;
  let closed = false;
  let frames = 0;
  let loudest = -Infinity;
  if (context) {
    const heard = (frame) => {
      if (closed) return;
      frames += 1;
      loudest = Math.max(loudest, rmsDb(frame));
      onFrame(frame);
    };
    openCapture({ context, stream, onFrame: heard }).then(
      (opened) => {
        if (closed) opened.close();
        else capture = opened;
      },
      (error) => console.warn('voice: cannot listen to the microphone', error?.message),
    );
  }

  const mime = () => recorder.mimeType || mimeType;
  const blob = () => new Blob(chunks, { type: mime() });

  /** Release the microphone; the recorder may still hand over its last chunk. */
  function release() {
    closed = true;
    stopTracks(stream);
    capture?.close();
    context?.close()?.catch(() => {});
  }

  function stopRecorder() {
    if (recorder.state === 'inactive') return Promise.resolve();
    return new Promise((resolve) => {
      const timer = media.setTimeout(resolve, STOP_WAIT_MS);
      recorder.onstop = () => {
        media.clearTimeout(timer);
        resolve();
      };
      try {
        recorder.stop();
      } catch {
        resolve();
      }
    });
  }

  return {
    sampleRate: context?.sampleRate ?? 48000,
    mime,
    blob,
    /** True when no frame ever arrived: the levels then say nothing. */
    deaf: () => frames === 0,
    /** The loudest frame since the last call, in dBFS. */
    takeLevel() {
      const level = loudest;
      loudest = -Infinity;
      return level;
    },
    /** @returns {Promise<Blob>} the whole recording */
    async stop() {
      const stopped = stopRecorder();
      release();
      await stopped;
      return blob();
    },
    discard() {
      stopRecorder();
      release();
    },
  };
}

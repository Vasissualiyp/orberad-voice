// The samples of a microphone stream as frames of 512, through an AudioWorklet, or a
// ScriptProcessor where there is no worklet. Nothing is recorded here.

const SIZE = 512;
const WORKLET = 'orberad-voice-frames';

async function worklet(context, workletUrl, onFrame, WorkletNode) {
  await context.audioWorklet.addModule(workletUrl);
  const node = new WorkletNode(context, WORKLET);
  node.port.onmessage = (event) => onFrame(event.data);
  return {
    node,
    silence() {
      node.port.onmessage = null;
    },
  };
}

function processor(context, onFrame) {
  const node = context.createScriptProcessor(SIZE, 1, 1);
  node.onaudioprocess = (event) => onFrame(new Float32Array(event.inputBuffer.getChannelData(0)));
  return {
    node,
    silence() {
      node.onaudioprocess = null;
    },
  };
}

/**
 * @param {{context: any, stream: any, workletUrl?: string, onFrame: (frame: Float32Array) => void,
 *   WorkletNode?: any}} options
 * @returns {Promise<{kind: 'worklet'|'processor', close(): void}>}
 */
export async function openCapture(options) {
  const { context, stream, onFrame, WorkletNode = globalThis.AudioWorkletNode } = options;
  const workletUrl = options.workletUrl ?? new URL('../worklet/frames.js', import.meta.url).href;
  const source = context.createMediaStreamSource(stream);
  let made = null;
  let kind = 'worklet';
  if (context.audioWorklet && WorkletNode) {
    try {
      made = await worklet(context, workletUrl, onFrame, WorkletNode);
    } catch (error) {
      console.warn('voice: no audio worklet', error?.message);
    }
  }
  if (!made) {
    made = processor(context, onFrame);
    kind = 'processor';
  }
  source.connect(made.node);
  // a node runs only while it leads somewhere; it writes silence
  made.node.connect(context.destination);
  return {
    kind,
    close() {
      made.silence();
      for (const node of [source, made.node]) {
        try {
          node.disconnect();
        } catch {
          // the context is already closed
        }
      }
    },
  };
}

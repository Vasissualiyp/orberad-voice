// Runs on the audio thread: collects the 128-sample blocks into frames of 512 and posts them to
// the page. Loaded with audioWorklet.addModule, so it imports nothing.

const SIZE = 512;

class Frames extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Float32Array(SIZE);
    this.filled = 0;
  }

  process(inputs) {
    const samples = inputs[0]?.[0];
    if (!samples) return true;
    for (const sample of samples) {
      this.frame[this.filled] = sample;
      this.filled += 1;
      if (this.filled === SIZE) {
        this.port.postMessage(this.frame, [this.frame.buffer]);
        this.frame = new Float32Array(SIZE);
        this.filled = 0;
      }
    }
    return true;
  }
}

registerProcessor('orberad-voice-frames', Frames);

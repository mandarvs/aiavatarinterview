/**
 * AudioWorkletProcessor that captures microphone audio, resamples to 16 kHz mono,
 * converts to signed 16-bit little-endian PCM, and posts ArrayBuffer chunks
 * plus RMS audio energy levels to the main thread.
 */
class Pcm16kProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.targetSampleRate = 16000;
    this.inputSampleRate =
      (options && options.processorOptions && options.processorOptions.sampleRate) ||
      sampleRate ||
      48000;
    this.ratio = this.inputSampleRate / this.targetSampleRate;
    this.buffer = [];
    // Emit ~100ms chunks (1600 samples at 16 kHz = 3200 bytes)
    this.chunkSize = 1600;
    this.resampleOffset = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0] || input[0].length === 0) {
      return true;
    }

    const channelData = input[0];
    let sumSq = 0;
    for (let i = 0; i < channelData.length; i++) {
      const s = channelData[i];
      sumSq += s * s;
    }
    const rms = Math.sqrt(sumSq / channelData.length);

    // Linear downsampling to 16 kHz
    let pos = this.resampleOffset;
    while (pos < channelData.length) {
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const s0 = channelData[idx] || 0;
      const s1 = idx + 1 < channelData.length ? channelData[idx + 1] : s0;
      const sample = s0 + (s1 - s0) * frac;
      const clamped = Math.max(-1, Math.min(1, sample));
      const int16 = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
      this.buffer.push(int16 | 0);
      pos += this.ratio;
    }
    this.resampleOffset = pos - channelData.length;

    if (this.buffer.length >= this.chunkSize) {
      const out = new Int16Array(this.buffer.length);
      for (let i = 0; i < this.buffer.length; i++) {
        out[i] = this.buffer[i];
      }
      this.buffer = [];
      this.port.postMessage(
        {
          pcm: out.buffer,
          rms,
        },
        [out.buffer]
      );
    }

    return true;
  }
}

registerProcessor('pcm-16k-processor', Pcm16kProcessor);

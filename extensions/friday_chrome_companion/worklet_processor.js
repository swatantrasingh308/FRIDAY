// Modern AudioWorkletProcessor converting Float32 frames -> 16 kHz Int16 PCM off main thread.
class FridayPcmWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this._acc = [];
    this._accLen = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0]) return true;
    const ch = input[0];
    this._acc.push(new Float32Array(ch));
    this._accLen += ch.length;

    // Emit bounded chunks (~80ms at 48kHz -> 4096 samples)
    if (this._accLen >= 4096) {
      const merged = new Float32Array(this._accLen);
      let off = 0;
      for (const b of this._acc) {
        merged.set(b, off);
        off += b.length;
      }
      this._acc = [];
      this._accLen = 0;

      const ratio = sampleRate / 16000;
      const outLen = Math.max(1, Math.floor(merged.length / ratio));
      const out = new Int16Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const s = Math.max(-1, Math.min(1, merged[Math.floor(i * ratio)] || 0));
        out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      this.port.postMessage(out.buffer, [out.buffer]);
    }
    return true;
  }
}

registerProcessor("friday-pcm-worklet", FridayPcmWorklet);

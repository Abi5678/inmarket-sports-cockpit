// Inmarket sports cockpit — mic PCM capture worklet (16 kHz, Int16 LE, RMS for barge-in).
// Captures mic audio at the AudioContext's sample rate (we set 16 kHz on creation),
// converts Float32 frames to Int16 little-endian, and posts PCM + RMS for barge-in.
class PcmRecorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this._buf = [];
    this._target = 1600; // 100ms at 16 kHz
    this._rmsSq = 0;
    this._rmsCount = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      let s = ch[i];
      this._rmsSq += s * s;
      this._rmsCount += 1;
      if (s > 1) s = 1; else if (s < -1) s = -1;
      this._buf.push(s < 0 ? s * 0x8000 : s * 0x7fff);
    }
    while (this._buf.length >= this._target) {
      const chunk = this._buf.splice(0, this._target);
      const out = new Int16Array(chunk);
      const rms = this._rmsCount ? Math.sqrt(this._rmsSq / this._rmsCount) : 0;
      this._rmsSq = 0;
      this._rmsCount = 0;
      this.port.postMessage({ pcm: out.buffer, rms }, [out.buffer]);
    }
    return true;
  }
}
registerProcessor('pcm-recorder', PcmRecorder);

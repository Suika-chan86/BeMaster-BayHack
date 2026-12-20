// No audio is sent to the speakers. Batch 32 ms at a time for the main thread.
class CoachPCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Int16Array(512);
    this.used = 0;
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    for (const sample of channel) {
      this.block[this.used++] = Math.max(-1, Math.min(1, sample)) * 32767;
      if (this.used === this.block.length) {
        this.port.postMessage(this.block, [this.block.buffer]);
        this.block = new Int16Array(512);
        this.used = 0;
      }
    }
    return true;
  }
}
registerProcessor("coach-pcm", CoachPCM);

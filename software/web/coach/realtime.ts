// Browser sends binary PCM only to BeMaster. The Python bridge authenticates with MAP.
export class Turn {
  private socket = new WebSocket(
    `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/coach/realtime`,
  );
  private sent = 0;
  private failed = false;
  private fail: () => void = () => {};
  constructor(signal: AbortSignal, onDrop: () => void) {
    this.socket.onclose = () => {
      this.failed = true;
      this.fail();
      onDrop();
    };
    signal.addEventListener("abort", () => this.close(), { once: true });
  }
  private wait(kind: string): Promise<unknown> {
    return new Promise((resolve, reject) => {
      const timer = window.setTimeout(() => this.close(), 14000);
      this.fail = () => {
        clearTimeout(timer);
        reject(new Error("MiniCPM 连接中断"));
      };
      if (this.failed) {
        this.fail();
        return;
      }
      this.socket.onmessage = (event) => {
        clearTimeout(timer);
        try {
          const response = JSON.parse(event.data);
          if (response.type !== kind) throw new Error("MiniCPM 消息异常");
          resolve(response);
        } catch (err) {
          reject(err);
        }
      };
    });
  }
  async ready() {
    await this.wait("ready");
  }
  push(samples: Int16Array, used: number, flush = false) {
    if (this.socket.readyState !== WebSocket.OPEN) return;
    while (used - this.sent >= 16000 || (flush && used > this.sent)) {
      // The fixed-size capture buffer is zero-initialized, including the last partial chunk.
      this.socket.send(samples.slice(this.sent, this.sent + 16000));
      this.sent += 16000;
    }
  }
  async result(samples: Int16Array, used: number) {
    if (this.failed || this.socket.readyState !== WebSocket.OPEN) throw new Error("MiniCPM 未连接");
    this.push(samples, used, true);
    this.socket.send("finish");
    return await this.wait("result");
  }
  close() {
    this.failed = true;
    this.fail();
    this.socket.onclose = null;
    this.socket.onmessage = null;
    this.socket.close();
  }
}

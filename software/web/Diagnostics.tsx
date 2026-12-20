import { useState } from "react";
import { z } from "zod";
import { Brand } from "./Art";

const hands = [
  { label: "左手", keys: ["LI", "LM", "LT"] },
  { label: "右手", keys: ["RI", "RM", "RT"] },
] as const;
const fingers = ["食指", "中指", "拇指"];
const frame = /* @__PURE__ */ createFrameSchema();
function createFrameSchema() {
  return z.object({
    mode: z.literal("simulation"),
    targetMs: z.number().int().nonnegative(),
    holes: z.record(
      z.enum(["LI", "LM", "LT", "RI", "RM", "RT"]),
      z.union([z.literal(0), z.literal(1)]),
    ),
  });
}

export function Diagnostics() {
  const [current, show] = useState<z.infer<typeof frame> | null>(null);
  const [running, setRunning] = useState(false);
  const [status, setStatus] = useState("等待开始");

  function run() {
    show(null);
    setRunning(true);
    setStatus("连接本地服务…");
    const socket = new WebSocket(`ws://${location.host}/ws/check`);
    let count = 0;
    socket.onmessage = ({ data }) => {
      try {
        const next = frame.parse(JSON.parse(data));
        const open = Object.entries(next.holes).filter(([, state]) => state === 0);
        const initial = count === 0 && next.targetMs === 0 && open.length === 0;
        const changed =
          count === 1 && next.targetMs === 1000 && open.length === 1 && next.holes.RI === 0;
        if (!initial && !changed) throw new Error("Unexpected test frame");
        show(next);
        setStatus(initial ? "六孔全盖" : "右手食指抬起");
        count++;
      } catch {
        socket.close(4000, "Invalid frame");
      }
    };
    socket.onclose = (event) => {
      setRunning(false);
      if (event.code !== 1000 || count !== 2) {
        setStatus("检查未通过，请确认 Python 服务已启动后重试");
      } else {
        setStatus("检查通过，只有右手食指抬起");
      }
    };
  }

  return (
    <main className="diagnostics">
      <a href="./">← 返回练习室</a>
      <header>
        <Brand />
        <span>模拟模式 · 未连接硬件</span>
      </header>
      <h1>六孔指法联调</h1>
      <p>从六孔全盖开始，第 1 秒抬起右手食指。空心表示开孔，实心表示盖孔。</p>
      <section>
        {hands.map(({ label, keys }) => (
          <article key={label}>
            <h2>{label}</h2>
            <ul>
              {keys.map((key, i) => (
                <li key={key}>
                  <i data-hole={current?.holes[key]} />
                  {fingers[i]}
                  <small>{current ? (current.holes[key] ? "盖" : "开") : "待测"}</small>
                </li>
              ))}
            </ul>
          </article>
        ))}
      </section>
      <footer>
        <button type="button" onClick={run} disabled={running}>
          {running ? "检查中…" : current ? "重新检查" : "开始检查"}
        </button>
        <output>{status}</output>
      </footer>
    </main>
  );
}

import commands from "../../bemaster/coach/commands.json";
import { fingers, shapes } from "../music";
import type { Practice } from "../usePractice";

export type Intent = keyof typeof commands | "clarify";

export function interpret(input: string): Intent {
  const text = input.trim().replace(/[，。！、？,.!?\s]/gu, "");
  for (const [intent, variants] of Object.entries(commands)) {
    if (variants.includes(text)) return intent as Intent;
  }
  return "clarify";
}

// Capture the note at the start of the question. A recognition result may arrive a bar later.
function explain(p: Practice) {
  if (p.independent) return "独立复练时不提示指法。想看示范，请手动切回跟随练习。";
  if (p.beat >= p.length) return "这首曲子已结束。先点选想了解的音符，再问我指法。";
  const { pitch, beats } = p.note;
  if (!pitch) return `这里休止 ${beats} 拍。先停吹，保持上一个音的指法。`;
  const names = ["休止", "哆", "来", "咪", "发", "嗦", "拉", "西"];
  const state = shapes[pitch];
  if (!state) return "这个音还没有对应的模拟指法。";
  const open = fingers.filter((_, i) => state[i] === "0");
  const hold = open.length ? `抬起${open.join("、")}，其余手指盖孔` : "六个孔全部盖住";
  const next = p.next?.pitch;
  let change = "最后一个音，吹满拍数再收气。";
  if (next === 0) change = "下一拍休止，停吹并保持指法。";
  else if (next === pitch) change = "下一个音指法相同，轻轻吐音再吹一次。";
  else if (next) {
    const move = fingers.flatMap((name, i) =>
      state[i] === shapes[next]?.[i] ? [] : [name + (state[i] === "1" ? "抬起" : "盖孔")],
    );
    change = `换到${names[next]}时，${move.join("、")}。`;
  }
  return `第 ${p.bar} 小节的${names[pitch]}要吹 ${beats} 拍。${hold}。${change}`;
}

function recommend(p: Practice) {
  const entries = p.history.filter(
    (e) =>
      e.song === p.song.title &&
      e.bar >= 1 &&
      e.bar <= p.song.bars.length &&
      e.result !== "播放完成",
  );
  const done = new Set<number>();
  const issues = new Map<number, { count: number; reason: string }>();
  for (const entry of entries) {
    if (entry.result === "独立完成") done.add(entry.bar);
    if (done.has(entry.bar)) continue;
    const previous = issues.get(entry.bar);
    issues.set(entry.bar, {
      count: (previous?.count ?? 0) + 1,
      reason: previous?.reason ?? entry.result,
    });
  }
  const worst = [...issues].sort((a, b) => b[1].count - a[1].count)[0];
  if (!worst) return `当前曲目没有待复练的标记。先慢练第 ${p.bar} 小节，再关掉提示试一次。`;
  const [bar, { count, reason }] = worst;
  const tips: Record<string, string> = {
    换指错误: "先不吹气，跟着指法图慢换两遍，再加上旋律。",
    节拍偏差: "打开节拍器，先数四拍，再跟着拍子吹。",
    漏孔: "先检查拇指和指腹是否盖严，再轻吹长音。",
    需要提示: "先跟着提示练一遍，再收起指法独立复练。",
  };
  return `建议复练第 ${bar} 小节。你手动标记过 ${count} 次问题，最近一次是${reason}。${tips[reason] ?? "试试分段慢练。"}`;
}

// Closed list of effects, no playback start/resume or device control.
export function applyIntent(
  intent: Intent,
  p: Practice,
  setHints: (visible: boolean) => void,
): string {
  const from = (p.bar - 1) * 4;
  const range = { from, to: from + 4 };
  switch (intent) {
    case "pause":
      p.pause();
      return "已暂停。准备好后，请手动点播放。";
    case "stop":
      p.stop();
      return p.loop ? "已停止，回到循环起点。" : "已停止，回到曲首。";
    case "slowBar":
    case "slower": {
      const bpm = Math.max(40, p.bpm - 5);
      p.changeTempo(bpm);
      if (intent === "slowBar") p.range(range);
      const speed =
        p.bpm === 40 ? "基础速度已是最低的每分钟 40 拍。" : `基础速度已降至每分钟 ${bpm} 拍。`;
      const intro = intent === "slowBar" ? `已选中第 ${p.bar} 小节循环。` : "";
      return `${intro}${speed}请手动点播放。`;
    }
    case "repeat":
      p.range(range);
      return `已设为循环第 ${p.bar} 小节。请手动点播放，先练稳这四拍。`;
    case "cancelLoop":
      if (!p.loop) return "当前没有开启循环。";
      p.range(null);
      return "已取消循环，保留当前位置。请手动点播放。";
    case "explain":
      return explain(p);
    case "show":
    case "hide":
      if (p.independent) return "独立复练时指法保持隐藏。需要提示时，请手动切回跟随练习。";
      setHints(intent === "show");
      return intent === "show" ? "指法提示已展开。" : "指法提示已收起。";
    case "review":
      return recommend(p);
    case "manual":
      return "请手动点播放来开始或恢复练习。语音不能启动设备。";
    case "ignore":
      return "已保留当前设置。";
    default:
      return "我没听清。请一次说一个指令，例如「重复本小节」。";
  }
}

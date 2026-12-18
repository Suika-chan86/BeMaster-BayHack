export const solfege = ["休", "Do", "Re", "Mi", "Fa", "Sol", "La", "Si"];
const frequencies = [0, 261.626, 293.665, 329.628, 349.228, 391.995, 440, 493.883];

// 演奏者视角，左中、左食、右食、右中、左拇、右拇。仅供模拟，待实物校准。
export const fingers = ["左手中指", "左手食指", "右手食指", "右手中指", "左手拇指", "右手拇指"];
export const shapes = [
  "111111",
  "111111",
  "110111",
  "111011",
  "110011",
  "011011",
  "010011",
  "001011",
];

export type Song = {
  id: string;
  title: string;
  source: string;
  tempo: number;
  bars: string[];
  words?: string[];
};

export const songs: [Song, ...Song[]] = [
  {
    id: "star",
    title: "小星星",
    source: "法国民谣",
    tempo: 80,
    bars: [
      "1155",
      "665-",
      "4433",
      "221-",
      "5544",
      "332-",
      "5544",
      "332-",
      "1155",
      "665-",
      "4433",
      "221-",
    ],
    words: [
      "一闪一闪",
      "亮晶晶",
      "满天都是",
      "小星星",
      "晚风轻轻",
      "吹过来",
      "摇着月亮",
      "入梦乡",
      "一闪一闪",
      "亮晶晶",
      "满天都是",
      "小星星",
    ],
  },
  {
    id: "joy",
    title: "欢乐颂",
    source: "贝多芬 · 简编",
    tempo: 96,
    bars: [
      "3345",
      "5432",
      "1123",
      "322-",
      "3345",
      "5432",
      "1123",
      "211-",
      "2231",
      "2343",
      "1234",
      "321-",
      "3345",
      "5432",
      "1123",
      "211-",
    ],
  },
  {
    id: "mary",
    title: "玛丽有只小羊羔",
    source: "美国童谣",
    tempo: 88,
    bars: ["3212", "333-", "222-", "355-", "3212", "3333", "2232", "1---"],
  },
];

export type Note = { pitch: number; start: number; beats: number; lyric?: string };

export function readScore(song: Song): Note[] {
  const notes: Note[] = [];
  for (const [bar, text] of song.bars.entries()) {
    for (const [beat, symbol] of [...text].entries()) {
      const previous = notes.at(-1);
      if (symbol === "-" && previous) previous.beats++;
      else
        notes.push({
          pitch: Number(symbol),
          start: bar * 4 + beat,
          beats: 1,
          lyric: song.words?.[bar]?.[beat],
        });
    }
  }
  return notes;
}

export function clock(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  return [Math.floor(whole / 60), whole % 60].map((n) => String(n).padStart(2, "0")).join(":");
}

export type Range = { from: number; to: number };
export type Sound = { melody: boolean; click: boolean; volume: number; countIn: boolean };

// Only the browser simulation uses this clock. One output bus per run lets pause,
// seek, tempo changes and A/B edits silence every queued sound together.
export function playScore(
  ctx: AudioContext,
  notes: Note[],
  start: number,
  last: number,
  loop: Range | null,
  bpm: number,
  options: Sound,
  onFrame: (position: number, count: number) => void,
  onEnd: () => void,
) {
  const beat = 60 / bpm;
  const end = loop?.to ?? last;
  const count = options.countIn ? 4 : 0;
  const offset = start - Math.floor(start);
  const origin = ctx.currentTime + 0.035 + count * beat;
  const output = ctx.createGain();
  output.connect(ctx.destination);
  output.gain.value = options.volume;
  let frame = 0;
  let next = -count;
  const notesAt = new Map(notes.map((n) => [n.start, n]));

  function wrap(position: number) {
    if (loop && position >= end) return loop.from + ((position - end) % (end - loop.from));
    return position;
  }
  const due = (index: number) => (index <= 0 ? index : index - offset);
  function sound(hz: number, time: number, duration: number, level: number) {
    const oscillator = ctx.createOscillator();
    const gain = ctx.createGain();
    oscillator.frequency.value = hz;
    gain.gain.setValueAtTime(0, time);
    gain.gain.linearRampToValueAtTime(level, time + Math.min(0.025, duration / 3));
    gain.gain.exponentialRampToValueAtTime(level * 0.76, time + duration * 0.73);
    gain.gain.linearRampToValueAtTime(0, time + duration);
    oscillator.connect(gain).connect(output);
    oscillator.start(time);
    oscillator.stop(time + duration);
  }
  function tick() {
    const elapsed = (ctx.currentTime - origin) / beat;
    if (!loop && start + elapsed >= end) {
      output.disconnect();
      onEnd();
      return;
    }
    // Skip missed beats after a suspended tab. Never play an accumulated burst.
    if (elapsed > 0.08) next = Math.max(next, Math.ceil(elapsed + offset - 0.08));
    while (
      origin + due(next) * beat <= ctx.currentTime + 0.14 &&
      (loop || start + due(next) < end)
    ) {
      const at = origin + due(next) * beat;
      const noteAt = next <= 0 ? start : wrap(Math.floor(start) + next);
      if (next < 0 || (options.click && Number.isInteger(noteAt)))
        sound((next < 0 ? next : noteAt) % 4 === 0 ? 1400 : 950, at, 0.055, 0.14);
      const note = next === 0 ? notes.findLast((n) => n.start <= start) : notesAt.get(noteAt);
      if (next >= 0 && note && options.melody) {
        const hz = frequencies[note.pitch];
        if (hz) {
          const duration = (Math.min(note.start + note.beats, end) - noteAt) * beat * 0.94;
          sound(hz, at, duration, 0.34);
          sound(hz * 2, at, duration, 0.036);
        }
      }
      next++;
    }
    onFrame(wrap(start + Math.max(0, elapsed)), Math.min(count, Math.max(0, Math.ceil(-elapsed))));
    frame = requestAnimationFrame(tick);
  }
  tick();
  return {
    stop() {
      cancelAnimationFrame(frame);
      output.disconnect();
    },
    update(changes: Partial<Sound>) {
      Object.assign(options, changes);
      output.gain.setTargetAtTime(options.volume, ctx.currentTime, 0.01);
    },
  };
}

import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Headphones,
  Heart,
  ListMusic,
  Music2,
  Pause,
  Play,
  Search,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Cover } from "./Art";
import { clock, playScore, readScore, type Song, songs } from "./music";
import { type OpenPractice, PracticeActions } from "./PracticeActions";
import { ThemeArt } from "./ThemeArt";
import type { Practice } from "./usePractice";

const topics = [
  { key: "入门", title: "新手第一课", hint: "从熟悉的旋律开始" },
  { key: "气息", title: "长音与气息", hint: "吹出平稳的长音" },
  { key: "换指", title: "灵活换指", hint: "练习指间的配合" },
]
  .map((topic) => ({ ...topic, count: songs.filter((song) => song.focus === topic.key).length }))
  .filter((t) => t.count);
const categories = ["全部", ...new Set(songs.map((song) => song.category))];

const scenes: Record<string, string> = { star: "night", joy: "concert", mary: "pasture" };

function useCarousel(count: number, suspended: boolean) {
  const [slide, setSlide] = useState(0);
  const [automatic, setAutomatic] = useState(
    () => !window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const [hidden, setHidden] = useState(document.hidden);
  const [hover, setHover] = useState(false);
  const [keyboard, setKeyboard] = useState(false);
  const rotating = automatic && count > 1 && !suspended && !hidden && !hover && !keyboard;
  useEffect(() => {
    const update = () => setHidden(document.hidden);
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, []);
  useEffect(() => {
    if (!rotating) return;
    const timer = window.setTimeout(() => setSlide((slide + 1) % count), 6000);
    return () => window.clearTimeout(timer);
  }, [count, rotating, slide]);
  return { slide, setSlide, automatic, setAutomatic, rotating, setHover, setKeyboard };
}

function usePreview(volume: number, modal: boolean) {
  const [active, setActive] = useState("");
  const [error, setError] = useState("");
  const audio = useRef<AudioContext | null>(null);
  const player = useRef<ReturnType<typeof playScore> | null>(null);
  const request = useRef(0);
  const stop = useCallback(() => {
    request.current++;
    player.current?.stop();
    player.current = null;
    setActive("");
  }, []);
  useEffect(() => {
    if (modal) stop();
  }, [stop, modal]);
  useEffect(() => {
    const hide = () => {
      if (document.hidden) stop();
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      stop();
      void audio.current?.close();
    };
  }, [stop]);
  async function toggle(song: Song) {
    stop();
    setError("");
    if (active === song.id) return;
    const token = request.current;
    try {
      audio.current ??= new AudioContext();
      const ctx = audio.current;
      if (ctx.state !== "running") await ctx.resume();
      if (request.current !== token) return;
      setActive(song.id);
      player.current = playScore(
        ctx,
        readScore(song),
        0,
        song.bars.length * 4,
        null,
        song.tempo,
        { melody: true, click: false, countIn: false, volume },
        () => {},
        stop,
      );
    } catch {
      stop();
      setError("无法试听，请检查浏览器的声音权限");
    }
  }
  return { active, error, toggle, stop };
}

type Props = {
  p: Practice;
  liked: string[];
  favorite: (id: string) => void;
  start: (id: string) => void;
  train: OpenPractice;
  modal: boolean;
};

export function Home({ p, liked, favorite, start, modal, train }: Props) {
  const [query, search] = useState("");
  const [filter, setFilter] = useState("全部");
  const preview = usePreview(p.sound.volume, modal);
  // Keep the last practice first and use each illustrated scene once.
  const featured = [p.song];
  for (const id of ["star", "joy", "mary", "dance"]) {
    const song = songs.find((item) => item.id === id);
    if (song && song !== p.song && featured.length < 4) featured.push(song);
  }
  const { slide, setSlide, automatic, setAutomatic, rotating, setHover, setKeyboard } = useCarousel(
    featured.length,
    !!preview.active || modal,
  );
  const track = featured[slide] ?? p.song;
  const theme = scenes[track.id] ?? "lake";
  const resume = p.song === track && p.beat > 0 && p.beat < p.length;
  const topic = topics.find((t) => t.key === filter);
  const keyword = query.trim().toLowerCase();
  const results = songs.filter(
    (s) =>
      (filter === "全部" ||
        (topic
          ? s.focus === topic.key
          : filter === "收藏"
            ? liked.includes(s.id)
            : s.category === filter)) &&
      [s.title, s.source, s.initials].some((text) => text.toLowerCase().includes(keyword)),
  );
  function choose(value: string) {
    preview.stop();
    setFilter(value);
    search("");
    if (window.innerWidth <= 850 && topics.some((t) => t.key === value))
      document.getElementById("library")?.scrollIntoView({ behavior: "smooth" });
  }
  function shift(step: number) {
    preview.stop();
    setSlide((slide + step + featured.length) % featured.length);
  }
  return (
    <main className="wrap home">
      <section
        className="feature"
        aria-label="精选曲谱"
        aria-roledescription="轮播图"
        data-theme={theme}
        onPointerEnter={(e) => {
          if (e.pointerType === "mouse") setHover(true);
        }}
        onPointerLeave={() => setHover(false)}
        onFocusCapture={(e) => setKeyboard(e.target.matches(":focus-visible"))}
        onBlurCapture={() => setKeyboard(false)}
      >
        {["night", "concert", "pasture", "lake"].map((scene) => (
          <div
            key={scene}
            className="feature-scene"
            data-scene={scene}
            data-active={theme === scene}
            aria-hidden="true"
          />
        ))}
        <div className="feature-content" aria-live={rotating ? "off" : "polite"} aria-atomic="true">
          <div className="eyebrow">
            <Sparkles size={18} />
            {resume ? "上次练到" : "精选推荐"}
          </div>
          <h1>{track.title}</h1>
          <p>
            {track.source}
            <i />
            {track.tempo} BPM
            <i />
            {resume ? `第 ${p.bar} / ` : ""}
            {track.bars.length} 小节
          </p>
          <div className="home-actions">
            <button type="button" className="begin" onClick={() => start(track.id)}>
              <Play size={17} fill="currentColor" />
              {resume ? "继续练习" : "开始练习"}
            </button>
            <button
              type="button"
              className="listen"
              title={preview.active === track.id ? "停止试听" : "试听"}
              onClick={() => preview.toggle(track)}
            >
              {preview.active === track.id ? (
                <>
                  <Square fill="currentColor" size={15} />
                  停止
                </>
              ) : (
                <>
                  <Headphones size={18} />
                  试听
                </>
              )}
            </button>
          </div>
        </div>
        {featured.length > 1 && (
          <div className="slider">
            <button
              type="button"
              className="carousel-toggle"
              title={automatic ? "暂停自动轮播" : "开启自动轮播"}
              aria-label={automatic ? "暂停自动轮播" : "开启自动轮播"}
              onClick={() => setAutomatic(!automatic)}
            >
              {automatic ? <Pause fill="currentColor" /> : <Play fill="currentColor" />}
            </button>
            <button
              type="button"
              className="step"
              aria-label="上一首推荐"
              onClick={() => shift(-1)}
            >
              <ChevronLeft />
            </button>
            {featured.map((song, i) => (
              <button
                type="button"
                key={song.id}
                aria-label={`推荐 ${song.title}`}
                aria-pressed={slide === i}
                onClick={() => shift(i - slide)}
              >
                <span />
              </button>
            ))}
            <button type="button" className="step" aria-label="下一首推荐" onClick={() => shift(1)}>
              <ChevronRight />
            </button>
          </div>
        )}
      </section>
      {preview.error && <p role="alert">{preview.error}</p>}
      <div className="home-grid">
        <section id="library" aria-label="曲谱库">
          <div className="library-head">
            <h2>
              曲谱库 <small aria-live="polite">{results.length} 首</small>
            </h2>
            <div className="find-song">
              <Search size={18} />
              <input
                type="search"
                aria-label="搜索曲谱"
                placeholder="搜索曲名、作者或拼音首字母"
                value={query}
                onChange={(e) => {
                  preview.stop();
                  search(e.target.value);
                }}
              />
            </div>
          </div>
          <div className="filters">
            {categories.map((name) => (
              <button
                type="button"
                key={name}
                aria-pressed={filter === name}
                onClick={() => choose(name)}
              >
                {name}
              </button>
            ))}
            <button
              type="button"
              aria-pressed={filter === "收藏"}
              onClick={() => choose(filter === "收藏" ? "全部" : "收藏")}
            >
              <Heart size={15} />
              收藏
            </button>
          </div>
          {topic && (
            <button type="button" className="topic-label" onClick={() => choose("全部")}>
              专题 · {topic.title}
              <X size={15} />
            </button>
          )}
          <div className="track-list" data-practice={import.meta.env.MODE !== "pages"}>
            <div className="track-row heading" aria-hidden="true">
              <span>曲目</span>
              <span>难度</span>
              <span>速度</span>
              <span>时长</span>
              <span>试听</span>
              <span>收藏</span>
              {import.meta.env.MODE !== "pages" && (
                <span className="practice-heading">右手练习</span>
              )}
            </div>
            {results.map((song) => {
              const isLiked = liked.includes(song.id);
              const active = preview.active === song.id;
              return (
                <div className="track-row" key={song.id}>
                  <button
                    type="button"
                    className="track-name"
                    onClick={() => start(song.id)}
                    title={`练习${song.title}`}
                  >
                    <Cover song={song.id} />
                    <span>
                      <strong>{song.title}</strong>
                      <small>{song.source}</small>
                    </span>
                  </button>
                  <span className={`level level-${song.level}`}>
                    <i />
                    {["", "入门", "基础", "进阶"][song.level]}
                  </span>
                  <span className="track-tempo">
                    {song.tempo} <small>BPM</small>
                  </span>
                  <span className="track-time">{clock((240 * song.bars.length) / song.tempo)}</span>
                  <button
                    type="button"
                    className="preview icon"
                    aria-pressed={active}
                    title={(active ? "停止试听" : "试听") + song.title}
                    onClick={() => preview.toggle(song)}
                  >
                    {active ? (
                      <Square size={13} fill="currentColor" />
                    ) : (
                      <Play size={14} fill="currentColor" />
                    )}
                  </button>
                  <button
                    type="button"
                    className="icon like"
                    title={(isLiked ? "取消收藏" : "收藏") + song.title}
                    aria-pressed={isLiked}
                    onClick={() => {
                      favorite(song.id);
                      if (filter === "收藏" && active) preview.stop();
                    }}
                  >
                    <Heart fill={isLiked ? "currentColor" : "none"} />
                  </button>
                  <PracticeActions song={song} open={train} />
                  <button
                    type="button"
                    className="icon enter"
                    title={`进入练习室 · ${song.title}`}
                    onClick={() => start(song.id)}
                  >
                    <ChevronRight />
                  </button>
                </div>
              );
            })}
            {!results.length && (
              <div className="empty-library">
                <ListMusic />
                <p>
                  {filter === "收藏" && !keyword
                    ? "点击曲目旁的爱心，收藏喜欢的曲子"
                    : "没有匹配的曲谱"}
                </p>
                <button type="button" onClick={() => choose("全部")}>
                  查看全部曲谱 <ArrowRight size={16} />
                </button>
              </div>
            )}
          </div>
        </section>
        {topics.length > 0 && (
          <aside className="topics">
            <h2>练习专题</h2>
            <div>
              {topics.map((t) => (
                <button
                  type="button"
                  key={t.key}
                  className="topic"
                  aria-pressed={filter === t.key}
                  onClick={() => choose(filter === t.key ? "全部" : t.key)}
                >
                  <ThemeArt theme={t.key} />
                  <span>
                    <strong>{t.title}</strong>
                    <small>{t.hint}</small>
                    <b>
                      <Music2 size={13} />
                      {t.count} 首<ArrowRight size={14} />
                    </b>
                  </span>
                </button>
              ))}
            </div>
          </aside>
        )}
      </div>
    </main>
  );
}

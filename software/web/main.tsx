import {
  AudioLines,
  BookOpen,
  ChevronDown,
  GraduationCap,
  Headphones,
  Heart,
  History,
  House,
  MessageCircle,
  Mic,
  Settings,
  Unplug,
  Wifi,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Brand, Cover } from "./Art";
import { coachLabel } from "./coach/Coach";
import { Diagnostics } from "./Diagnostics";
import { HandStrip } from "./Hand";
import { Home } from "./Home";
import { type Song, songs } from "./music";
import { Panels } from "./Panels";
import { Player } from "./Player";
import { type Display, Guide, type Panel, Score } from "./Score";
import { Training } from "./training/Training";
import { useLocal, usePractice } from "./usePractice";
import "./style.css";
import "./controls.css";
import "./diagnostics.css";
import "./home.css";
import "./coach/coach.css";
import "./training/training.css";

const query = new URLSearchParams(location.search);
const entry = import.meta.env.MODE !== "pages" ? query.get("training") : null;
const rightFirstUrl = entry === "right-first";
// A deep link can open a score for review. It cannot start a device session.
const driveSong =
  entry === "right-drive" ? songs.find((s) => s.id === query.get("song")) : undefined;

const productSite = import.meta.env.VITE_BEMASTER_SITE === "1";

function Studio() {
  const p = usePractice();
  const [panel, setPanel] = useState<Panel | "training" | null>(
    rightFirstUrl || driveSong ? "training" : null,
  );
  const [trainingSong, setTrainingSong] = useState<Song | undefined>(driveSong);
  const [trainingTab, setTrainingTab] = useState<
    "assess" | "devices" | "history" | "first" | "drive"
  >(rightFirstUrl ? "first" : driveSong ? "drive" : "assess");
  const [full, focus] = useState(false);
  const [page, setPage] = useState(location.hash);
  const practice = page === "#practice";
  const pendingSong = useRef("");
  const device = p.hand.mode === "bench" ? "右手台架" : "模拟模式";
  useEffect(() => {
    if (practice && pendingSong.current === p.song.id) {
      pendingSong.current = "";
      void p.play();
    }
  }, [practice, p]);
  useEffect(() => {
    function navigate() {
      p.pause();
      focus(false);
      setPanel(null);
      setPage(location.hash);
    }
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, [p.pause]);
  useEffect(() => {
    document.title = practice ? "BeMaster · 陶笛练习室" : "BeMaster · 六孔陶笛曲谱";
    if (page === "#library") document.getElementById("library")?.scrollIntoView();
    else window.scrollTo(0, 0);
  }, [page, practice]);
  const [display, setDisplay] = useLocal<Display>("display", {
    follow: true,
    labels: true,
    numbers: true,
    size: 1,
    hints: true,
    inline: productSite,
  });
  const [liked, like] = useLocal<string[]>("liked", []);
  const saved = liked.includes(p.song.id);
  const guideOpen = display.hints && !p.independent;
  const illustrated = guideOpen && !!display.inline;
  function startSong(id: string) {
    p.unlockAudio();
    pendingSong.current = id;
    if (practice || id !== p.song.id || p.beat >= p.length) p.selectSong(id);
    location.hash = "practice";
  }
  function favorite(id: string) {
    like((list) => (list.includes(id) ? list.filter((key) => key !== id) : [...list, id]));
  }
  function open(type: Panel) {
    if (p.hand.mode === "bench" || !["display", "sound", "settings", "coach"].includes(type))
      p.pause();
    setPanel(type);
  }
  function train(start: "assess" | "devices" | "history" | "drive" = "assess", song?: Song) {
    pendingSong.current = "";
    setTrainingSong(song);
    setTrainingTab(start);
    p.pause();
    p.hand.choose("simulation");
    setPanel("training");
  }
  function save(change: Partial<Display>) {
    if (change.inline === false && change.hints) focus(false);
    setDisplay((v) => ({ ...v, ...change }));
  }
  useEffect(() => {
    function shortcuts(e: KeyboardEvent) {
      if (!practice || panel || e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key === "Escape") {
        focus(false);
        if (p.hand.mode === "bench") p.pause();
      }
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      if (
        e.code === "Space" &&
        !(e.target instanceof HTMLButtonElement && e.target.matches(":focus-visible"))
      ) {
        e.preventDefault();
        if (!e.repeat) void p.toggle();
      }
      if (e.key === "ArrowLeft") p.move(-1);
      if (e.key === "ArrowRight") p.move(1);
    }
    window.addEventListener("keydown", shortcuts);
    return () => window.removeEventListener("keydown", shortcuts);
  });
  return (
    <div className={full ? "studio focus" : "studio"}>
      <header className="masthead">
        <div className="wrap mast-inner">
          <a
            className="logo"
            href={productSite ? "../" : "#home"}
            title={productSite ? "返回 BeMaster 官网" : "返回首页"}
          >
            <Brand />
          </a>
          <nav>
            <button
              type="button"
              aria-current={!practice && page !== "#library" ? "page" : undefined}
              onClick={() => {
                location.hash = "home";
                window.scrollTo(0, 0);
              }}
            >
              <House />
              首页
            </button>
            <button
              type="button"
              aria-current={page === "#library" ? "page" : undefined}
              onClick={() => {
                location.hash = "library";
                document.getElementById("library")?.scrollIntoView({ behavior: "smooth" });
              }}
            >
              <BookOpen />
              曲谱库
            </button>
            <button
              type="button"
              aria-current={practice ? "page" : undefined}
              onClick={() => {
                if (!practice) {
                  location.hash = "practice";
                  return;
                }
                document
                  .querySelector('.beat[aria-current="true"]')
                  ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
              }}
            >
              <AudioLines />
              练习室
            </button>
            {import.meta.env.MODE !== "pages" && (
              <button
                type="button"
                className="wifi-launch"
                aria-haspopup="dialog"
                onClick={() => train()}
              >
                <Wifi />
                Wi-Fi 训练
              </button>
            )}
            <button type="button" onClick={() => open("history")}>
              <History />
              练习记录
            </button>
          </nav>
          <div className="utilities">
            <button type="button" className="device" onClick={() => open("device")}>
              <span />
              {device}
              <ChevronDown size={14} />
            </button>
            <button
              type="button"
              className="icon"
              title="练习设置"
              onClick={() => open("settings")}
            >
              <Settings />
            </button>
          </div>
        </div>
      </header>
      {!practice ? (
        <Home
          p={p}
          liked={liked}
          favorite={favorite}
          modal={!!panel}
          start={startSong}
          train={train}
        />
      ) : (
        <main className="wrap workspace">
          <div className="song">
            <button type="button" className="art" title="切换曲谱" onClick={() => open("library")}>
              <Cover song={p.song.id} />
            </button>
            <div className="song-info">
              <div>
                <h1>{p.song.title}</h1>
                <button
                  type="button"
                  className="icon like"
                  title={saved ? "取消收藏" : "收藏曲谱"}
                  aria-pressed={saved}
                  onClick={() => favorite(p.song.id)}
                >
                  <Heart fill={saved ? "currentColor" : "none"} />
                </button>
              </div>
              <p>
                <span className="song-source" title={p.song.source}>
                  {p.song.source}
                </span>
                <i />
                六孔陶笛
                <i />
                {p.song.bars.length} 小节
              </p>
            </div>
            <button
              type="button"
              className="coach-launch"
              onClick={() => open("coach")}
              aria-label={coachLabel}
              aria-haspopup="dialog"
            >
              {import.meta.env.MODE === "pages" ? <MessageCircle size={18} /> : <Mic size={18} />}
              <span>{coachLabel}</span>
            </button>
            <div className="modes">
              <button
                type="button"
                aria-pressed={!p.independent}
                onClick={() => {
                  if (p.independent) p.mode(false);
                }}
              >
                <Headphones />
                跟随练习
              </button>
              <button
                type="button"
                aria-pressed={p.independent}
                onClick={() => {
                  if (!p.independent) p.mode(true);
                }}
              >
                <GraduationCap />
                独立复练
              </button>
            </div>
          </div>
          {full && (
            <div className="focus-title">
              <strong>{p.song.title}</strong>
              <span>
                <Unplug size={15} /> {device}
              </span>
            </div>
          )}
          <div
            className="workbench"
            data-folded={!full && !guideOpen}
            data-illustrated={illustrated}
          >
            <Score
              key={p.song.id}
              p={p}
              display={display}
              illustrated={illustrated}
              open={open}
              full={full}
              onFull={() => focus(!full)}
            />
            {!full && !illustrated && (
              <Guide
                p={p}
                visible={guideOpen}
                toggle={() => {
                  if (p.independent) p.mode(false);
                  save({ hints: !display.hints || p.independent });
                }}
              />
            )}
          </div>
          <HandStrip p={p} />
          {p.message && <p role="alert">{p.message}</p>}
          <Player p={p} open={open} />
        </main>
      )}
      {panel === "training"
        ? import.meta.env.MODE !== "pages" && (
            <Training
              p={p}
              initialTab={trainingTab === "first" ? "assess" : trainingTab}
              initialSong={trainingSong}
              initialLayout={trainingTab === "drive" ? "BM4R2" : "standard"}
              rightFirst={trainingTab === "first"}
              close={() => setPanel(null)}
            />
          )
        : panel && (
            <Panels
              train={train}
              panel={panel}
              openPractice={train}
              startSong={startSong}
              p={p}
              close={() => setPanel(null)}
              display={{ ...display, hints: guideOpen && (!full || illustrated) }}
              save={save}
              liked={liked}
            />
          )}
    </div>
  );
}
const check = import.meta.env.MODE !== "pages" && new URLSearchParams(location.search).has("check");
const root = document.getElementById("root");
if (root) createRoot(root).render(check ? <Diagnostics /> : <Studio />);

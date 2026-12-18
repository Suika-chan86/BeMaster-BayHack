import { useId } from "react";
import { fingers, shapes } from "./music";

export function Brand() {
  return (
    <svg width="44" height="42" viewBox="0 0 48 44" fill="none" aria-hidden="true">
      <path
        d="M37 4c1-1 3-1 4 0l3 4c1 1 1 2 0 3l-8 7c4 13-8 24-19 23C7 40 1 33 3 25 5 14 17 7 29 11Z"
        fill="currentColor"
      />
      <g fill="white">
        <circle cx="14" cy="24" r="3.05" />
        <circle cx="23" cy="19" r="3.05" />
        <circle cx="20" cy="32" r="3.05" />
        <circle cx="29" cy="26" r="3.05" />
      </g>
      <path d="M8 2Q9 7 14 8Q9 9 8 14Q7 9 2 8Q7 7 8 2Z" fill="#eab358" />
    </svg>
  );
}

export function Cover({ song }: { song: string }) {
  const id = useId();
  const colors =
    song === "star"
      ? ["#143b4c", "#487c81", "#a6d2bc"]
      : song === "joy"
        ? ["#b35437", "#ef9150", "#ffdc96"]
        : ["#566f86", "#9ab7ae", "#f7dfac"];
  return (
    <svg viewBox="0 0 100 100" className="cover" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2=".3" y2="1">
          {colors.map((color, i) => (
            <stop key={color} offset={i / 2} stopColor={color} />
          ))}
        </linearGradient>
      </defs>
      <path fill={`url(#${id})`} d="M0 0h100v100H0z" />
      <g fill="#fff2c1">
        {[
          [12, 15],
          [33, 23],
          [81, 36],
          [43, 8],
          [47, 46],
          [89, 18],
          [66, 11],
          [10, 40],
          [26, 52],
          [38, 41],
          [77, 56],
          [93, 47],
          [51, 25],
        ].map(([x, y]) => (
          <circle key={x} cx={x} cy={y} r="1.05" />
        ))}
        <path d="M25 25Q25 32 32 33Q25 34 25 42Q24 34 17 33Q24 32 25 25M78 9Q78 15 83 16Q78 17 78 22Q77 17 72 16Q77 15 78 9" />
        {song === "star" ? (
          <path d="M59 15a17 17 0 1 0 19 25 18 18 0 0 1-19-25" fill="#ffdd91" />
        ) : (
          <circle cx="63" cy="33" r="16" />
        )}
      </g>
      <path d="M0 52Q20 48 49 67Q70 47 100 49V100H0" fill="#a7d1bb" />
      <path d="M0 56Q23 54 58 76L100 62v38H0" fill="#609d8b" />
      <path d="M0 94Q63 52 100 56V100H0" fill="#306d68" />
      <path d="M0 66Q47 82 100 97V100H0" fill="#194e4c" />
      <path d="M85 49l-5 18h3l-6 9h16l-6-9h3ZM12 59 5 79h14ZM24 57 16 83h16Z" fill="#183f43" />
      <path d="M0 93q56 7 100-21v28H0" fill="#113e42" />
    </svg>
  );
}

// A front view of the four tone holes, with the two rear thumb holes below.
export function Diagram({
  pitch,
  next,
  plain = false,
}: {
  pitch: number;
  next: number;
  plain?: boolean;
}) {
  const uid = useId();
  const holes = shapes[pitch] ?? "";
  const target = shapes[next] ?? "";
  const fill = (id: string) => `url(#${uid}-${id})`;
  const body =
    "M131 19Q131 13 139 13H181Q189 13 189 19L190 40C191 48 202 48 218 56C247 70 267 100 263 131C258 167 222 192 160 201C98 192 62 167 57 131C53 100 73 70 102 56C118 48 129 48 130 40Z";
  return (
    <svg
      className="instrument"
      viewBox="0 0 320 267"
      role="img"
      aria-label={
        plain
          ? "指法已隐藏"
          : fingers.map((f, i) => f + (holes[i] === "1" ? "盖" : "开")).join("，")
      }
    >
      <defs>
        <radialGradient id={`${uid}-body`} cx=".38" cy=".26" r=".78">
          <stop stopColor="#f1fff5" />
          <stop offset=".34" stopColor="#d4f1e5" />
          <stop offset=".74" stopColor="#9ad9c7" />
          <stop offset=".93" stopColor="#69b7a6" />
          <stop offset="1" stopColor="#469788" />
        </radialGradient>
        <linearGradient id={`${uid}-lip`} x2="1" y2="0">
          <stop stopColor="#82bfad" />
          <stop offset=".34" stopColor="#e4fff0" />
          <stop offset=".72" stopColor="#b7e9d7" />
          <stop offset="1" stopColor="#79beaa" />
        </linearGradient>
        <linearGradient id={`${uid}-hole`} x2=".3" y2="1">
          <stop stopColor="#226256" />
          <stop offset="1" stopColor="#0f403d" />
        </linearGradient>
        <filter id={`${uid}-shadow`} x="-40%" width="180%" y="-80%" height="260%">
          <feGaussianBlur stdDeviation="7" />
        </filter>
      </defs>
      <ellipse
        cx="162"
        cy="191"
        rx="71"
        ry="9"
        fill="#19614e"
        opacity=".19"
        filter={fill("shadow")}
      />
      <path d={body} fill={fill("body")} stroke="#76b7a5" strokeWidth="1.4" />
      <path d="M131 38V19Q131 13 140 13H180Q189 13 189 19V38Q160 41 131 38" fill={fill("lip")} />
      <path
        d="M134 17Q160 14 186 17M131 38Q160 42 189 38"
        fill="none"
        stroke="white"
        opacity=".72"
        strokeWidth="3"
      />
      <path d="M132 34Q160 38 188 34" fill="none" stroke="#d4aa5c" strokeWidth="3" />
      <path
        d="M69 103Q77 70 117 58"
        fill="none"
        stroke="#f6fff4"
        strokeWidth="6"
        opacity=".68"
        strokeLinecap="round"
      />
      <path
        d="M68 146Q86 181 160 192Q234 181 252 146"
        fill="none"
        stroke="#d9fff0"
        strokeWidth="1.8"
        opacity=".7"
      />
      <g fill="#318a77" opacity=".7">
        <path d="M160 132Q158 146 147 148Q158 150 160 164Q162 150 173 148Q162 146 160 132M141 139l3 4 3-4-3-4ZM179 139l-3 4-3-4 3-4Z" />
        <circle cx="160" cy="173" r="2" />
      </g>
      <g fill="#637f78" fontSize="13" fontWeight="500" textAnchor="middle">
        <text x="23" y="113">
          左手
        </text>
        <text x="297" y="113">
          右手
        </text>
        <text x="68" y="244">
          左拇指
        </text>
        <text x="252" y="244">
          右拇指
        </text>
      </g>
      <path d="M98 239h15m94 0h15" stroke="#abccc1" strokeDasharray="3 3" />
      {(
        [
          [97, 120],
          [134, 87],
          [186, 87],
          [223, 120],
          [132, 239],
          [188, 239],
        ] as const
      ).map(([x, y], i) => {
        const covered = holes[i] === "1";
        const change = target[i] !== holes[i];
        return (
          <g key={x} transform={`translate(${x} ${y})`}>
            <circle r="18.5" fill="#fff" opacity=".68" cy="1.6" />
            <circle r="18" fill={i < 4 ? "#64ae9e" : "#bee1d7"} />
            <circle
              r="15.7"
              fill={plain ? "#abd6ca" : covered ? fill("hole") : "#fff"}
              stroke={plain ? "none" : "#287c6e"}
              strokeWidth="1.6"
            />
            {change && !plain && (
              <circle r="21" fill="none" stroke="#e8ab40" strokeWidth="3" strokeDasharray="5 3" />
            )}
          </g>
        );
      })}
    </svg>
  );
}

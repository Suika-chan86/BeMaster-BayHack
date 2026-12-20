import { mkdir, readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { build } from "vite";

// Keep the supplied, self-contained 3D exhibition out of the normal release.
const exhibit = process.argv.includes("--with-demo");
const root = resolve(exhibit ? "build/website-3d" : "build/website");
async function readExhibit() {
  try {
    return await readFile("index.html", "utf8");
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    throw new Error(
      "三维版需要团队离线包中的 index.html。请将它放到software 目录，或执行 npm run build:site 构建轻量版。",
    );
  }
}
const html = exhibit ? await readExhibit() : "";
if (
  exhibit &&
  ![
    'id="hero"',
    'id="geometry"',
    'id="fingers"',
    'id="duetFoot"',
    'class="views"',
    "</body>",
  ].every((tag) => html.includes(tag))
) {
  throw new Error("请检查software 目录的演示 index.html 是否仍使用相同的视图和手指控件。");
}

await build({
  configFile: false,
  root: "website",
  base: "./",
  plugins: [react()],
  define: { "import.meta.env.VITE_EXHIBIT": JSON.stringify(exhibit ? "1" : "0") },
  build: { outDir: root, emptyOutDir: true },
});

// Use the existing offline practice app with relative asset URLs and no Python API.
await build({
  mode: "pages",
  base: "./",
  define: { "import.meta.env.VITE_BEMASTER_SITE": JSON.stringify("1") },
  build: { outDir: resolve(root, "practice") },
});

if (exhibit) {
  await mkdir(resolve(root, "model"), { recursive: true });
  const bridge = await readFile("website/src/exhibit.js", "utf8");
  // Keep the team's offline original intact and the generated model page self-contained.
  const logo = await readFile("web/brand/logo.png", "base64");
  const letters = await readFile("web/brand/wordmark.svg", "base64");
  const icon = await readFile("web/brand/bemaster-icon.png", "base64");
  const header = /(<a [^>]*class="logo"[^>]*>)<svg\b[\s\S]*?<\/svg><\/a>/;
  if (!header.test(html)) throw new Error("请核对演示原页的品牌标识结构。");
  const branded = html
    .replace(
      header,
      (_, link) =>
        `${link}<img width="22%" alt="" src="data:image/png;base64,${logo}"><img style="margin-left:5%" width="73%" alt="BeMaster" src="data:image/svg+xml;base64,${letters}"></a>`,
    )
    .replace(
      /<link rel="icon"[^>]*>/,
      `<link rel="icon" type="image/png" sizes="64x64" href="data:image/png;base64,${icon}">`,
    );
  await writeFile(
    resolve(root, "model/index.html"),
    branded.replace("</body>", () => `<script>${bridge}</script></body>`),
  );
}
console.log("官网静态目录", root);

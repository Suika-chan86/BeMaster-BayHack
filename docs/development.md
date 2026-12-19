# BeMaster 开发环境与联调

在项目根目录打开 PowerShell。日常运行用项目内的 Python，即使终端没有激活虚拟环境也能用。VS Code 可以通过 `Python: Select Interpreter` 选择 `.venv\Scripts\python.exe`。

## 第一次配置 Windows

需要 Git、Python 3.13 x64、Node.js 24 和 npm 11。以下命令供新电脑复现，已配置好环境的电脑可直接跳到下一节。

```powershell
py -3.13 --version
node --version
npm.cmd --version
py -3.13 -m pip install --target .tools --only-binary=:all: --no-deps uv==0.14.0
.\.tools\bin\uv.exe sync --locked --python 3.13 --no-python-downloads --link-mode copy
npm.cmd ci
npm.cmd run build
```

项目用 [uv](https://docs.astral.sh/uv/guides/projects/) 管理 Python。上面将 uv 装进 `.tools`，已有 uv 的成员也可以直接使用 `uv sync --locked`。前端用 [npm ci](https://docs.npmjs.com/cli/v11/commands/npm-ci/) 按锁文件安装。`.tools/`、`.venv/`、`node_modules/`、`dist/` 都不入库。团队共享 `uv.lock` 和 `package-lock.json`。

## 当天开工

**制作产品官网**，运行 `npm.cmd run build:site`，目录为 `build/website/`。首页、四拍试听和内嵌三维版见[官网接入与发布说明](website.md)。下文的 `dist/` 和 `build/pages/` 只包含练习应用。

**只看演示或改 Python**，在一个终端启动服务。它会托管上次构建的 `dist/`，运行时无需启动 Node。修改网页后要再执行一次 `npm.cmd run build`。如果启动时还没有 `dist/index.html`，构建后重启服务。

```powershell
.\.venv\Scripts\python.exe -m uvicorn bemaster.app:app --host 127.0.0.1 --port 8000
```

打开 [首页](http://127.0.0.1:8000/)，搜索 `xxx`，试听《小星星》，点击曲名进入练习室。点击第 1 小节第 2 拍，检查下一个音是否为 5 Sol，再按播放，观察高亮、声音和换指。用「选段循环」只练第 2 小节，确认长音延续两拍且能回到该小节第一拍。

独立检查 Python 通信时，打开 [联调自检](http://127.0.0.1:8000/?check) 并点击「开始检查」。预期先全盖，再仅右食指开孔，点击「重新检查」可以复现。要确认服务本身是否启动，访问 [健康检查](http://127.0.0.1:8000/api/health)，应看到 `simulation`。

**同步开发网页**，保持 Python 服务运行，另开一个终端执行 `npm.cmd run dev`。在 [Vite 开发页](http://127.0.0.1:5173/) 修改并查看界面。`/ws` 自动转发给 8000 端口。停止服务时分别按 Ctrl+C。

仅开发练习室可单独使用 Vite。自检需要 Python 服务。两个端口的浏览器本地记录分开保存。

| 修改目标 | 入口 |
|---|---|
| 首页、检索、试听和练习专题 | [Home.tsx](../web/Home.tsx)、[home.css](../web/home.css) |
| 曲目源文件、示例指法、参考音调度 | [repertoire.json](../scores/repertoire.json)、[simulation.json](../bemaster/score/simulation.json)、[music.ts](../web/music.ts) |
| 播放状态、定位、循环、练习记录 | [usePractice.ts](../web/usePractice.ts) |
| 谱面高亮、换指提示、陶笛图 | [Score.tsx](../web/Score.tsx)、[Art.tsx](../web/Art.tsx) |
| 播放栏、设置和曲谱库 | [Player.tsx](../web/Player.tsx)、[Panels.tsx](../web/Panels.tsx) |
| 页面布局和窄屏适配 | [style.css](../web/style.css)、[controls.css](../web/controls.css) |

现有练习谱每小节四拍，一位数字表示一拍，`-` 将前音延长一拍。暂时只支持整拍示例。后续接入上位机时，需要按正式计划的事件时长、版本及回执渲染，避免浏览器和上位机各自维护独立播放进度。

## 维护曲库

网页构建时读取已提交的 `web/catalog.json`，打开网页无需启动数据库。按[曲谱生产 Skill](../skills/score-to-actions/SKILL.md)准备本地原谱。日常导入只更新本机的 `data/bemaster.sqlite3`。更新团队曲库时先核对来源，将共享曲目写入 `scores/repertoire.json`。用一份临时数据库生成网页清单，避免带入私人曲谱。

```powershell
$db = "build/repertoire-$([guid]::NewGuid()).sqlite3"
.\.venv\Scripts\python.exe -X utf8 -m bemaster.score --db $db import scores/repertoire.json
.\.venv\Scripts\python.exe -X utf8 -m bemaster.score --db $db catalog
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd run check
npm.cmd run build:site
```

确认导入没有报错、导出的 skipped 为空，且曲谱与网站清单一致再提交。若需更新 Schema，执行 `.\.venv\Scripts\python.exe -m bemaster.score schemas skills/score-to-actions/references`。

## 语音教练

使用项目的本机地址打开[练习室](http://127.0.0.1:8000/#practice)。需要 Uvicorn 托管语音服务。改过 Python 后请重启服务。仅静态部署时可以使用快捷按钮和文字指令。

- **离线识别**使用 Windows PowerShell 5.1 和中文桌面语音识别引擎。未安装或权限不足时可用文字输入。每次点击只识别一句，低置信度、混合指令或未知结果需要重新表述。只有浏览器提供本地中文语音时可以朗读回复。
- **云端识别**使用[面壁智能开放平台](https://platform.modelbest.cn/)国内站的 MiniCPM-o 4.5 Realtime。可以在启动 Python 前设置环境变量 `MAP_API_KEY`，也可在项目根目录通过 PowerShell 执行 `.\scripts\set-coach-key.ps1`。脚本将密钥以明文写入 Git 已忽略的本机文件 `data/map.key`，仅适用于个人电脑。不要上传、打包或分享该文件。环境变量优先。重新打开语音教练即可重新检查文件，面板检测到密钥不表示已验证服务权限。
- **自动选择**每次打开教练时，已配置密钥就优先使用云端，否则使用可用的本机识别。云端连接失败且本机识别可用时，面板会提示用户重新点击麦克风。下一次录音改用本机识别，先前的音频不会重发。两者均不可用时仍可打字或点击快捷指令。
- **使用范围**麦克风下方标明音频去向。只有用户点击说话并授权录音后，云端识别才会通过 Python 将本次最多 6 秒的音频发送给面壁智能。服务商的处理规则和计费按所用账号约定。应用不保存原始音频，不向模型发送练习记录。关闭弹窗或隐藏网页会取消本次识别。

云端按[音频双工协议](https://minicpmo45.modelbest.cn/docs/zh/realtime-api/audio/)调用。浏览器仅连接本机 `/api/coach/realtime`，Python 负责鉴权和 16 kHz 单声道 PCM 转换。语音分片保留 `force_listen: false`，允许模型在句末作答。后端合并文本片段，等浏览器结束录音并收到模型的 `listen` 事件后，只接受能完整匹配 `commands.json` 的单条中文指令。网页根据当前曲谱生成讲解，独立复练中禁止显示指法。语音无法开始播放、恢复播放或使能设备。

云端验收时确认麦克风下方显示音频将发送给面壁智能。选《小星星》第 2 小节第 2 拍，先说「这个音怎么吹」，应收到该音的指法讲解，基础速度保持 80 BPM。再说「把这一小节再放慢一点」，应只循环第 2 小节，基础速度降至 75 BPM，等待点击播放。接着说「继续播放」应提示手动操作。自动化测试使用模拟的云端消息，真实鉴权和识别需用个人密钥另验。

## 发布静态练习室

在项目根目录执行 `npm.cmd run build:pages`。把 `build/pages/` 里的文件直接放在站点根目录或项目子目录，确保入口是 `index.html`。脚本和图标使用相对路径。这个版本只运行浏览器模拟练习，不提供依赖 Python 的 `/?check` 入口。日常本地自检仍用 `npm.cmd run build` 生成的 `dist/`。

## 提交前检查

```powershell
.\.tools\bin\uv.exe sync --locked --check --offline
.\.venv\Scripts\ruff.exe check bemaster tests
.\.venv\Scripts\ruff.exe format --check bemaster tests
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd run check
```

依赖变化后先同步环境。Python 用 `.\.tools\bin\uv.exe sync --locked`，网页用 `npm.cmd ci`。要新增 Python 包，用 `.\.tools\bin\uv.exe add 包名` 同时更新清单和锁文件，测试工具加 `--dev`。

## 联调时先定位是哪一层

| 现象 | 如何判断 |
|---|---|
| 8000 首页打不开 | 先访问健康检查。健康检查正常但首页 404 时，检查网页是否已构建并重启 Python 服务 |
| 5173 能打开但检查失败 | 看 Python 服务日志和浏览器 Network 中的 `/ws/check`。一次成功的连接会收到两帧，之后正常关闭 |
| 网页内容没变 | 8000 提供构建产物，5173 提供开发源码。确认当前打开的端口 |
| 要接 ESP32 | 用下面的命令在接入前后各列一次端口。结合硬件 ID 和固件握手确认设备身份，不能按 COM 编号决定左右手 |

```powershell
.\.venv\Scripts\python.exe -m serial.tools.list_ports -v
```

自检只用 [pySerial 虚拟回环](https://pyserial.readthedocs.io/en/latest/url_handlers.html#loop)，不需要接线。实际设备库、固件框架和 USB 驱动由板卡型号、库兼容性及协议决定。取得硬件方的库和最小示例后，先验证 Python 版本支持、导入和只读握手。不要把空载全行程脚本作为启动步骤。

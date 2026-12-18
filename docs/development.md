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

**只看演示或改 Python**，在一个终端启动服务。它会托管上次构建的 `dist/`，运行时无需启动 Node。修改网页后要再执行一次 `npm.cmd run build`。如果启动时还没有 `dist/index.html`，构建后重启服务。

```powershell
.\.venv\Scripts\python.exe -m uvicorn bemaster.app:app --host 127.0.0.1 --port 8000
```

打开 [联调页](http://127.0.0.1:8000/) 并点击「开始检查」。预期先全盖，再仅右食指开孔，点击「重新检查」可以复现。要确认服务本身是否启动，访问 [健康检查](http://127.0.0.1:8000/api/health)，应看到 `simulation`。

**同步开发网页**，保持 Python 服务运行，另开一个终端执行 `npm.cmd run dev`。在 [Vite 开发页](http://127.0.0.1:5173/) 修改并查看界面。`/ws` 自动转发给 8000 端口。停止服务时分别按 Ctrl+C。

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

# BeMaster · 六孔陶笛与手部外骨骼

![BeMaster 双手外骨骼持笛](cover.jpg)

BeMaster 帮助初学者把乐谱上的音符对应到手指动作。打开练习室，跟着六孔指法图读谱，放慢速度循环练习一个小节，再关掉提示独立复练。本地控制软件还能按节拍对齐舵机读数，标出提前、滞后和遗漏的换指。

[项目首页](https://www.shangkun.uk/bemaster/) · [在线练习室](https://www.shangkun.uk/bemaster/practice/#practice) · [七页路演稿](deck.pdf) · [R17 模型与装配](hardware/R17/README.md)

## BayHack 2026 · 我的工作

我以 `Suika-chan86` 参与 BeMaster，主要负责**软件架构和网站开发**。R17 硬件、舵机控制、Wi-Fi 训练和动作评分由队友负责。本仓库保留了 [Gitee 团队仓库](https://gitee.com/Suika_chan86/bemaster)截至[比赛终版 `c0dabd6`](https://gitee.com/Suika_chan86/bemaster/commit/c0dabd67d7ebb9c67b0f29eab14cb4cba705b208)的完整提交历史。

试用练习室时，我发现视线在谱面和右侧指法图之间来回移动，很容易跟丢节拍。以《小星星》第 2 小节的 **6 6 5 —** 为例，第二拍要再吹一次「拉」，第三拍才需要右手食指盖孔，第四拍只延长「嗦」。为方便连续读谱和单独练习换指，我用同一组指法数据做了两种可切换的视图。

| 图像谱 · 连续跟读 | 侧栏 · 单独练换指 |
| --- | --- |
| [![音符上方逐音显示六孔指法，延音处留空](docs/images/score.png)](docs/images/score.png) | [![侧栏用橙色虚线标出下一拍要盖住的孔](docs/images/side.png)](docs/images/side.png) |
| 直接看音符上方，区分重复音和延音。 | 放大当前指法，用虚线标出下一拍要换的孔。 |

### 从曲谱到练习室

| 我负责的部分 | 具体实现 | 代码与提交 |
| --- | --- | --- |
| 曲谱与时间轴 | 用 Python 校验简谱、生成带时间信息的指法模拟计划，用 SQLite 批量导入曲目并导出网页曲库。 | [曲谱编译](software/bemaster/score/compiler.py) `685055b` · [曲库](software/bemaster/score/library.py) `a4bb11d` |
| 网页练习室 | 用 React、TypeScript 和 Web Audio 实现试听、跟谱高亮、变速和选段循环，让两种指法视图跟随同一播放位置。 | [谱面](software/web/Score.tsx) `2dc82d5` · [播放](software/web/music.ts) `2701f41` |
| 语音教练 | 接入 MiniCPM 语音服务和本机识别，让练习者能说出「放慢一点」「重复本小节」。静态版保留文字和快捷指令。 | [语音服务](software/bemaster/coach/map_api.py) `10688da` · [教练界面](software/web/coach/Coach.tsx) `c9a86a6` |
| 产品官网 | 把上面的四拍做成交互体验。用户在首页选好速度，进入练习室就能从选定小节开始循环。 | [四拍体验](software/website/src/Lesson.tsx) `1ff1c2b` · [练习入口](software/web/main.tsx) `60f42a9` |

## 从哪里开始

| 想做什么 | 入口 |
| --- | --- |
| 查看官网首页和四拍互动练习 | [官网源码](software/website/) |
| 修改曲库界面、跟谱或训练面板 | [练习网页](software/web/) |
| 查看节拍换算、动作识别与评分 | [控制服务](software/bemaster/) · [训练说明](software/README.md) |
| 核对 ESP32 板型与通信协议 | [固件与台架检查](software/firmware/README.md) |
| 查找 R17 零件 | [打印模型](hardware/R17/models/) · [分盘表](hardware/R17/Plates.csv) · [逐件明细](hardware/R17/Inventory.csv) · [采购清单](hardware/R17/BOM.csv) |

## 运行官网

安装 Node.js 24 和 npm 11。从仓库根目录进入软件目录。

```sh
cd software
npm ci
npm run build:site
npm run preview:site
```

打开 [本机首页](http://127.0.0.1:8101/)，在「试练四拍」选择节奏，进入练习室后会保留小节和速度。部署静态站时复制整个 `software/build/website/`，保留其中的 `practice/`。静态站不需要 Python，也不连接设备。

## 运行本地控制软件

另开终端，从仓库根目录执行以下命令。需要 Node.js 24、npm 11、Python 3.13 和 uv。已在同一目录安装过前端依赖时可略过 `npm ci`。

```sh
cd software
npm ci
uv sync --frozen
npm run build
uv run --frozen python -m uvicorn bemaster.app:app --host 127.0.0.1 --port 9000 --no-access-log
```

进入[本机曲谱库](http://127.0.0.1:9000/#library)。每首曲目都可选「自主练习」或「舵机驱动练习」。无设备时可做模拟试练和动作预演。打开页面不会让舵机上力。配对密钥、个人记录和实机标定只保存在本机。

**实机驱动仅限无人佩戴、固定且可立即断电的台架。** 先核对板型、机械行程和独立急停。动作评分反映指位与节奏，不能判断音准、气息或实际封孔效果。

## 查看 R17 拼装

下载 [hardware/R17](hardware/R17/) 整个目录并保留文件结构。用支持 WebGL 2 的浏览器打开 [preview.html](hardware/R17/preview.html)，可切换手别、查看拼装关系并定位零件。按[装配图解](hardware/R17/assembly.html)核对实体结构。

这里保留预览对应的 **10 个 3MF 打印工程**。共 878 个打印对象，含 460 个增补备件。打印对象数量包含备选件，采购数量以采购清单为准。

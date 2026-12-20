# 控制软件与练习网页

[安装与启动](../README.md) · [无线板型和协议](firmware/README.md) · [旧版串口台架](firmware/serial.md) · [R17 结构](../hardware/R17/README.md)

以下路径和命令均以 `software/` 为工作目录。普通播放、模拟试练、动作预演都可以脱离实机使用。

## 页面与服务

| 目录 | 用途 |
| --- | --- |
| [website](website/) | 项目介绍、四拍体验及练习室跳转 |
| [web](web/) | 曲库、谱面、播放、练习教练和 [Wi-Fi 训练](web/training/) |
| [bemaster/score](bemaster/score/) | 解析曲谱，按指法配置生成时间线 |
| [bemaster/hand](bemaster/hand/) | 设备发现、标定、动作识别、评分与台架调度 |
| [firmware](firmware/) | ESP32 固件源码、板型与离线协议测试 |
| [tests](tests/) | 自动化测试和合成样例 |

## 试练与评估

1. 打开[曲谱库](http://127.0.0.1:9000/#library)，选择「自主练习」，设置 BPM 和小节范围。先用模拟试练查看报告，模拟记录不会写入个人成绩。
2. 接入实机前，将电脑和已配对的 ESP32 接入能互通的 2.4 GHz 热点。当前发现程序使用 macOS 的 `en0`。通过 `BEMASTER_PAIR_DIR` 指向本机配对目录，或放入 `data/pairing/`。切换「仅右手」与「双手」后重新自检。
3. 在「设备标定」按[右手](http://127.0.0.1:9000/api/training/guide?scope=right)或[双手](http://127.0.0.1:9000/api/training/guide?scope=both)指南确认卸力并记录各指离孔、轻盖姿态。在固定无人台架上用「实时监测」核对方向和重复性。重装连杆或更换陶笛后重新核对。
4. 在「训练记录」查看每个音符的实际指位、漏换、多余动作与时间偏差。未标定时可先只读采集。同一设备和装配完成标定后可补评。无曲谱的自由监测不计分。

[评分程序](bemaster/hand/evaluation.py) 将 50 Hz 样本对齐到选段的第一拍，每拍持续 `60000 / BPM` 毫秒。延音和相邻相同指法不要求重复动作。休止不计分。计分时按手指、方向和时间匹配标准换指与实际动作。

- 指法准确度占 50%，换指时机占 30%，保持时长占 20%。没有换指时按剩余两项重新分配权重。
- 有效覆盖不足 90%，或任一发声音符不足 70% 时，不给总分。分数只衡量指法和节奏。

## 预演与台架

在[右手驱动练习](http://127.0.0.1:9000/?training=right-drive&song=star)点「预演目标动作」。界面会按选定速度展示目标指位，缺少端点时标为待标定。普通预演不会发送设备消息。

**实机助力只用于无人佩戴的固定台架，须有人看护并能直接切断动力。** 练习姿态不能充当机械限位。必须独立验证装配、行程、速度、输出上限、容差和带载到位时间。分段移动仍受整段限位约束。网页停止或板端保护无法替代物理急停。

右手评分使用 1、2、5 号。右手 BM4R2 四轴驱动还需要[单独标定 6 号](http://127.0.0.1:9000/api/training/guide?scope=right&layout=BM4R2)。双手驱动所需的板型组合见[固件说明](firmware/README.md)。不同板型的台架参数不能混用。旧版串口转发与 Wi-Fi 会话互斥。

请勿提交 `data/` 内的配对密钥、个人记录和装配参数。仓库只提供[空白串口配置示例](data/right-hand.example.json)。

## 开发检查

```sh
npm run check
npm run build:site
npm run build:pages
uv run --frozen ruff check
uv run --frozen python -m pytest -q
```

本地练习、完整官网、独立静态练习室的输出目录依次为 `dist/`、`build/website/`、`build/pages/`。三者均可重新构建。R17 拼装预览单独存放在硬件目录，无需参与前端构建。

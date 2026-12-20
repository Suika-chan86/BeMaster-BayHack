# BeMaster · 六孔陶笛与手部外骨骼

![BeMaster 双手外骨骼持笛](cover.jpg)

BeMaster 帮助初学者把乐谱上的音符对应到手指动作。打开练习室，跟着六孔指法图读谱，放慢速度循环练习一个小节，再关掉提示独立复练。本地控制软件还能按节拍对齐舵机读数，标出提前、滞后和遗漏的换指。

[项目首页](https://www.shangkun.uk/bemaster/) · [在线练习室](https://www.shangkun.uk/bemaster/practice/#practice) · [七页路演稿](deck.pdf) · [R17 模型与装配](hardware/R17/README.md)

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

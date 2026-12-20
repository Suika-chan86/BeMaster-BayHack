# BeMaster 无线固件与台架检查

适配 R17 的微雪 Servo Driver with ESP32（21593）与 STS3032-C001。每手各用一块板和一条独立 TTL 总线。上电、配网和重连均不会自动驱动。

| 手别 | 构建环境 | CAPS | 每帧读取 ID | 唯一允许写入的 ID | 拇指 |
| --- | --- | --- | --- | --- | --- |
| 右手四轴联调与曲谱 | `hand_right_pair` | `BM4R2 50` | 1–6 | 1、2、5、6 | R5、R6 独立，可同帧 |
| 右手三轴曲谱 | `hand_right` | `BM5R2 50` | 1–5 | 1、2、5 | 仅 R5，不访问 R6 |
| 左手曲谱 | `hand` | `BM4L2 50` | 1–6 | 1、2、5、6 | L5、L6 必须成对 |

**先按主板身份和 CAPS 核对版本。** BM4R2 和 BM4L2 的拇指控制方式不同，禁止互刷或共用标定。BM4R2 可做[四轴联调](../bemaster/hand/right_link.py)和独立的[右手曲谱台架](../bemaster/hand/training_plan.py)，不能套用 BM5R2 三轴曲谱参数。只有 BM5R2 允许缺少 6 号。三版均须保留 3、4 号，始终只读。旧版 `BM4 50` 和 `BM5R 50` 仅支持只读采集。仅右手模式无需连接左板。

**驱动只用于经过独立标定、固定且无人佩戴的台架。** 必须能直接切断两侧舵机电源。板端仅能限制位置、速度、加速度和驱动输出，无法测出手指受力。失联时固件会尝试卸力；线路、主控或电源故障时仍可能无法执行。未确认卸力、异常动作或发热时立即切断动力。退出网页不能代替独立急停。

## 构建和离线检查

在本目录运行以下命令。测试使用内存串口，不接触设备。

```sh
# 单独构建右手四轴候选，保留 .pio/build 内的已归档镜像。
PLATFORMIO_BUILD_DIR="$PWD/.pio/candidate-build" pio run -e hand_right_pair
shasum -a 256 .pio/candidate-build/hand_right_pair/firmware.bin

mkdir -p .pio/candidate-build/native
clang++ -std=c++11 -Wall -Wextra -Werror -Itests -DBM_RIGHT_PAIR=1 -fsanitize=address,undefined tests/test_controller.cpp -o .pio/candidate-build/native/controller_four
.pio/candidate-build/native/controller_four
clang++ -std=c++11 -Wall -Wextra -Werror -Itests -fsanitize=address,undefined tests/test_controller.cpp -o .pio/candidate-build/native/controller
.pio/candidate-build/native/controller
clang++ -std=c++11 -Wall -Wextra -Werror -Itests -DBM_RIGHT_SINGLE_THUMB=1 -fsanitize=address,undefined tests/test_controller.cpp -o .pio/candidate-build/native/controller_right
.pio/candidate-build/native/controller_right
```

在 `software/` 目录下运行以下协议测试。右手四轴测试通过 `bridge_four` 仿真同帧发令、返回起点及卸力。加上 `--star` 会用模拟端点实时核对曲库《小星星》整首 48 拍的到位、保持和卸力，不播放声音。原双桥测试覆盖左手和右手三轴的曲谱调度、50 Hz 采集与评分。模拟轴收到目标后立即到位，无法验证实机运动、换指耗时或受力。

```sh
mkdir -p firmware/.pio/candidate-build/native
clang++ -std=c++11 -Wall -Wextra -Werror -Ifirmware/tests -DBM_RIGHT_PAIR=1 -fsanitize=address,undefined firmware/tests/bridge.cpp -o firmware/.pio/candidate-build/native/bridge_four
PYTHONPATH=. .venv/bin/python -B firmware/tests/right_four_contract.py --star

clang++ -std=c++11 -Wall -Wextra -Werror -Ifirmware/tests -fsanitize=address,undefined firmware/tests/bridge.cpp -o firmware/.pio/candidate-build/native/bridge
clang++ -std=c++11 -Wall -Wextra -Werror -Ifirmware/tests -DBM_RIGHT_SINGLE_THUMB=1 -fsanitize=address,undefined firmware/tests/bridge.cpp -o firmware/.pio/candidate-build/native/bridge_right
PYTHONPATH=. .venv/bin/python -B firmware/tests/wire_contract.py
```

构建左手或右手三轴候选时，将上述环境名 `hand_right_pair` 替换为表中对应名称。候选镜像均位于 `.pio/candidate-build/<环境名>/firmware.bin`。保留 `.pio/build/` 内的归档。如需复用已有工具链，请将环境变量 `PLATFORMIO_CORE_DIR` 指向本机的 PlatformIO 核心目录，并使用该环境的 `pio` 命令。编译目标为 Arduino ESP32 2.0.17 和 ESP-IDF 4.4.7，平台版本见 `platformio.ini`。

[身份校验工具](../scripts/board_app.py) 使用 **`--right-only --right-four`** 选择右手四轴 BM4R2，单独使用 `--right-only` 会选择三轴 BM5R2。更新前用 `--sha256` 核对对应镜像的哈希。

原板使用缺少末尾校验项的旧格式分区表。`src/legacy_table.c` 改自 [ESP-IDF 4.4.7 partition.c](https://github.com/espressif/esp-idf/blob/v4.4.7/components/spi_flash/partition.c)，仅在原表逐字节匹配已有两份备份时补充预期校验记录，保留正常校验流程。许可见 [Apache 2.0](LICENSE-ESP-IDF.txt)。

**不要运行默认 PlatformIO 上传，也不要整片擦除。** 只有刷写时需要 USB，先断开舵机动力。由身份校验工具备份实际主板并核对镜像，再仅写地址 `0x10000` 的应用区。控制板可能共享相同 USB 序列号，切勿按端口顺序分配手别。旧应用、芯片身份及回滚资料需妥善保留。在未配对的新机器上，不能直接使用其它板的身份文件。

## 通信和准入

复用此前的 `bm_hotspot` NVS 数据格式与 USB 的 BM2 配网协议。已配对的板无需重新配置热点。未启用闪存加密，物理接触设备可能读取配对数据。配对文件、原始闪存和私钥均不得进入源代码库。

正常运行通过 Wi-Fi UDP 39073 完成。热点须支持 2.4 GHz 和客户端互通。上位机执行带校验的 FIND 查询，设备通过 HERE 回报匹配的身份、请求随机数和本次启动随机数。每次启动派生新的会话密钥，请求和响应使用不同的 HMAC-SHA256 前缀。请求序号严格递增。网络请求报文为 `序号 命令及参数 签名`，响应使用同一序号。命令正文不超过 191 字节。主机需要预留至少 1024 字节来接收批量采样反馈。

每次会话分配全新的 8 位小写十六进制 `id`。同一块板同一时间只允许一个会话。失败响应为 `ERR 原因码`。所有时间均为毫秒，板端时间为自启动起的 32 位计数，比较时需要处理回绕。当前主机协议见 [wifi.py](../bemaster/hand/wifi.py)。

| 命令 | 响应 | 行为 |
| --- | --- | --- |
| `PING` | `PONG 设备标识` | 识别配对板 |
| `BOOT` | `BOOT 启动随机数 毫秒 ONLINE` | 核对本次启动 |
| `CLOCK` | `CLOCK 毫秒` | 校时，不续租 |
| `CAPS` | `BM4R2 50`、`BM5R2 50` 或 `BM4L2 50` | 版本及目标采样频率 |
| `SENSE` | `POSE 毫秒 p1 … p6` | 全部静止卸力时，只读一次 |
| `CHECK` | `CHECK 锁定标志 R1数据 R2数据 R5数据 [R6数据]` | 仅限右手，BM4R2 必含 R6，BM5R2 不含 R6。空闲时两次核实静止、卸力，全程只读 |
| `CAPTURE id` | `CAPTURING id` | 进入只读采集，允许已卸力的轴运动 |
| `FETCH id seq` | `DATA id firstSeq ms,p1,…,p6 …` | 按序号取最多 12 组，续租 |
| `STOP id` | `STOPPED id` | 关闭本次会话。重复请求不重发动作 |

POSE、DATA、STATE 都保留六个位置槽。BM4R2 和 BM4L2 均返回真实的第 6 轴位置。BM5R2 的第 6 槽固定为 `-1`，主机解析为 `None`，不能用于评分或驱动。

右手 `CHECK` 的每轴数据按逗号分隔，依次为 ID、位置、十分之一伏、摄氏度、硬件下限、硬件上限、卸载条件、过载时间、过载阈值、最小启动输出、最大输出、当前输出上限、速度单位系数、最低速度、最高速度、加速度上限。锁定标志为 1 时停用台架助力。预检不会自动填写机械行程、输出或到位时间。寄存器 48 表示临时输出上限，无法据此推断指端受力。字段依据见[飞特 STS 内存表](https://ftservo.github.io/ftservo-wiki/reference/parameter/memory-sts/)。

采集和状态查询不写入舵机。CAPTURE 在所有轴完成配置与卸力检查后开始。每 20 ms 启动一轮读取，BM4R2 与 BM4L2 读取六轴，BM5R2 读取五轴，时间戳取这一轮的中点。缓存为 256 组，约 5.12 秒。序号从 0 递增。单次丢包或跳过的采样周期不插值，主机以 firstSeq 识别缺口。同一批只返回连续帧，没有新数据则只返回前 3 个字段。连续三轮读取失败、检测到上力或设备告警均停止采集。连续 2 秒未 FETCH 或网络断开也会停止采集。重新采集需新的会话标识。

## 台架控制

| 命令 | 响应 | 行为 |
| --- | --- | --- |
| `NEW id` | `OK` | 开始准备，暂不发舵机命令 |
| `AXIS id i home low high speed acc cap tol` | `OK` | 按手别只提交允许写入的轴的已验证参数 |
| `AT id seq send due p1 … p6` | `OK` | 提交一组动作，未变化目标用 -1 |
| `ARM id count origin` | `ARMED id` | 核对所有已接入的轴和队列，预置实测起点，此时会开始上力 |
| `GO id` | `RUNNING id` | 所选控制板都准备成功后发送，重复 GO 仅续租 |
| `STATE id` | `STATE id count ms p1 … p6` | 已发动作组数及最新六槽位置，续租 |
| `STOP id` | `STOPPED id` | 清空待发动作。若已上力，仅向可控轴请求卸力，核对全部反馈后恢复可控轴的原限值 |

- 参数均为整数。home、low、high 为单圈绝对步数 0–4095。禁止跨零。两手 1、2、5 号软件行程上限分别为 512、512、204 步。BM4R2 与 BM4L2 的 6 号上限为 170 步。所有行程另须在设备硬限位内。speed 单位为步/秒，acc 为舵机加速度档位，cap 为千分制且最高 100，也不可超过原上限。tol 为到位允许误差 1–16 步。板端会复核设备支持的实际范围。上述均为软件约束，不能作为佩戴参数。
- 每手最多 512 组，seq 从 0 连续递增。重复 AT 的内容必须一致。send 和 due 是相对 origin 的非负毫秒，按 send 排序，运动时间 50–3000 毫秒。同轴两次动作之间须留出至少 60 毫秒确认时间，主机计划留 80 毫秒。3、4 号保持卸力，主机标定文件中对应位置为 null。固件不接收这两路的 AXIS 参数，其 AT 位置必须为 -1。BM4R2 可分别指定 R5、R6，或将两轴放在同一 AT 中。ARM 和 STOP 覆盖全部四个可控轴。BM4L2 的 L5、L6 必须同时提交或同时保持。BM5R2 的第 6 槽标定为 null，AT 固定为 -1，禁止提交 6 号 AXIS。
- 双板根据各自的 CLOCK 估算同一实际起点。ARM 到达时，origin 须在未来 1000–15000 毫秒。预置先降低输出上限并核对，随后写入静止位置，确认稳定后才回复 ARMED。预检、写入位置前和显式上力前均检查实际位置是否位于软件范围内。即使与 home 仅相差一步，越界时也须拒绝。GO 必须在 origin 之前超过 100 毫秒到达。双板不能保证原子提交，任一板失联或拒绝时主机都应立即请求两侧 STOP。
- 驱动任务独占 UART1，1 Mbps，8N1，RX 18、TX 19。与网络收发分离。带 ID 列表的 SYNC_WRITE 限制在 BM4R2 与 BM4L2 的 1、2、5、6 号（掩码 0x33）或 BM5R2 的 1、2、5 号（掩码 0x13），包含上力、故障解除和恢复原值步骤。固件只写这些通道的 RAM 的扭矩开关、位置控制块或输出限制。驱动时 3、4 号仍随每帧回读，若发生报警、上力或移动，立即中止并尝试卸力，3、4 号本身不会收到任何写入指令。持续复核位置、状态、负载占空比、温度、电压、目标、左手拇指协同和到位时限。驱动发包迟到超过 30 毫秒、到位超时、卡阻或高输出都会触发卸力流程。
- 配置阶段 60 秒无人操作即过期。ARM 完成后或运行中，450 毫秒未收到 GO / STATE 或断网将清空队列并尝试卸力。建议每 65 毫秒查询。播放最后一组后仍需主动 STOP。故障上锁后不可自动恢复驱动，需断电检查后重启。未确认全部卸力时不允许恢复原输出限制。

## 停止与终态

- 驱动时 `STATE` 的 count 仅代表已发动作组数。主机还要核对末音结束后的采样时间，以及每个可控轴的最终位置和到位容差。
- 收到 `STOP` 后立即取消剩余动作。若该会话已预置，先卸力，全部已接入的轴都回读为卸力后才恢复原输出上限。若因上力异常导致预检失败，只读核对扭矩开关，避免写入其它会话可能正在使用的舵机。驱动会话每次重试 STOP 均须复核，读取失败或仍有上力时返回 `ERR release_unconfirmed`。
- 驱动会话收到 `STOPPED id` 后，主机还会通过 `SENSE` 复核各轴。正常播完还需查询同一会话的 `STATE id`。只有 `ERR closed` 表示无故障结束。已预置但未收到 GO、动作未发完或未确认到位会返回 `ERR incomplete`。如果已有故障，返回首次故障码，重发 STOP 不会清除该记录。采集会话的 STOP 只关闭只读采集。

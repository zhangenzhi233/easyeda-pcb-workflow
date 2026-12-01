# 滑台检具转接板怎样画，又怎样发现首稿短路

这是一道数字装配试题。相机随滑台升降，舵机会转动，电机模块还要能侧抽维修。任务是在一块 50 × 32 mm 的双层板上放四只连接器，把三组外设的九个网络逐针引到台架。读者可以从原始尺寸自己选线，也可以直接打开专业版工程检查结果。[设计需求与工装尺寸](brief.md) · [可编辑工程](sliding-fixture.epro2) · [原理图 PDF](schematic.pdf)

## 先决定三束线怎样装

所有板内坐标都从板左下角起算，从元件面看，方焊盘为针 1。长度沿两端的出线口和中间固定点测量。座、插壳和成品线代号来自试题的内部库存规格。

| 外设 | 最终板位和线束 | 怎样作出选择 |
| --- | --- | --- |
| 升降相机 J1 | B 位 (38, 24)，配 C4-R 侧拔座、P4 插壳和 FL125 | B 位侧方可用 20 mm，拔出需 14 mm。相机低、高位分别走 89、109 mm。低位容许 96～124 mm，高位容许 114～127 mm，交集为 **114～124 mm**。FL125 标称 125±2 mm，换算到两端出线口减去 6 mm，实际可用 **117～121 mm**。四种座与位置组合仅此项同时满足拔插和全行程线长。 |
| 舵机 J2 | 左位 (9, 7)，S3-U，保留舵机自带线 | 通过舵臂外侧固定槽。左位中位走 72 mm，最紧转向走 88 mm，允许线长交集 **92～98 mm**，原装线 **94～96 mm**。换到右位，单是最紧转向的路径就有 109 mm。 |
| 侧抽电机 J3 | (43, 7)，板端 M2-L、插壳 MP2，配 MH80 | 装好后的允许长度 **76～86 mm**，MH80 为 **78～82 mm**，允许峰值 1.40 A，覆盖题设 0.80 A。维修时断电，先拔板端、松本侧线夹，再让模块带线侧抽 40 mm。 |

相机线两端直通，色边都对针 1。电机尾插的壳型、观察面和绕组孔号要拿首件确认后才能压接。三个外设均有自己的回线。台架座 J4 从 (17, 28) 开始，1～4 脚接相机，5～7 脚接舵机，8～9 脚接电机。[四种相机组合及其他线束的计算结果](evidence/harness-calculation.json) · [18 针独立针表](pins.csv)

## 把接口约束落进原理图和布局

在原理图中放四只带电气属性的连接器，给 18 个脚接线和命名。从 J1.1 沿 `C3V3` 可追到 J4.1，从 J3.2 沿 `M_B` 可追到 J4.9。在 PCB 上逐个复核针 1 的坐标、其余针脚的递增方向和节距，再到制造包里量通孔、盘形和盘径。两份网表与独立针表的 18 个脚逐项一致。[原理图](schematic.pdf) · [原理图网表](evidence/schematic.enet) · [PCB 网表](evidence/pcb.enet)

## 用实际铜层复查首稿和重布稿

| 首稿布线 · 含短路 | 本地重布 · 已验铜 |
| --- | --- |
| [![首稿顶底铜叠图](draft-copper.png)](draft-copper.png) | [![重布后的顶底铜叠图](final-copper.png)](final-copper.png) |

两张图都从元件面看，蓝色显示底层，金色显示顶层。看右侧相机座 J1，首稿从最上面的针 1 沿底层向下走，同一条铜线直接穿过针 2、3、4 的金属化通孔。原理图 ERC 为 0，两份网表也相符。重开 PCB 后，DRC 列出了 26 条实际间距为零的违规。

评审保留原电路、封装、针序和布局，给本地布线器设 0.50 mm 等线宽、0.22 mm 最小间距，再次从工程导出 Gerber 和钻孔。公开展示版在两种布线上都把功能丝印移到对应接口旁，并加上可编辑署名。两版的焊盘和线段几何分别与当时的首稿和重布稿一致。

| 从各版工程独立导出的结果 | 首稿布线 | 本地重布 |
| --- | --- | --- |
| 原理图 ERC / 已接引脚 / 网络 | 0 条 / 18 / 9 | 0 条 / 18 / 9 |
| 连接器焊盘位置、盘形、孔径 | 18 个均符合题面 | 18 个均符合题面 |
| PCB DRC | 26 条间距违规 | 0 条 |
| 制造铜 | 六个相机与电机网络短为一组，三个舵机网络短为一组 | 9 网独立导通，0 开路、0 短路，最近异网铜距 0.400 mm |
| 实际铜线 | 32 段，宽 0.50 mm | 79 段，宽 0.50 mm，0 过孔 |

[首稿制造包（含短路，仅作反例）](evidence/draft-shorted-gerber.zip) · [重布稿 Gerber 与钻孔](evidence/final-gerber.zip) · [原生检查与成品铜测量值](evidence/checks.json)

## 在自己的电脑上复验

克隆仓库后，在仓库根目录运行以下 PowerShell。`uv` 会按脚本声明加载 CAM 解析依赖。第一段只读取随仓库发布的两份网表和制造包，不需要打开 EDA。

```powershell
$s = 'skills/easyeda-pcb-workflow/scripts'
$c = 'examples/sliding-fixture'
$e = "$c/evidence"
uv run --script "$s/compare_enets.py" "$e/schematic.enet" "$e/pcb.enet" --expect "$c/pins.csv"
uv run --script "$s/check_two_layer_copper.py" "$e/final-gerber.zip" "$e/pcb.enet" ./final-copper.json --clearance 0.22 --front-silk-profile
uv run --script "$s/check_two_layer_copper.py" "$e/draft-shorted-gerber.zip" "$e/pcb.enet" ./draft-copper.json --clearance 0.22
```

依次应得到 `match`、`clear`、`review`。第三条命令以状态码 1 退出，两组短接的网名在 `draft-copper.json`。两种布线的焊盘针序和网表相同，因而能用同一份 PCB 网表对照两份铜层。

要从头做一次重布，在同一目录运行下面两条。使用全新的输出文件名和目录，生成后在嘉立创 EDA 专业版导入 `SlidingGaugeAdapter_R1.epro2`。也可以用 Skill 的原生命令重新导出网表与 Gerber。[复开与导出命令](../../skills/easyeda-pcb-workflow/references/native-commands.md)

```powershell
uv run --script "$s/route_passive.py" "$c/draft-plan.json" ./routed.json --width 0.50 --clearance 0.22
uv run --script "$s/passive_plan.py" ./routed.json ./sliding-fixture-rebuild
```

当时的独立设计者是低推理档 GPT-5.6 Luna，只收到需求和当时的 25 文件 Skill，一次交稿用时 5 分 31 秒。保留其布局后的本地布线计算用时 1.27 秒，另行花时间复开、出图和检查。实际生产还需拿相机、舵机和电机首件做全行程插拔，确认尾插和线夹。[设计输入数据，含首稿走线](draft-plan.json)

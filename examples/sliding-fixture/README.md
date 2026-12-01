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

## 首稿、电气重布稿与修订终稿

| 独立首稿 · 含短路 | 电气重布稿 · 仍有布线形状问题 | 修订终稿 R2 |
| --- | --- | --- |
| [![首稿顶底铜](draft-copper.png)](draft-copper.png) | [![电气重布稿铜图](intermediate-copper.png)](intermediate-copper.png) | [![修订终稿铜图](final-copper.png)](final-copper.png) |

三张图均从元件面看，比例相同。蓝色为底层，金色为顶层。盲测时设计者只拿到需求和当时的 25 文件 Skill。首稿 J1.1 的底层铜线向下穿过同排另外三个金属化孔，短接了不同网络。三版的器件、针序和板位相同。公开展示时统一整理了接口功能丝印，并加上可编辑署名。

用本地程序重布后，原生 DRC 和制造铜开短路都通过。再看这份电气重布稿，J2.2 的底层 `S5V` 从真实脚心横移 0.06 mm 后直角转向，J2.3 的顶层 `S_PWM` 向左走了 0.08 mm 再斜折回来。两处都藏在焊盘内。相机走线接近板顶时还有连续的阶梯状折线。

终稿让三根舵机线从真实脚心成组斜出，接近台架座后各转一次进入相应焊盘。相机线在顶边的碎折线合并为长斜线和直线。沿两层重新量出 30 段铜线，并逐段与新 Gerber 的端点比对。全板 21 处转向均为 45°，对应线段内角为 135°。

| 对同一块板做的检查 | 首稿布线 | 电气重布稿 | 修订终稿 R2 |
| --- | ---: | ---: | ---: |
| PCB DRC | 26 条 | 0 | 0 |
| 制造铜 | 9 网短为两组 | 0 开路、0 短路 | 0 开路、0 短路 |
| 原理图 ERC / 逐针一致 / 网络数 | 0 / 18 / 9 | 0 / 18 / 9 | 0 / 18 / 9 |
| 铜线段数（每段宽 0.50 mm） | 32 | 79 | 30 |
| 同层直角 / 锐角折返 | 22 / 0 | 1 / 1 | 0 / 0 |
| 另列的短段拐点（较短边 < 0.50 mm） | 0 | 38 | 0 |
| 最近异网铜距（含焊盘） | 接触 | 0.400 mm | 0.400 mm |

扫描按拐点计数，一条短段的两端可能各记一次。终稿最短线段 1.414 mm，0 个过孔，所有 18 个焊盘的位置、盘形和孔径均符合题面。成品铜的最小异网距离包括焊盘，做 3W 评估时应另量两条长平行信号的中心距。此低速无源板没有差分对、时序匹配组或相邻电源／地平面对。[逐网、逐层拐点及坐标](evidence/bend-review.json) · [原生 DRC 与成品铜测量值](evidence/checks.json) · [八条规则的适用条件](../../skills/easyeda-pcb-workflow/references/routing-review.md)

按 3W 的中心距口径，只取本板的三条单端逻辑信号 `C_SCL`、`C_SDA`、`S_PWM`，检查同层、平行且长度投影相重叠的异网线段。实际最近的是顶层 `S_PWM` 和 `C_SCL`，中心距 5.50 mm，平行重叠 4.50 mm。本板 3W 为 1.50 mm。电源、电机线和跨层耦合另行评估，这个几何数值不能代替串扰波形实测。[检查范围与测量值](evidence/bend-review.json)

[独立首稿制造包（短路反例）](evidence/draft-shorted-gerber.zip) · [电气重布稿制造包](evidence/intermediate-gerber.zip) · [修订终稿 Gerber 与钻孔](evidence/final-gerber.zip) · [修订终稿可编辑工程](sliding-fixture.epro2)

## 在自己的电脑上复验

在克隆的仓库根目录运行以下 PowerShell。`uv` 按脚本声明加载依赖。预期前两项分别输出 `match` 和 `clear`，第三项的 `counts` 为空，表示终稿在本次形状扫描中没有候选问题。

```powershell
$s = 'skills/easyeda-pcb-workflow/scripts'
$c = 'examples/sliding-fixture'
$e = "$c/evidence"
uv run --script "$s/compare_enets.py" "$e/schematic.enet" "$e/pcb.enet" --expect "$c/pins.csv"
uv run --script "$s/check_two_layer_copper.py" "$e/final-gerber.zip" "$e/pcb.enet" ./final-copper.json --clearance 0.22 --front-silk-profile
uv run --script "$s/review_routes.py" "$c/sliding-fixture.epro2" --short-mm 0.50 --fail-on-findings
```

要复现首稿的短路，输入 `draft-shorted-gerber.zip` 和同一份 PCB 网表，输出文件换成 `draft-copper.json`。预期结果是 `review` 和两组短路网名，命令退出码为 1。要重建终稿工程，运行下面一条命令，使用新的输出目录，然后在嘉立创专业版导入 `SlidingGaugeAdapter_R2.epro2`。[复开与导出命令](../../skills/easyeda-pcb-workflow/references/native-commands.md)

```powershell
uv run --script "$s/passive_plan.py" "$c/final-plan.json" ./sliding-fixture-r2
```

独立设计者 GPT-5.6 Luna 低推理档一次交稿用时 5 分 31 秒。本地几何布线从首稿得到电气重布稿用时 1.27 秒。终稿另做了走线整理、专业版复开、制造包复查。这三步的耗时未计入 1.27 秒。首件还需核实相机和舵机的全行程、插拔空间、电机尾插和线夹。[首稿走线数据](draft-plan.json) · [终稿逐网走线数据](final-plan.json)

# 嘉立创 EDA 专业版 PCB 绘制与验收

一份给 Codex 使用的中文 PCB 设计 Skill。它把整机尺寸、接口针序和线束要求带进原理图与布局，再用嘉立创专业版复开工程，逐针核对网表，沿制板用的实际铜层检查导通。最近一次让三名模型画了一块六层室内四轴飞控。首稿通过了电气规则检查，但稳压器和电容的焊盘重叠，惯性传感器下面还压着过孔。案例保留了修订前后的成品铜图、三维装配、原厂查页和用量。[六层飞控首稿与装配修订](docs/fc36-flight-controller/README.md) · [六层 CAN FD 与换层回流](docs/can-fd-six-layer/README.md)

[下载 Skill ZIP](dist/easyeda-pcb-workflow.zip) · [查看 Skill](skills/easyeda-pcb-workflow/SKILL.md) · [跟做一块双层板](examples/sliding-fixture/README.md) · [四层与六层盲测记录](docs/blind-tests.md) · [四层 RS-485 首稿与原厂数据手册](docs/thvd1451-blind/README.md) · [差分探针转接板首稿](docs/mdi-crossover/README.md)

## 两块板怎样装进一辆车

![智能车主控板和电机驱动板的原生 3D，标有车头方向及相机、舵机、电源、电机和板间插座](docs/images/m1-boards.png)

主控板 R2.9 横装在门架前，驱动板 R8.6 纵装在后方。相机与舵机就近接主控，左右电机各用一条六芯线接驱动。我们在整车模型里依次插入相邻线束，再试拔目标插头。主控四芯电源座到 U3 只有 0.73 mm，这一处进入了首装检查单。两块板的 398 和 219 个原理图电气引脚已复核，四层制造铜均为 0 开路、0 短路。[看接口、线束与检修动作](docs/m1-integration.md)

## 一块板的制作过程

这块 50 × 32 mm 的检具转接板连接升降相机、舵机、电机和台架。设计者先按活动行程选线和摆座，再画原理图、布局和布线。首稿的 18 个引脚全都对得上针表，实际底层铜线却穿过了相机座的其他通孔。图中蓝色为底层，金色为顶层，均从对应版本的 Gerber 绘制。

| 电气重布稿 · 仍有入盘直角和短折线 | 修订终稿 R2 · 21 处转向均为 45° |
| --- | --- |
| [![前一稿铜图，上边和舵机焊盘附近有细碎折线](examples/sliding-fixture/intermediate-copper.png)](examples/sliding-fixture/intermediate-copper.png) | [![终稿顶底铜，三条舵机线并行斜出，九网独立导通](examples/sliding-fixture/final-copper.png)](examples/sliding-fixture/final-copper.png) |

电气重布稿虽然 DRC 为 0，舵机座入盘仍有 1 处直角、1 处锐角折返，全板还有 38 个短段拐点。修订终稿保留相同器件、针序和板位，79 段铜线精简到 30 段，最短段 1.414 mm，0 过孔。复开并逐段对照制造铜后，9 网独立导通，0 开路、0 短路，最近异网铜距 0.400 mm，要求为 0.22 mm。案例保留了含短路的独立首稿和三个阶段的复验材料。首件线束和实物装配仍待验证。[查看三版对照](examples/sliding-fixture/README.md) · [下载终稿工程](examples/sliding-fixture/sliding-fixture.epro2) · [走线形状与八条规则](skills/easyeda-pcb-workflow/references/routing-review.md)

## 可在编辑器里打开的另外三块板

在嘉立创 EDA 专业版导入对应的 `.epro2`，可查看原理图和 PCB，也可选中顶层丝印的 `@zhangenzhi233`。下图来自各自署名版的制造层。

| TC264D 主控板 R2.4 · 四层 | 双路电机驱动板 R8.2 · 四层 | PulseLab-A 测试板 · 双层 |
| --- | --- | --- |
| [![主控板顶面](examples/tc264d-main-r2.4/top.png)](examples/tc264d-main-r2.4/top.png) | [![驱动板顶面](examples/motor-driver-r8.2/top.png)](examples/motor-driver-r8.2/top.png) | [![PulseLab-A 顶面](examples/pulselab-a/top.png)](examples/pulselab-a/top.png) |
| 沿主控检查去耦、时钟、下载口和双排接口的逐针标识。[下载主控工程](examples/tc264d-main-r2.4/tc264d-main-r2.4.epro2) | 对照左右电桥，检查功率通路、分流取样和端子极性。[下载驱动工程](examples/motor-driver-r8.2/motor-driver-r8.2.epro2) | 从方波发生器追到快慢两路滤波与缓冲输出，练习原理图与 PCB 互查。[下载测试板工程](examples/pulselab-a/pulselab-a.epro2) |

三份工程在专业版 4.1.93 复开，ERC 和 DRC 均为 0，分别核对了 311、201、62 个已分配网络的引脚。主控起振、驱动温升及带载性能要在实板上测量。

## 这份 Skill 怎样做出来

四套 PCB 课程提供了起点。我们为 146 集建立音轨索引，用画面复核关键步骤，选出 21 个能直接回看操作的时间点。符号与焊盘针号、去耦位置、四层 SDRAM 的端点分组、六层 DDR3 与 HDMI 的参考层，都写到了相应设计阶段。随后用陌生板盲测检查模型会漏做哪些步骤。电流环板暴露了空原理图和制造尺寸错误，三位 DAC 暴露了丝印和封装焊盘偏差。滑台和多层板的交稿又促成了线束核算与首条电气链路检查。[课程、时间点及采用的方法](skills/easyeda-pcb-workflow/references/sources.md) · [盲测及改动记录](docs/blind-tests.md)

编辑接口参考了 easyeda/easyeda-api-skill 的官方 API 和 zhoushoujianwork/easyeda-agent 的写后读回方法。这里展示的专业版工程复开、网表和制造包导出使用本机嘉立创专业版 CLI。[官方 API 来源](https://github.com/easyeda/easyeda-api-skill) · [easyeda-agent 来源](https://github.com/zhoushoujianwork/easyeda-agent)

## 安装与使用

任选一份 ZIP，把其中的 `easyeda-pcb-workflow` 文件夹放入用户目录的 `.codex/skills/`，再打开新的 Codex 会话。单项目也可放在 `.agents/skills/`。三个包同名，同一位置安装其中一个即可。每包 34 个文件、17 个 Python 工具，绘板和验收规则相同，只有默认分工不同。

| 安装包 | 一般如何使用 |
|---|---|
| [自动选择](dist/easyeda-pcb-workflow.zip) | 日常使用。小改由当前 Codex 完成；有合适工作包时看 Harness 开关、通道和实时价格。 |
| [仅 Codex](dist/easyeda-pcb-workflow-codex-only.zip) | 全程用 Codex 和本地 EDA 工具。简单板一人主画；按需要分给资料、视觉或难点复核成员。 |
| [Codex + DeepSeek Harness](dist/easyeda-pcb-workflow-with-deepseek.zip) | 在已启用且当前允许的 Harness 上，把批量资料、普通通道或测量脚本交给 Flash；Codex 主笔合板并独立验收。Harness 关闭或不可用时继续用 Codex。 |

例如，“仅用 Codex，把六层 CAN 板的 C1 移近供电脚”适合一次局部改版。“这块六层传感器板在低价时用 DeepSeek 整理原厂针表，Codex 画板并查换层回流”适合有独立资料工作的整板。用户的本次选择优先于安装包默认值。[模型与推理强度分工](skills/easyeda-pcb-workflow/references/model-allocation.md) · [Harness 派工与价格判断](skills/easyeda-pcb-workflow/references/deepseek-harness.md)

> 用 $easyeda-pcb-workflow 按相机的最高、最低位置和舵机转向极限选线，确定连接器板位和出线方向。画完后复开工程，用独立针表和 Gerber 检查每根线，留下可复查的结果。

| 做到哪一步 | 对应的工作方法 |
| --- | --- |
| 根据设备定接口 | [每块板的需求单](skills/easyeda-pcb-workflow/references/requirements.md) · [整机线束、接口摆位与线长](skills/easyeda-pcb-workflow/references/harness.md) |
| 画原理图和 PCB | [原生工程与命令](skills/easyeda-pcb-workflow/references/native-commands.md) · [各板型的布局布线方法](skills/easyeda-pcb-workflow/references/drawing.md) · [简单双层无源板的本地布线](skills/easyeda-pcb-workflow/references/passive-plan.md) |
| 检查铜、回流和标注 | [整板走线与接地](skills/easyeda-pcb-workflow/references/routing-review.md) · [位号与逐孔丝印](skills/easyeda-pcb-workflow/references/silkscreen.md) · [网表和制造文件验收](skills/easyeda-pcb-workflow/references/verification.md) |
| 查方法来历 | [四套课程、21 个操作时间点和上游项目](skills/easyeda-pcb-workflow/references/sources.md) · [盲测发现与 Skill 改动](docs/blind-tests.md) |

# 简单双层无源板的批量绘制

适用于顶面电阻、电容和直插或表贴连接器构成的双层小板。用[中性 RC 示例](../assets/passive-plan-example.json)了解数据格式。程序只处理图元的重复写入，设计者决定电路、器件、所有放置坐标及每段走线。复杂封装、铺铜、主动器件、多层板或用户已手工编辑的工程，请使用[原生编辑流程](native-commands.md)。

无源四层转接板也要在原生叠层管理器建好内铜和介质，并实际铺出地面。改走线层号或放宽此双层工具的端点检查，无法生成物理叠层，也无法把背面触点接到顶层走线。用一整对的复开网表和制造铜试通后再扩展。[多层板首条链路验收](verification.md)

1. 在工作目录创建自己的计划 JSON。`packages` 中按所选元件的封装图填写有序焊盘 `[脚号,局部x,局部y,宽,高,钻径,形状]`，板面数据单位 mm，钻径 0 为顶层贴片，形状为 `RECT` 或 `ELLIPSE`。用 `silk` 提供可选的封装丝印折线。核对孔环、可插方针的对角线与孔径。示例尺寸只用于演示。无源符号可选 `resistor`、`capacitor`、`connector`。
2. 每颗器件填位号、值、选用的 `mpn`、封装名、各实体脚的网名。`sch` 是按 5 为格点的原理图坐标，给每个符号和网标留出读图空间；`at` 和 `ref_at` 分别是 PCB 放置原点与位号左下角，元件面向上看，左下为坐标原点。PCB 可用 `angle` 指定逆时针旋转角度。相同网名的真实电气线与属性由工具写入，再由编辑器独立提取读数。
3. 用 `routes` 填每条折线的网、铜层（1 顶、2 底）、线宽和依次经过的端点。端点可写成 `"R1.2"` 或坐标。检查焊盘沿途和换层处采用的实际铜。贴片脚要从顶层扇出，跨层可用 `vias`，每项为 `[网,x,y,钻径,外径]`。`holes` 为独立 NPTH 的 `[x,y,直径]`，`legend` 为顶面丝印 `[文字,x,y,字高]`。本工具生成固定矩形板框。按本板要求实际量出孔周禁区与部件边界。
4. 运行[原生工程生成工具](../scripts/passive_plan.py)。下例从工作目录执行，Python 入口的检查见[原生操作](native-commands.md)。

```powershell
$scripts = (Resolve-Path '../easyeda-pcb-workflow/scripts').Path
$design = & $edaPy -B "$scripts/passive_plan.py" './design.json' './rev1' | ConvertFrom-Json
& $edaPy -B "$scripts/native_session.py" export $design.index $design.sheet $design.pcb './evidence1' --drawings
& $edaPy -B "$scripts/native_session.py" audit './evidence1' --drawings
```

输出包含一份带本地库的 .epro2 和可复开的 .eprj3 工程目录。每次从同一份设计计划生成到新的修订目录，保存各版差异。用实际导出的引脚、器件值和数量回对设计计划及 BOM。按[制造与丝印检查](verification.md)核对成品铜、钻孔及丝印，再验证电路性能。交稿图应取自同一版实际源或制造文件。若只改了一处碰铜、孔位或文字，在计划中定向修改并重新生成，可直接复用上一轮的本地检查。

## 简单低速板的自动走线与成品铜复核

先用设计者选定的器件和引脚网络核算功能。若指标涉及负载、源阻抗、温度或器差，换成实际电阻网络与元件手册参数，再算各工况。封装的焊盘中心距与焊盘宽度须对应料号的推荐焊盘图，不能从“0805”等代号猜尺寸。

同线宽、无铺铜、没有差分或阻抗约束的小板可选[本地双层走线](../scripts/route_passive.py)。设计者决定网络、布局、安装禁区及规则，工具重新计算全部线段和过孔。用另一个文件接收结果。命令中的毫米值仅为例子，换成本板要求；逐孔禁区不同时应另验各孔。可用已有含 Shapely 的 Python，或用 uv 按脚本头依赖运行。

```powershell
uv run --script "$scripts/route_passive.py" './design.json' './routed.json' --width 0.30 --clearance 0.22 --mount-keepout 4.0
# 将 routed.json 送入 passive_plan.py，再从生成的最终工程执行 export --drawings。
uv run --script "$scripts/check_two_layer_copper.py" './evidence1/gerber.zip' './evidence1/pcb.enet' './copper.json' --clearance 0.22 --mount-keepout 4.0
```

几何布线会避开其他网的焊盘、走线、过孔和指定的孔周圆，只在允许的焊盘层接入。求解失败先看报告中的位号和物理间距，调整摆位或格距后重新求解。按原生 DRC 与成品图检查丝印、元件实体、孔周空间和走线形状。

格点布线有时会在偏离网格的真实焊盘中心与第一个格点之间留下一小段回头线，也可能把长斜线打散成阶梯。用 [拐角与短段扫描](routing-review.md)复查生成的原生工程。按报告回到设计数据，固定端点和必要转向，用较少的连续 45° 转弯重画，重新生成工程并验铜。把本地求解稿和通过形状、间距、连通检查的终稿分别标注。

[成品铜检查](../scripts/check_two_layer_copper.py)适用于有顶底铜、普通通孔钻孔及飞针表的专业版双层导出包。程序扣去钻孔、沿金属化孔跨层、逐针比对 PCB ENET 与飞针、报告各网开短及异网最小间距。对未标网铜岛、空针网、盲埋孔、内层或超出适用范围的资料，按[制造检查](verification.md)另行核定。交付前实际打开原理图、PCB 的 PDF，检查标签可读以及逐孔接线顺序。

轴向摆放的两端片式器件可给成品铜检查加 `--land-patterns limits.json`。每个条目含飞针脚名如 `"pins":["R1_1","R1_2"]`、`"side":"T"`、手册图号或网址 `source`，以及 `limits` 中来自独立尺寸图的允许区间。可核对中心距 `pitch_mm`、两焊盘内缘间隙 `inner_gap_mm`、外缘总长 `outer_span_mm`、两焊盘中较窄或较宽者 `land_width_min_mm` 和 `land_width_max_mm`。文件顶层为条目数组。程序从成品铜焊盘测量；若只能查到器件本体最大长度，可先用它当作内缘间隙的硬上界，仍须核实推荐焊盘与端头覆盖。

有精度要求时，按**实际采购公差、温度系数、源阻抗和负载**从最终网表重算每个规定状态，报告最坏输入、数值及限值。改料后再验同一组工况。用本地计算确定误差界，再把验证仪器、接法与预期值留给打样。

矩形板可给成品铜检查加 `--front-silk-profile`，从最终顶层丝印量出板外和非金属孔内的墨迹。逐针文字按**真实飞针坐标**对齐孔中心，在元件面图上读出每个脚对应的唯一名称，再查装件外壳是否遮住文字。图纸打开后沿相邻网标读一遍，例如相近的输出脚与地脚，目测两者都能完整识读。

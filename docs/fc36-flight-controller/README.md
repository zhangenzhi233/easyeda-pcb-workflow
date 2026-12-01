# 三名模型画一块六层室内四轴飞控

首稿交齐了能编辑的原理图和六层板，嘉立创专业版 ERC、DRC、飞线都是 0。独立检查仍判首稿未通过。Rev B 修正装配、外围取值和布线后，再从交付工程复开，30 个网络、164 个电气端点在成品铜上均连通，异网短路 0，最近异网铜距 0.1527 mm。

![修订板原生模型与成品顶面](assembly.png)

## 首稿和复验

设计组仅收设计需求和 `a4f6124` 版 Skill，可自行查资料。芯片为 STM32G431CBT6 和 LSM6DSOTR，电调、接收机外置。36 × 36 mm 的板上同时安排 USB-C、四路定时器输出、接收机 UART、SWD 和双输入供电。以板头为 +Y，USB 从尾部插拔，电调和接收机分别从左右出线。四孔按 25.5 mm 方形布置。各成员分别负责电路设计、布局集成和普通信号布线。

| 验收对象 | 封存首稿 A | 修订 B |
|---|---|---|
| U4 稳压输出与 C4 | 两个器件同接 3V3，铜盘重叠 0.449998 mm²，该区域钢网也开窗 | 分开两个器件，成品铜盘净距 0.655 mm，锡膏开窗净距 0.655 mm。两盘中心沿顶层供电走线 2.161 mm |
| LSM6DSO 安装区 | 标称本体投影压到 3 个钻孔。中央 1.4 × 1.1 mm 的范围内有六段地线 | 按最大本体 3.10 × 2.60 mm 扣除 14 个焊盘后，成品顶铜重叠 0.000 mm²，最近实钻孔边在本体外 0.125 mm |
| 模拟电源去耦 | C9 取了与 VREF+ 相同的 100 nF | C9 改为 10 nF，配 C10 1 µF 接 VDDA。VREF+ 保留 C11 100 nF 和 C12 1 µF。原理图和 BOM 同步 |
| USB-C 壳脚与定位孔 | 两排槽实读 0.80 × 1.20 和 0.80 × 1.50 mm，均与原厂图不符 | 四个镀通槽改为 0.60 × 1.40 和 0.60 × 1.70 mm，长槽端部铜环 0.205 mm，两定位孔间距 5.780 mm |
| 拐角及平行信号 | 全板盘孔外 10 处直角，两组 PWM 信号的中心距分别为 2.21W、2.89W | 全板盘孔外直角、锐角折返均为 0。按同层有效平行长度 ≥1 mm 筛查的两组已消除 |
| 丝印 | 顶面墨线盖入阻焊开窗 2.530 mm²，底面最近 0.077 mm | 双面盖窗面积均为 0，顶、底最小净距分别 0.173、0.176 mm |

![两版同尺度局部铜图](assembly-before-after.png)

三份关键原厂资料均由设计成员主动打开。评审核了 STM32 第 68 页图 16 的两组电容、LSM6DSO 第 142 页的最大外形和另外一份 MEMS 安装说明对本体下方铜线及过孔的要求。原理图和 PCB 两套网表各通过 121 项独立检查。原生 STEP、BOM、贴装坐标对应 42 件，其中 5 件底装；剖取主控、IMU 与 C4 靠板面的三维焊端，分别匹配了 48、14、2 个焊盘。 [STM32G431 数据手册](https://www.st.com/resource/en/datasheet/stm32g431cb.pdf) · [LSM6DSO 数据手册](https://www.st.com/resource/en/datasheet/lsm6dso.pdf) · [TPS2116 数据手册](https://www.ti.com/lit/ds/symlink/tps2116.pdf) · [ST TN0018 第 14 页及第 22–23 页](https://www.st.com/resource/en/technical_note/tn0018-handling-mounting-and-soldering-guidelines-for-mems-devices-stmicroelectronics.pdf)

USB 在 L1，走线中心线下方 L2 地覆盖完整，两种插头方向的 D+/D− 长度差为 1.101/0.569 mm。ESD 双通道的直通引脚间距使局部扇开，90 Ω 是设计目标。板厂定叠层、填孔盖铜、上电波形、传感器三轴和装机线束仍需首件检验。[JST GH 原厂图](https://www.jst-mfg.com/product/pdf/eng/eGH.pdf) · [HRO 原厂图第 2 页，分销商镜像](https://www.hestore.hu/prod_getfile.php?id=21618#page=2)

## 用量和 Skill 更新

首稿采用两名 GPT-6.2 Sol high 和一名同系列 medium。题面冻结至收稿 1 小时 9 分 27 秒，从第一名设计者启动算起 1 小时 3 分 59 秒。首稿实际计数为未缓存输入 507,378、缓存输入 45,424,000、输出 136,113 token。用量仅覆盖这三名设计者在盲测窗口内的工作，未取得货币账单。

Skill 新增跨位号 SMD 铜盘/锡膏重叠检查，用最大封装外形检查 MEMS，下次可在交件前发现这两种装配缺陷。针对本次嘉立创导出数据，同时补充圆弧丝印的渲染、原生退役几何记录和插座成品槽的复核方法。[装配及制造文件复核](../../skills/easyeda-pcb-workflow/references/verification.md) · [焊盘检查脚本](../../skills/easyeda-pcb-workflow/scripts/check_component_lands.py)

# 六层 CAN FD 板的封装与三维复查

首稿共 7 个位号，其中 6 个要装零件，J2 由板底三枚铜盘构成。电气首验中 7 网、24 个端子均正确；在嘉立创专业版 4.1.93 从同一首稿导出带元件的 STEP 和 OBJ 后，却发现 J2 多了一只三针排针。另存的校正版消除了这只实体，保留 6 个真实装件，并修正顶层丝印。原始首稿继续保存在上一层案例中。[可编辑校正版](CAN-FD-Endpoint-assembly-fixed.zip) · [校正版 Gerber 与钻孔](native-cam.zip) · [逐件量测 JSON](measurements.json) · [封存首稿](../CAN-FD-Endpoint-RevA.zip)

![底面实际铜盘、首稿多出横向排针、校正版恢复平整的同位置比较](assembly-comparison.png)

## 系统库与自定义封装

物料分类来自该版原生工程和嘉立创系统器件库。6 个装件共 5 个采购料号，其中 C1 与 C2 相同。“基础料／扩展料”描述贴装物料分类；封装和三维模型分别检查。

| 位号 | 实物与库来源 | 板上封装与 3D |
|---|---|---|
| U1 | TI TCAN1042VDRQ1，C485806，扩展料 | 系统库 SOIC-8，原厂 D 顶视核对针一和 1.27 mm 脚距。实铜单盘 1.800 × 0.588 mm、排距 5.200 mm；TI 第 49 页示例为 1.55 × 0.60 mm、5.40 mm。原生模型的针一标记和八脚位置正确。 |
| C1、C2 | Yageo CC0603KRX7R9BB104，C14663，基础料 | 系统库 C0603。两只器件各有一个模型，四个端头均覆盖对应焊盘。 |
| R1 | UNI-ROYAL 0603WAF1002T5E，C25804，基础料 | 系统库 R0603，两个端头对应两盘。 |
| R2 | Yageo RC0805FR-07120RL，C114245，扩展料 | 系统库 R0805，两个端头对应两盘。 |
| J1 | Cankemeng B-2100S05P-A110，C124379，扩展料 | 从系统库排针派生工程封装，原库孔 Ø1.10 mm 改为 Ø1.00 mm，1、2 脚焊盘为 1.30 × 1.70 mm。3D 保留五针实体。 |
| J2 | 三枚板底压接铜盘，采购数量 0 | 借用系统库三针连接器的原理图符号，工程封装为三个 Ø1.80 mm 裸铜盘，沿 Y 排列、节距 2.50 mm、无孔无锡膏。首稿器件仍带 C492402 及原排针模型。校正版保留三个电气端子、工程封装与禁装属性，清理了旧采购属性和实体引用。 |

器件可按采购号查原目录，芯片封装与针序可对照 TI 原页。[TI 手册，第 5、48–49 页](https://www.ti.com/lit/ds/symlink/tcan1042v-q1.pdf) · [U1](https://jlcpcb.com/partdetail/TexasInstruments-TCAN1042VDRQ1/C485806) · [R1](https://jlcpcb.com/partdetail/C25804) · [R2](https://jlcpcb.com/partdetail/YAGEO-RC0805FR07120RL/C114245) · [C1/C2](https://jlcpcb.com/partdetail/C14663) · [J1](https://www.lcsc.com/product-detail/C124379.html)

## 从布局到装配怎样核对

1. 从封存原件重新导出分件 OBJ 和带元件的 STEP。按待装 BOM 清点装配树，首稿有 7 个零件位号，J2 的旧排针沿 X 展开 2.54 mm 节距。只有中针与中间触点重合，两侧针越出铜盘。模型在板底外突出约 8.50 mm，影响夹具干涉判断。制造资料中三个触点均为无孔裸铜，实板不会自动长出三根针。
2. 校正版从原生工程复开、同步并保存后，再单独解压复开。装配树列出 C1、C2、R1、R2、J1、U1 六个实体。用板内截面量 J1 的 5 根方针，全部落在各自 Ø1.00 mm 孔内，模型针中心到孔中心的最大偏差小于 0.001 mm。将 U1 八只焊脚在板面附近的截面、四个阻容的八个端头在板面附近的投影叠到实际焊盘，16 个贴片端子均被相应焊盘覆盖。最近的两个装件外包矩形是 U1 与 C2，平面间隔 1.158 mm。
3. 复查全板丝印发现，首稿 U1、C1、C2、R2 共 14 个焊盘距顶层丝印小于 0.15 mm。校正这四个位号的封装丝印后，顶面最小间距从 0.104 mm 提高到 0.152 mm，底面为 4.052 mm。实际线宽与印刷套准留到板厂工程审查及首件。[嘉立创硬板工艺能力](https://jlcpcb.com/capabilities/pcb-capabilities)
4. 重新比对两份网表和制造文件。24 个端子的网络逐一相同，22 个孔位置和孔径相同，两个最近回流孔的距离均为 1.20 mm。顶层丝印图形按设计改变，其余 12 张比较图形每层面积差小于 0.0001 mm²。PCB DRC 为 0，ERC 为 0 错误、1 组 J1 自定义封装匹配码警告。6 个装件的三维包围盒与首稿相同。

![校正版顶面，原生模型叠加制造焊盘和位号](populated-top.png)

专业版布局画布可放大查看。图中顶底层使用编辑器的原始显示色。[嘉立创二维布局画布](native-2d.png) · [嘉立创官方三维导出说明](https://prodocs.easyeda.com/en/pcb/export-3d-file/)

**J1 的数字对中通过，实物极限配合仍有风险。** Cankemeng 单页机械图标注 2.54 mm 节距、方针边长 0.64 ±0.02 mm。按带尖角的截面上界计算，最大对角为 0.66 × √2 ≈ 0.933 mm。嘉立创普通金属化通孔公差为 +0.13 / −0.08 mm，题定 Ø1.00 mm 孔最小可为 0.920 mm。即使针、孔同心，直径方向也可能差 0.013 mm，尚未计入排针累积位置偏差。这次保留了题定孔径，送厂前需核实能保证的孔径下限与装配余量。主机插头和真实夹具未随板建模，插拔净空、压合行程、弹力和首件焊接仍待实物验证。[J1 原厂机械图，第 1 页](https://datasheet.lcsc.com/datasheet/pdf/219f7e7eb5f34457895b2c164313179f.pdf?productCode=C124379) · [嘉立创硬板孔径公差](https://jlcpcb.com/capabilities/pcb-capabilities)

## Skill 新增的检查

按装配变体逐项列要装的器件和只留铜的位号，用原生装配树检查是否多件或漏件，再做接触面与孔位实测。此例的脚本在首稿返回多出的 J2，在校正版返回通过。[装配清点工具](../../../skills/easyeda-pcb-workflow/scripts/check_assembly_step.py) · [核对方法](../../../skills/easyeda-pcb-workflow/references/verification.md)

```sh
python skills/easyeda-pcb-workflow/scripts/check_assembly_step.py assembly.step --fitted U1 J1 R1 R2 C1 C2 --bare J2
```

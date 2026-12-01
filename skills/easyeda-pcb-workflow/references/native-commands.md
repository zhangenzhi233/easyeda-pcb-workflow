# 从空目录画到原生工程

[原生会话工具](../scripts/native_session.py)只用 Python 标准库和已安装的嘉立创 EDA 专业版桌面客户端。以下 PowerShell 从自己的工程工作目录运行，按本机安装位置修改 `$tool`。把 `lceda-pro` 或 `easyeda-pro` 加入 PATH，或将 `EASYEDA_CLI` 指向本机安装的可执行文件。Windows 上打开着客户端时，可通过 `Get-Process -Name lceda-pro,easyeda-pro -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Path -Unique` 找实际路径。

```powershell
$tool = (Resolve-Path '../easyeda-pcb-workflow/scripts/native_session.py').Path
$edaPy = 'python'
$version = & $edaPy --version
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^Python 3') {
    # WindowsApps 占位程序可能返回 9009 和空输出。用本机已有的 uv 查离线解释器，也可直接填写已安装 Python 的绝对路径。
    $edaPy = (uv --cache-dir './.uv-cache' python find --offline)
    if ($LASTEXITCODE -ne 0 -or !$edaPy) { throw '需要可执行的本地 Python 3 路径' }
    & $edaPy --version
    if ($LASTEXITCODE -ne 0) { throw 'Python 版本检查失败' }
}
$reply = & $edaPy $tool init './DemoBoard'
if ($LASTEXITCODE -ne 0 -or !$reply) { throw "init 未返回工程，记录退出码 $LASTEXITCODE 并检查上方诊断" }
$start = $reply | ConvertFrom-Json
$sid = $start.sessionId
$page = $start.sheets[0].uuid
$board = $start.pcbs[0].uuid
if (!$sid -or !$page -or !$board) { throw '核对工程的会话、原理图页和 PCB 标识' }
```

`init` 从空目录写入本地 `.eprj3` 索引，客户端生成默认原理图页和 PCB，再返回工程路径、会话 ID、页面 UUID 和所属原理图 UUID。已有工程使用 `open './DemoBoard/DemoBoard.eprj3'`。一个工程有多页或多板时，按返回的名称和归属选目标。

把要执行的 JS 保存为 UTF-8 文件，用 `run` 在指定页面执行。它会打开标签、激活并等到 `ready`，再核对 UUID 和返回的标签 ID。下面这段 JS 在练习页生成一根可查询的电气导线。正式设计将坐标换为实际符号针端，随后用网表确认连通。

```js
const wire = await eda.sch_PrimitiveWire.create([400, 400, 450, 400], 'CHECK_POINT');
const saved = await eda.sch_Document.save();
if (!wire || !saved) throw Error('Wire creation or save failed');
return {id: wire.getState_PrimitiveId(), net: wire.getState_Net(), saved};
```

```powershell
& $edaPy $tool run $sid $page './wire.js'
```

下面的练习在新页放置一个公库电容，保存位号并读回实体针号和坐标。实际电路传入需求单确认的料号与位号。坐标采用当前原理图的 10 mil 单位。

```js
const {supplierId, ref, x, y} = __CLI__.args;
const hits = await eda.lib_Device.searchByProperties({supplierId}, undefined, undefined, undefined, 5, 1);
if (hits?.length !== 1) throw Error('Resolve the catalog part before placing it');
const libraryUuid = await eda.lib_LibrariesList.getSystemLibraryUuid();
const part = await eda.sch_PrimitiveComponent.create({libraryUuid, uuid: hits[0].uuid}, x, y);
const id = part.getState_PrimitiveId();
await eda.sch_PrimitiveComponent.modify(id, {designator: ref});
const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id);
const saved = await eda.sch_Document.save();
if (!saved || !pins.length) throw Error('No saved electrical part or pins');
return {id, ref, saved, pins: pins.map(p => ({n: p.pinNumber ?? p.getState_PinNumber?.(), x: p.x ?? p.getState_X?.(), y: p.y ?? p.getState_Y?.()}))};
```

将上段保存为 `place.js`，将 `{"supplierId":"C1523","ref":"C1","x":300,"y":300}` 保存为 `part.json`，执行 `& $edaPy $tool run $sid $page './place.js' --args-file './part.json'`。

项目在 PCB 页通过 `eda.pcb_Document.importChanges(schematicUuid,true)` 应用原理图变更，先核对源原理图和变更范围。该调用的参数为原理图容器 UUID，即 `$start.sheets[0].schematicUuid`。`run` 的目标仍是 PCB 页 UUID。用实际焊盘坐标布线，`eda.pcb_Document.save()` 返回 `true` 后再关闭。

```powershell
& $edaPy $tool close $sid
& $edaPy $tool export $start.path $page $board './native-evidence'
& $edaPy $tool audit './native-evidence'
```

`export` 从磁盘另开独立隐藏会话，生成 `schematic.enet`、`pcb.enet`、`schematic-erc.json`、`pcb-drc.json`、`gerber.zip` 和 `native-receipt.json`。每次使用新的证据目录。查看回执内的文档身份、实际错误数和文件指纹，再按位号、实体脚号、网络逐项比较两份 ENET，并在 CAM 中检查制造文件。

`audit` 可离线复核上一步生成的目录。它核对文件指纹、ERC 条目、DRC 实际状态与两份 ENET 的物理脚。缺文件会列出名称，检查报出问题会保留实际读数。退出 0 表示所选原生页的这些文件检查已通过。制造文件几何、手册针序及本板功能指标继续按[交付验收](verification.md)核对。使用其他原生导出流程时，以该流程的原始回执与同等逐针证据复核。

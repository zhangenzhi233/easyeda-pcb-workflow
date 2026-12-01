# /// script
# requires-python = ">=3.10"
# dependencies = ["gerbonara==1.6.3", "shapely==2.1.2"]
# ///
"""Project native straight tracks onto connected reference copper (millimetres).

Supports one EasyEDA Pro board, positive Gerber films and circular plated or
non-plated through holes. Unknown geometry is reported as review, never passed.
This is a geometric comparison, not a return-path, SI, or timing certification.
"""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys
import warnings
import zipfile

from review_routes import board_records, route_inventory
from check_silkscreen import read_layer, render_film


XY_TOLERANCE_MM = 0.002
CONTOUR_ERROR_MM = 0.0001  # render_film's maximum arc approximation error
G90_COMPATIBLE_MARKER = "METRIC,LZ,0000.000000"


def finite(value):
    if isinstance(value, bool):
        raise ValueError("布尔值不是有效几何数值")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("几何数据含非有限数值")
    return number


def net_axes(net_records):
    from shapely.geometry import LineString
    from shapely.ops import unary_union

    return {
        row["stack_position"]: unary_union([
            LineString((segment["start_mm"], segment["end_mm"]))
            for segment in row["straight_segments"]
        ]) for row in net_records["layers"]
    }


def native_routes(project, net, pcb):
    board, digest = board_records(project, pcb, inventory=True)
    table = route_inventory(board, [net])
    if table["status"] != "inspected":
        raise ValueError(f"{net} 含未计量对象、缺少原生端点或未找到直线，先用 --inventory-net 检查")
    positions = {row["layer_id"]: row["stack_position"] for row in table["native_copper_stack"]}
    if None in positions.values() or len(positions) not in (2, 4, 6):
        raise ValueError("只支持物理铜层次序明确的二、四、六层板")
    for kind, oid, obj in board["records"]:
        if kind == "VIA" and obj.get("viaType") != "NORMAL":
            raise ValueError("工程含非普通通孔，需按实际孔跨层范围复核")
        if kind == "LAYER_PHYS":
            layer = int(json.loads(oid)[1])
            if layer in positions:
                material = obj.get("material")
                if material not in (None, "") and str(material).lower() != "copper":
                    raise ValueError(f"铜层 {layer} 的材料不明确")
                finite(obj["zIndex"])
    if not table["nets"][net]["pins"]:
        raise ValueError(f"{net} 缺少原生物理脚分配")
    return board, table["nets"][net], positions, digest


def read_holes(archive):
    """Read only the verified EasyEDA metric, absolute, round-through format."""
    from gerbonara import ExcellonFile
    from gerbonara.utils import MM

    filenames = [name for name in archive.namelist() if name.upper().endswith((".DRL", ".XLN"))]
    if not filenames:
        raise ValueError("制造包内未识别钻孔文件")
    holes = {}
    for filename in filenames:
        text = archive.read(filename).decode("utf-8-sig")
        lines = {line.strip().upper() for line in text.splitlines()}
        name = Path(filename).name.upper()
        plated = ";TYPE=PLATED" in lines
        non_plated = ";TYPE=NON_PLATED" in lines
        prefix = "DRILL_PTH_THROUGH" if plated else "DRILL_NPTH_THROUGH"
        if plated == non_plated or not name.startswith(prefix):
            raise ValueError(f"钻孔文件镀铜状态或通孔类型不明：{filename}")
        if ("BLIND" in name or "BURIED" in name or "M48" not in lines
                or G90_COMPATIBLE_MARKER not in lines or "G90" not in lines
                or not text.rstrip().endswith(("M30", "M00"))):
            raise ValueError(f"钻孔格式超出已验证的嘉立创公制通孔输入：{filename}")
        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter("always")
            drills = ExcellonFile.from_string(text)
        notices = [str(w.message) for w in captured
                   if not issubclass(w.category, (DeprecationWarning, PendingDeprecationWarning))]
        unexpected = [notice for notice in notices
                      if "G90 header statement found after end of header" not in notice]
        if unexpected:
            raise ValueError(f"{filename} 解析告警：{unexpected}")
        for hit in drills.objects:
            if type(hit).__name__ != "Flash" or hit.unit is None or hit.tool.unit is None:
                raise ValueError(f"仅支持圆形通孔，槽孔/未知钻孔需复核：{filename}")
            xy = tuple(round(finite(hit.unit.convert_to(MM, value)), 6) for value in (hit.x, hit.y))
            diameter = finite(hit.tool.unit.convert_to(MM, hit.tool.diameter))
            if diameter <= 0:
                raise ValueError(f"孔径无效：{xy}")
            previous = holes.get(xy)
            if previous and (previous["plated"] != plated or abs(previous["diameter"] - diameter) > 0.00001):
                raise ValueError(f"同一钻孔的孔径或镀铜类型不一致：{xy}")
            holes[xy] = dict(xy=xy, diameter=diameter, plated=plated)
    return list(holes.values())


def copper_connectivity(films, holes):
    """Drill before finding islands; join islands only along real barrel contacts.

    A boundary-only chord/sliver from arc tessellation is not a contact. It must
    have positive wall length AND copper beyond the renderer's contour error.
    No global buffer is used to close gaps between separate copper islands.
    """
    from shapely import STRtree, get_parts, union_all
    from shapely.geometry import Point

    for hole in holes:
        # Sagitta is below 0.00001 mm, even for large mounting holes.
        radius = hole["diameter"] / 2
        segments = max(32, math.ceil(math.pi / (4 * math.acos(max(-1, 1 - min(0.00001 / radius, 1))))))
        hole["shape"] = Point(hole["xy"]).buffer(radius, quad_segs=segments)
    all_drills = union_all([hole["shape"] for hole in holes])
    islands = {}
    for layer, film in films.items():
        drilled = union_all(film).difference(all_drills)
        islands[layer] = list(get_parts(drilled)) if not drilled.is_empty else []
        if any(part.geom_type != "Polygon" or not part.is_valid for part in islands[layer]):
            raise ValueError(f"L{layer} 钻孔后铜岛不是有效多边形")
    trees = {layer: STRtree(parts) for layer, parts in islands.items()}
    parents = {(layer, index): (layer, index)
               for layer, parts in islands.items() for index in range(len(parts))}

    def root(node):
        while parents[node] != node:
            parents[node] = parents[parents[node]]
            node = parents[node]
        return node

    for hole in holes:
        hole["contacts"] = []
        if not hole["plated"]:
            continue
        shape = hole["shape"]
        wall = shape.boundary
        # Require material 0.3--0.6 um outside the wall; this rejects remnants
        # caused by two differently tessellated representations of the same arc.
        support = shape.buffer(6 * CONTOUR_ERROR_MM).difference(shape.buffer(3 * CONTOUR_ERROR_MM))
        for layer, tree in trees.items():
            for index in tree.query(shape, predicate="intersects"):
                index = int(index)
                island = islands[layer][index]
                contact = island.boundary.intersection(wall)
                if contact.length <= CONTOUR_ERROR_MM:
                    continue
                supported = island.intersection(support).intersection(contact.buffer(0.001))
                if supported.area <= 1e-8:
                    continue
                hole["contacts"].append((layer, index))
        contacts = hole["contacts"]
        if contacts:
            first = root(contacts[0])
            for node in contacts[1:]:
                parents[root(node)] = first

    def seed_root(layer, xy):
        point = Point(xy)
        hits = {(layer, int(index)) for index in trees[layer].query(point, predicate="intersects")}
        # A DIP probe is at the drilled centre, where no planar copper exists.
        for hole in holes:
            if hole["plated"] and point.distance(Point(hole["xy"])) <= XY_TOLERANCE_MM:
                hits.update(node for node in hole["contacts"] if node[0] == layer)
        roots = {root(hit) for hit in hits}
        if len(roots) != 1:
            raise ValueError(f"锚点 {xy} 在物理 L{layer} 命中 {len(roots)} 个实铜连通分量")
        return roots.pop()

    return islands, root, seed_root


def footprint_pads(project):
    raw = project.read_bytes()
    if project.suffix.lower() == ".epro2":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = [name for name in archive.namelist() if name.lower().endswith(".epru")]
            if len(names) != 1:
                raise ValueError("封装坐标核对要求唯一原生设计流")
            raw = archive.read(names[0])
    pads = {}
    current = None
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        header, payload = line.removesuffix("|").split("||", 1)
        head = json.loads(header)
        if head["type"] == "DOCHEAD":
            obj = json.loads(payload)
            current = obj["uuid"] if obj.get("docType") == "FOOTPRINT" else None
            if current is not None:
                if current in pads:
                    raise ValueError(f"封装 UUID 重复：{current}")
                pads[current] = {}
        elif current is not None and head["type"] == "PAD":
            if head["id"] in pads[current]:
                raise ValueError("原生封装焊盘 ID 重复")
            pads[current][head["id"]] = json.loads(payload)
    return pads


def native_pad_coordinates(board, net, footprints, resolved_aliases, only_pins=None):
    """Resolve actual footprint-pad centres, without fitting a CAM transform."""
    result = {}
    for kind, oid, obj in board["records"]:
        if kind != "PAD_NET" or obj.get("padNet") != net:
            continue
        key = json.loads(oid)
        component = board["components"][key[1]]
        names = board["designators"].get(key[1], set())
        if not names and component.get("attrs", {}).get("Designator"):
            names = {component["attrs"]["Designator"]}
        if len(names) != 1 or not next(iter(names), None):
            raise ValueError(f"需要独立核对器件位号：{oid}")
        name = f"{next(iter(names))}_{key[2]}"
        if only_pins is not None and name not in only_pins:
            continue
        if (len(key) != 4 or component.get("layerId") != 1 or component.get("isMirror")
                or component.get("footprintPrimitives") or component.get("pinSwap")):
            raise ValueError(f"{name} 使用镜像/底面/展开/换脚封装，需独立核对原生坐标")
        library_pads = footprints[component["attrs"]["FootprintName"]]
        pad = library_pads.get(key[3])
        if pad is None:
            # Library substitutions may keep the previous drawing-object ID.
            # Resolve a unique physical pad number and check its centre against CAM below.
            matches = [(pad_id, item) for pad_id, item in library_pads.items()
                       if str(item.get("num")) == str(key[2])]
            if len(matches) != 1:
                raise ValueError(f"{name} 对象 {key[3]} 未找到，同针号封装焊盘数为 {len(matches)}")
            actual_id, pad = matches[0]
            resolved_aliases.append(dict(pin=name, binding_id=key[3], footprint_pad_id=actual_id))
        if str(pad.get("num")) != str(key[2]) or pad.get("padType") not in ("NORMAL", "TEST"):
            raise ValueError(f"{name} 原生焊盘编号/类型未明确")
        pad_offset_mm = math.hypot(finite(pad.get("padOffsetX", 0)),
                                   finite(pad.get("padOffsetY", 0))) * 0.0254
        if pad_offset_mm > XY_TOLERANCE_MM:
            raise ValueError(f"{name} 焊盘偏移 {pad_offset_mm:.6f} mm 超出飞针对齐容差")
        angle = math.radians(finite(component["angle"]))
        x, y = finite(pad["centerX"]), finite(pad["centerY"])
        xy = ((finite(component["x"]) + x * math.cos(angle) - y * math.sin(angle)) * 0.0254,
              (finite(component["y"]) + x * math.sin(angle) + y * math.cos(angle)) * 0.0254)
        if name in result and math.dist(result[name], xy) > XY_TOLERANCE_MM:
            raise ValueError(f"{name} 含多个不同坐标的同号焊盘")
        result[name] = xy
    return result


def probe_rows(archive, net, ground, expected_pins):
    names = [name for name in archive.namelist() if Path(name).name == "FlyingProbeTesting.json"]
    if len(names) != 1:
        raise ValueError("要求唯一的独立飞针文件来确认信号和参考铜锚点")
    data = json.loads(archive.read(names[0]))
    factor = {"mil": 0.0254, "mm": 1.0}.get(data.get("lengthUnit"))
    if factor is None:
        raise ValueError(f"飞针坐标单位未识别：{data.get('lengthUnit')}")
    fields = data["pins"]["fields"]
    required = {"PIN_NAME", "PIN_X", "PIN_Y", "LAYER", "NET_NAME", "PIN_TYPE"}
    if len(set(fields)) != len(fields) or not required <= set(fields):
        raise ValueError("飞针列缺失或重复")
    out = {net: {}, ground: {}}
    for raw in data["pins"]["rows"]:
        if len(raw) != len(fields):
            raise ValueError("飞针行长度异常")
        row = dict(zip(fields, raw))
        which = row["NET_NAME"]
        if which not in out:
            continue
        if row["LAYER"] not in ("T", "B") or row["PIN_TYPE"] not in ("DIP", "SMD"):
            raise ValueError("飞针焊盘面或焊盘类型未识别")
        key = (row["PIN_NAME"], row["LAYER"])
        xy = (finite(row["PIN_X"]) * factor, finite(row["PIN_Y"]) * factor)
        if key in out[which] and math.dist(out[which][key], xy) > XY_TOLERANCE_MM:
            raise ValueError(f"同一位号焊盘有多个位置：{key}")
        out[which][key] = xy
    for which, expected in expected_pins.items():
        mismatch = {key[0] for key in out[which]} ^ set(expected)
        if mismatch or not expected:
            raise ValueError(f"{which} 原生焊盘与飞针不一致或为空，差异 {sorted(mismatch)}")
        for (name, side), xy in out[which].items():
            native = expected[name]
            if math.dist(native, xy) > XY_TOLERANCE_MM:
                raise ValueError(f"{name} 原生焊盘与飞针坐标不符：{native} / {xy} mm")
    return out


def clip_net_axes(axes, polys, ground, signal, refs, signal_holes=None):
    from shapely import get_parts, line_merge, set_precision, union_all

    result = {}
    for layer, axis in axes.items():
        if axis.is_empty:
            raise ValueError(f"L{layer} 的走线中心线为空")
        signal_area = union_all(polys[signal][layer])
        # Only barrels already proven connected on this layer may explain a
        # centreline inside a drill. NPTH and unrelated holes cannot hide breaks.
        if signal_holes:
            signal_area = signal_area.union(union_all(signal_holes.get(layer, [])))
        if axis.difference(signal_area.buffer(XY_TOLERANCE_MM)).length > 0.001:
            raise ValueError(f"L{layer} 原生中心线与信号实铜不符，需核源、单位与铜图形")
        outside = axis.difference(union_all(polys[ground][refs[layer]]))
        merged = line_merge(set_precision(outside, 0.00001))
        pieces = [part for part in get_parts(merged)
                  if part.geom_type == "LineString" and part.length > 0.00001]
        result[layer] = dict(
            route_layer=layer, ref_layer=refs[layer], total_mm=round(axis.length, 6),
            outside_reference_mm=round(outside.length, 6),
            longest_gap_mm=round(max((part.length for part in pieces), default=0), 6),
            gaps=[dict(start_mm=[round(value, 6) for value in part.coords[0]],
                       end_mm=[round(value, 6) for value in part.coords[-1]],
                       length_mm=round(part.length, 6)) for part in pieces])
    return result


def measure(project, cam, pcb, net, ground, ref_pairs, ground_seed):
    from shapely import get_parts

    if not net.strip() or not ground.strip() or net == ground:
        raise ValueError("信号与参考网络应分别指定非空的不同网络名")
    board, net_rows, positions, digest = native_routes(project, net, pcb)
    footprints = footprint_pads(project)
    resolved_aliases = []
    layer_pins = {which: native_pad_coordinates(board, which, footprints, resolved_aliases)
                  for which in (net, ground)}
    if hashlib.sha256(project.read_bytes()).hexdigest() != digest:
        raise ValueError("核对期间源文件有变化")
    axes = net_axes(net_rows)
    if None in axes or set(ref_pairs) != set(axes):
        raise ValueError(f"物理层映射应恰好覆盖全部走线层：{sorted(axes)}")
    copper_num = len(positions)
    if any(abs(route - ref) != 1 or route not in positions.values() or ref not in positions.values()
           for route, ref in ref_pairs.items()):
        raise ValueError("每一条中心线须明确相邻物理铜层，非相邻映射应另作回流判断")
    film_names = {1: ".GTL", copper_num: ".GBL"}
    film_names.update({layer: f".G{layer - 1}" for layer in range(2, copper_num)})
    cam_digest = hashlib.sha256(cam.read_bytes()).hexdigest()
    with zipfile.ZipFile(cam) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("制造包内文件名重复")
        actual_layers = {Path(name).suffix.upper() for name in names
                         if re.fullmatch(r"\.(GTL|GBL|G\d+)", Path(name).suffix.upper())}
        if actual_layers != set(film_names.values()):
            raise ValueError("制造包铜层数与原生叠层不一致")
        probe = probe_rows(archive, net, ground, layer_pins)
        films, ext_names = {}, {}
        for layer, extension in film_names.items():
            name, raw = read_layer(archive, extension)
            if re.search(r"%\s*(?:IPNEG|AB|SR\s*[XY])", raw, re.IGNORECASE):
                raise ValueError(f"{name} 含负片、光圈块或拼板，需独立 CAM 核对")
            copper, notices = render_film(raw)
            if notices:
                raise ValueError(f"{name} 解析告警：{notices}")
            if copper.is_empty:
                raise ValueError(f"{name} 是空铜层")
            parts = list(get_parts(copper))
            if any(part.geom_type != "Polygon" or not part.is_valid for part in parts):
                raise ValueError(f"{name} 铜区域含无法解析的图元")
            films[layer], ext_names[layer] = parts, name
        holes = read_holes(archive)
        films, root, seed_root = copper_connectivity(films, holes)

        def roots_for(which):
            return {name_side: seed_root(1 if name_side[1] == "T" else copper_num, xy)
                    for name_side, xy in probe[which].items()}

        ground_roots, signal_roots = roots_for(ground), roots_for(net)
        all_grounds = set(ground_roots.values())
        grounds = {base for (name, side), base in ground_roots.items()
                   if ground_seed is None or name == ground_seed}
        if len(grounds) != 1:
            raise ValueError(f"参考网选定锚点有 {len(grounds)} 个实铜连通分量，须用 --ground-pin 选择已核实地端")
        signals = set(signal_roots.values())
        if len(signals) != 1:
            raise ValueError(f"{net} 飞针端点落在 {len(signals)} 个不相连的实铜分量")
        if signals & all_grounds:
            raise ValueError(f"{net} 与 {ground} 的飞针锚点在制造铜中短接")
        bases = {ground: next(iter(grounds)), net: next(iter(signals))}
        polygons = {
            which: {layer: [part for index, part in enumerate(parts) if root((layer, index)) == base]
                    for layer, parts in films.items()} for which, base in bases.items()
        }
        signal_holes = {
            layer: [hole["shape"] for hole in holes if hole["plated"]
                    and any(node[0] == layer and root(node) == bases[net] for node in hole["contacts"])]
            for layer in films
        }
        protrusions = clip_net_axes(axes, polygons, ground, net, ref_pairs, signal_holes)
        sides = {1: "top", copper_num: "bottom"}
        for row in protrusions.values():
            row["route_side"] = sides.get(row["route_layer"], "inner")
            row["ref_side"] = sides.get(row["ref_layer"], "inner")
    if hashlib.sha256(cam.read_bytes()).hexdigest() != cam_digest:
        raise ValueError("核对期间制造包有变化")
    return dict(
        scope="straight_reference_projection", project_sha256=digest, gerber_sha256=cam_digest,
        pcb=board["title"], uuid=board["uuid"], net=net, reference_net=ground,
        reference_seed=ground_seed or "all exported reference pins",
        reference_components=len(all_grounds),
        unselected_reference_pins=sorted({name for (name, side), base in ground_roots.items()
                                        if base != bases[ground]}),
        plated_holes=sum(hole["plated"] for hole in holes),
        non_plated_holes=sum(not hole["plated"] for hole in holes),
        native_pins=sorted(layer_pins[net]),
        native_pin_centers_mm={name: [round(x, 6), round(y, 6)]
                               for name, (x, y) in sorted(layer_pins[net].items())},
        resolved_pad_aliases=resolved_aliases,
        per_layer=protrusions, cam_layers=ext_names,
        alignment_tolerance_mm=XY_TOLERANCE_MM,
        copper_arc_error_mm=CONTOUR_ERROR_MM, drill_arc_error_mm=0.00001,
        raw_gaps_include_own_antipads=True,
        note="原生焊盘/飞针/实铜中心线已同坐标核对；先扣全部实际孔，再按孔壁接触重建连通。"
             "仅投影选定地端实际连通铜；同名但未连通地铜不计覆盖。缺口包括自身孔与反焊盘。"
             "不测弧线、器件内部连接、回流质量或 SI/PI。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("gerber", type=Path)
    parser.add_argument("--net", required=True)
    parser.add_argument("--reference-net", default="GND")
    parser.add_argument("--reference", action="append", default=[], metavar="PHYS_ROUTE=PHYS_REF",
                        help="Physical copper layers from top to bottom; use once per route layer.")
    parser.add_argument("--pcb")
    parser.add_argument("--ground-pin", help="Independently verified ground seed in FlyingProbe naming, e.g. C7_2")
    args = parser.parse_args()
    try:
        pairs = {}
        for item in args.reference:
            route, ref = (int(value) for value in item.split("="))
            if route in pairs and pairs[route] != ref:
                raise ValueError(f"L{route} has two reference layers")
            pairs[route] = ref
        report = measure(args.project, args.gerber, args.pcb, args.net, args.reference_net, pairs, args.ground_pin)
        report["status"] = ("review" if any(row["outside_reference_mm"] > 0
                                           for row in report["per_layer"].values()) else "projected")
    except Exception as error:
        # Parser/topology packages have version-specific exceptions. A failure
        # must be machine-readable review, never a partial success or traceback.
        report = dict(status="review", error=f"{type(error).__name__}: {error}")
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report["status"] == "projected" else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    raise SystemExit(main())

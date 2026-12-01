# /// script
# requires-python = ">=3.10"
# dependencies = ["shapely==2.1.2"]
# ///
"""Locate same-net straight-track geometry worth inspecting in EasyEDA Pro. Read only."""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import zipfile


def board_records(path, selector, inventory=False):
    raw = path.read_bytes()
    content = raw
    if path.suffix.lower() == ".epro2":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith(".epru")]
            if len(names) != 1:
                raise ValueError("Expected one .epru design stream inside the project")
            content = archive.read(names[0])
    elif path.suffix.lower() not in {".epru", ".epcb2"}:
        raise ValueError("Choose a native .epro2, .epru or .epcb2")
    boards = []
    current = None
    for number, line in enumerate(io.StringIO(content.decode("utf-8-sig")), 1):
        if not line.strip():
            continue
        header, sep, payload = line.rstrip("\r\n").removesuffix("|").partition("||")
        if not sep:
            raise ValueError(f"Unrecognized native record at line {number}")
        head = json.loads(header)
        kind = head["type"]
        if kind == "DOCHEAD":
            doc = json.loads(payload)
            current = None
            if doc["docType"] == "PCB":
                current = {"uuid": doc["uuid"], "title": "", "records": [], "declared_nets": set(),
                           "designators": {}, "components": {}}
                pad_record_has_payload = {}
                geometric_record_has_payload = {}
                boards.append(current)
        elif current is not None:
            if kind == "META":
                current["title"] = json.loads(payload).get("title", "")
            elif inventory and kind == "NET":
                net_id = json.loads(head["id"])
                if not isinstance(net_id, list) or len(net_id) != 2 or not isinstance(net_id[1], str):
                    raise ValueError(f"Unrecognized native NET declaration {net_id!r}")
                if net_id[1]:
                    current["declared_nets"].add(net_id[1])
            elif kind in {"LAYER", "LAYER_PHYS", "LINE", "ARC", "POLY", "FILL", "VIA", "POUR"}:
                if kind in {"LINE","ARC","POLY","FILL","VIA","POUR"}:
                    key = (kind, head["id"])
                    has_body = bool(payload.strip())
                    if geometric_record_has_payload.setdefault(key, has_body) != has_body:
                        raise ValueError(f"Both retired and populated records exist for {key} at line {number}; compare the reopened design and CAM")
                    if not has_body:
                        continue
                current["records"].append((kind, head["id"], json.loads(payload)))
            elif inventory:
                # EasyEDA may emit an empty rule-selector record in a saved board.
                if kind == "RULE_SELECTOR" and not payload.strip():
                    continue
                if kind == "PAD_NET":
                    # An empty record on its own contains no physical assignment.
                    has_body = bool(payload.strip())
                    if pad_record_has_payload.setdefault(head["id"], has_body) != has_body:
                        raise ValueError(f"Conflicting empty and populated PAD_NET records at line {number}; reopen and check the current assignment")
                    if not has_body:
                        continue
                obj = json.loads(payload)
                if kind in {"ATTR", "COMPONENT"} and not isinstance(obj, dict):
                    raise ValueError(f"Unrecognized {kind} record at line {number}")
                if kind == "ATTR" and obj.get("key") == "Designator":
                    parent_id = obj.get("parentId")
                    if parent_id:
                        current["designators"].setdefault(parent_id, set()).add(obj.get("value"))
                elif kind == "COMPONENT":
                    current["components"][head["id"]] = obj
                if isinstance(obj, dict) and (obj.get("netName") or obj.get("padNet")):
                    current["records"].append((kind, head["id"], obj))
    matches = [b for b in boards if selector is None or selector in (b["uuid"], b["title"])]
    if len(matches) != 1:
        raise ValueError("Select one PCB by --pcb UUID or exact title. Available: " +
                         ", ".join(f"{b['title']} ({b['uuid']})" for b in boards))
    return matches[0], hashlib.sha256(raw).hexdigest()


def point_mm(body, end):
    x, y = (float(body[end + axis]) * .0254 for axis in ("X", "Y"))
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("Non-finite native coordinate")
    # 1 nm coordinates stabilize shared endpoints across serialization.
    return round(x, 6), round(y, 6)


def route_inventory(board, requested):
    """Inventory explicit segments and vias. No endpoint, reference-plane or timing inference."""
    records = board["records"]
    copper = {
        int(json.loads(oid)[1]): (obj.get("layerName") or obj["layerType"])
        for kind, oid, obj in records
        if kind == "LAYER" and obj.get("use") and obj.get("layerType") in {"TOP", "BOTTOM", "SIGNAL", "PLANE"}
    }
    stack_order = {}
    for kind, oid, obj in records:
        if kind != "LAYER_PHYS":
            continue
        layer_id = int(json.loads(oid)[1])
        material = obj.get("material")
        if str(material).lower() == "copper" or (layer_id in copper and material in (None, "")):
            # 4.1.93 saves valid typed copper layers with a null material field.
            copper.setdefault(layer_id, "")
            stack_order[layer_id] = obj.get("zIndex")
    if not copper:
        raise ValueError("No copper layer definitions found")

    order = {}
    if (set(copper) == set(stack_order)
            and all(type(z) in (int, float) and math.isfinite(z) for z in stack_order.values())
            and len(set(stack_order.values())) == len(stack_order)):
        ordered_ids = sorted(copper, key=stack_order.__getitem__)
        for pos, layer in enumerate(ordered_ids, 1):
            order[layer] = pos

    result = {}
    for net in dict.fromkeys(requested):
        per_layer = {}
        all_vias = []
        pads = []
        incomplete = []
        found = net in board["declared_nets"]
        for kind, oid, obj in records:
            if (obj.get("padNet") if kind == "PAD_NET" else obj.get("netName")) != net:
                continue
            found = True
            layer = obj.get("layerId")
            if kind == "PAD_NET":
                key = json.loads(oid)
                if not isinstance(key, list) or len(key) < 3 or key[:1] != ["PAD_NET"]:
                    raise ValueError(f"Unexpected PAD_NET key {oid}")
                component_id, pad_number = key[1:3]
                component = board["components"].get(component_id)
                refs = board["designators"].get(component_id, set())
                if component and not refs and component.get("attrs", {}).get("Designator"):
                    refs = {component["attrs"]["Designator"]}
                valid_ref = (len(refs) == 1 and next(iter(refs), None) and component is not None)
                ref = next(iter(refs)) if valid_ref else None
                if board["components"].get(key[1], {}).get("pinSwap"):
                    incomplete.append(dict(kind="pin_swap_mapping", id=oid, layer_id=None))
                if not valid_ref or pad_number is None or not str(pad_number).strip():
                    incomplete.append(dict(kind="unresolved_pin", id=oid, layer_id=None))
                pads.append(dict(ref=ref, pin=str(pad_number), component=component_id,
                                 native_record=oid))
            elif kind == "VIA":
                via = dict(id=oid, xy_mm=point_mm(obj, "center"), via_type=obj.get("viaType"))
                for attr in ("startLayerId", "endLayerId", "beginLayerId"):
                    if attr in obj:
                        via[attr] = obj[attr]
                all_vias.append(via)
            elif kind == "LINE" and layer in copper:
                start, end = point_mm(obj, "start"), point_mm(obj, "end")
                width = float(obj["width"]) * .0254
                if not math.isfinite(width) or width <= 0:
                    raise ValueError(f"Invalid native track width for {net}, {oid}")
                item = per_layer.setdefault(layer, dict(
                    layer_id=layer, native_layer_name=copper[layer], stack_position=order.get(layer),
                    straight_length_mm=0.0, straight_segments=[]))
                if start == end:
                    incomplete.append(dict(kind="zero_length_segment", id=oid, layer_id=layer))
                item["straight_length_mm"] += math.dist(start, end)
                item["straight_segments"].append(dict(
                    id=oid, start_mm=start, end_mm=end, width_mm=round(width, 6)))
            else:
                # Arcs, pours, custom conductive geometry, and unknown layer IDs need CAM review.
                incomplete.append(dict(kind=kind, id=oid, layer_id=layer))

        for item in per_layer.values():
            item["straight_length_mm"] = round(item["straight_length_mm"], 6)
            item["segment_count"] = len(item["straight_segments"])
        status = "inspected" if order and per_layer and pads and not incomplete else "review"
        result[net] = dict(status=status, known_net=found, pad_net_records=len(pads), pins=pads,
                           layers=list(per_layer.values()), vias=all_vias, unmeasured_objects=incomplete)
    status = "inspected" if all(v["status"] == "inspected" for v in result.values()) else "review"
    return dict(status=status, nets=result, native_copper_stack=[
        dict(layer_id=layer, native_layer_name=copper[layer], stack_position=order.get(layer))
        for layer in sorted(copper, key=lambda i: order.get(i, i))])


def scan(board, short_mm):
    from shapely import STRtree
    from shapely.geometry import LineString
    records = board["records"]
    layers = {}
    for kind, name, values in records:
        if kind == "LAYER_PHYS" and str(values.get("material", "")).lower() == "copper":
            layers[int(json.loads(name)[1])] = True
        elif kind == "LAYER" and values.get("use") and values.get("layerType") in {"TOP", "BOTTOM", "SIGNAL", "PLANE"}:
            layers[int(json.loads(name)[1])] = True
    if not layers:
        raise ValueError("Cannot identify copper layers from this board's layer records")
    grouped = defaultdict(list)
    skipped = Counter()
    findings = []
    def note(kind, net, layer, xy, ids, **extra):
        findings.append(dict(kind=kind, net=net, layer=layer, at_mm=list(xy), objects=sorted(ids), **extra))
    for kind, oid, b in records:
        layer = b.get("layerId")
        if layer not in layers:
            continue
        net = b.get("netName")
        if kind == "LINE" and not net:
            skipped["unassigned_copper_line"] += 1
        elif kind == "LINE":
            a, z = point_mm(b, "start"), point_mm(b, "end")
            if a == z:
                note("zero_length", net, layer, a, [oid])
            else:
                grouped[net, layer].append((oid, a, z))
        elif kind in {"ARC", "POLY", "FILL"} and net:
            skipped[kind] += 1
    if not grouped:
        raise ValueError("No explicitly net-assigned straight copper tracks found")
    junctions = Counter()
    for (net, layer), tracks in grouped.items():
        ends = defaultdict(list)
        shapes = []
        for i, (_, a, b) in enumerate(tracks):
            ends[a].append((i, b))
            ends[b].append((i, a))
            shapes.append(LineString((a, b)))
        tree = STRtree(shapes)
        interior_contacts = set()
        overlaps = set()
        for i, shape in enumerate(shapes):
            for j in tree.query(shape, predicate="intersects"):
                j = int(j)
                if j <= i:
                    continue
                intersection = shape.intersection(shapes[j])
                if intersection.length > 1e-6:
                    pair = sorted((tracks[i][0], tracks[j][0]))
                    note("overlap", net, layer, intersection.interpolate(.5, normalized=True).coords[0],
                         pair, overlap_mm=round(intersection.length, 6))
                    overlaps.add((i, j))
                elif intersection.geom_type == "Point":
                    xy = tuple(round(v, 6) for v in intersection.coords[0])
                    if xy not in tracks[i][1:] or xy not in tracks[j][1:]:
                        interior_contacts.add(xy)
        junctions["mid_track_contacts"] += len(interior_contacts)
        for xy, adjacent in ends.items():
            if xy in interior_contacts:
                continue
            if len(adjacent) > 2:
                junctions["shared_endpoint_branches"] += 1
            if len(adjacent) != 2:
                continue
            (i, a), (j, b) = adjacent
            if (min(i,j), max(i,j)) in overlaps:
                continue
            u = (a[0] - xy[0], a[1] - xy[1])
            v = (b[0] - xy[0], b[1] - xy[1])
            angle = math.degrees(math.atan2(abs(u[0]*v[1] - u[1]*v[0]), u[0]*v[0] + u[1]*v[1]))
            leg = min(math.dist(a, xy), math.dist(b, xy))
            if angle < 88:
                reason = "acute_return"
            elif angle <= 92:
                reason = "right_angle"
            elif short_mm and leg < short_mm and angle < 179:
                reason = "short_leg"
            else:
                continue
            note(reason, net, layer, xy, [tracks[i][0], tracks[j][0]], angle_deg=round(angle, 2), shorter_leg_mm=round(leg, 5))
    return dict(status="inspected", pcb=board["title"], uuid=board["uuid"], copper_layers=sorted(layers),
                assigned_straight_segments=sum(len(t) for t in grouped.values()), named_track_nets=len({k[0] for k in grouped}),
                unanalysed_copper_objects=dict(skipped), junctions=dict(junctions), counts=dict(Counter(f["kind"] for f in findings)),
                candidates=findings, scope="Straight-track centerlines only, including pad and via locations. Confirm pads, branches, arcs, pours and electrical behavior in native CAD and CAM.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("--pcb", help="Exact PCB document UUID or title in a multi-board project")
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--short-mm", type=float, help="Additionally list bends below this shorter-leg length in mm")
    modes.add_argument("--inventory-net", action="append", metavar="NET", help=(
        "Report every named net's native straight tracks and vias per layer (repeatable). "
        "This mode inventories geometry; it does not check connectivity or reference planes."))
    cli.add_argument("--fail-on-findings", action="store_true",
                     help="Exit 1 if the geometry scan lists candidates, or 2 if it could not inspect the board")
    args = cli.parse_args()
    if args.fail_on_findings and args.inventory_net:
        cli.error("--fail-on-findings applies to the geometry scan")
    try:
        if args.short_mm is not None and (not math.isfinite(args.short_mm) or args.short_mm <= 0):
            raise ValueError("--short-mm must be a positive finite distance")
        inventory = bool(args.inventory_net)
        board, digest = board_records(args.project, args.pcb, inventory=inventory)
        if inventory:
            if not all(net.strip() for net in args.inventory_net):
                raise ValueError("--inventory-net needs an exact, nonempty network name")
            report = route_inventory(board, args.inventory_net)
            report["pcb"] = board["title"]
            report["uuid"] = board["uuid"]
            report["scope"] = ("Native straight-track centerline lengths only. Match branches and layer transitions "
                               "to the final copper and drill data. Vias and filled copper are not measured lengths.")
        else:
            report = scan(board, args.short_mm)
        report["input_sha256"] = digest
    except (ImportError, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, zipfile.BadZipFile) as exc:
        report = dict(status="review", error=str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "inspected":
        return 2
    if args.fail_on_findings and report["candidates"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())


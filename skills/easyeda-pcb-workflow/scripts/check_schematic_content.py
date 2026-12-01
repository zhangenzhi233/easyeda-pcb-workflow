"""Inventory schematic-page objects. This is a content check, not an ERC or netlist export.

Usage: python check_schematic_content.py board.epro2 --expect J1,U1 --output report.json
Inputs: EasyEDA Pro v2 record-stream .epro2, .epru, .esch2; KiCad legacy v4 .sch.
Exit 0: electrical objects observed, requested references present. 1: negative finding.
Exit 2: unsupported, incomplete, or ambiguous scope. Uses only the Python standard library.
"""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import re
import sys
from zipfile import BadZipFile, ZipFile


def digest(data):
    return sha256(data).hexdigest()


def page(title, uid, source, first, last, data):
    return {
        "title": title, "id": uid, "source": source, "lines": [first, last],
        "sha256": digest(data), "counts": {
            "component_instances": 0, "wire_objects": 0, "wire_segments": 0,
            "wire_net_labels": 0, "electrical_labels_or_ports": 0, "notes": 0,
        },
        "references": [], "net_names": {}, "review": [],
    }


def finalize_page(result):
    counts = result["counts"]
    components = counts["component_instances"] > 0
    net_objects = bool(counts["wire_segments"] or counts["electrical_labels_or_ports"])
    if components and net_objects:
        content = "components_and_net_objects"
    elif components:
        content = "components_only"
    elif net_objects:
        content = "net_objects_only"
    elif counts["notes"]:
        content = "notes_without_recognized_electrical_objects"
    else:
        content = "no_recognized_electrical_objects"
    result["content"] = content
    result["references"].sort()
    return result


def valid_coords(*values):
    return all(type(x) in (int, float) and math.isfinite(x) for x in values)


def easy_page(info, objects, symbols):
    result = page(info["title"], info["id"], info["source"], info["first"],
                  info["last"], info["bytes"])
    counts, refs = result["counts"], result["references"]
    by_type = defaultdict(dict)
    for (kind, uid), obj in objects.items():
        by_type[kind][uid] = obj
    attributes = defaultdict(dict)
    for obj in by_type["ATTR"].values():
        if obj.get("parentId") and isinstance(obj.get("key"), str):
            attributes[obj["parentId"]][obj["key"]] = obj.get("value")
    wires = by_type["WIRE"]
    live_wires = set()
    for segment in by_type["LINE"].values():
        parent = segment.get("lineGroup")
        if parent not in wires:
            continue
        coords = [segment.get(k) for k in ("startX", "startY", "endX", "endY")]
        if valid_coords(*coords) and coords[:2] != coords[2:]:
            counts["wire_segments"] += 1
            live_wires.add(parent)
    counts["wire_objects"] = len(wires)
    names = Counter()
    for uid in live_wires:
        name = attributes[uid].get("NET")
        if isinstance(name, str) and name.strip():
            counts["wire_net_labels"] += 1
            names[name] += 1
    if set(wires) - live_wires:
        result["review"].append({"wire_without_recognized_segment": sorted(set(wires) - live_wires)})
    counts["notes"] = len(by_type["TEXT"])
    for uid, instance in by_type["COMPONENT"].items():
        props = dict(instance.get("attrs") or {})
        props.update(attributes[uid])
        kind, has_pins = symbols.get(props.get("Symbol"), (None, False))
        ref = props.get("Designator")
        if not valid_coords(instance.get("x"), instance.get("y")):
            result["review"].append({"unplaced_component": uid})
        elif kind == 20 and not has_pins and {"Size", "Title", "Sheet"} <= props.keys():
            # KiCad-to-Pro imports can place a pinless page border as a COMPONENT.
            result.setdefault("excluded_sheet_frames", []).append(
                {"object_id": uid, "symbol": props.get("Symbol"), "symbol_kind": kind})
        elif kind in (18, 19):
            name = props.get("Global Net Name") or props.get("Name")
            if isinstance(name, str) and name.strip() and has_pins:
                counts["electrical_labels_or_ports"] += 1
                names[name] += 1
            else:
                result["review"].append({"unresolved_net_symbol": uid})
        elif kind == 2 and has_pins:
            counts["component_instances"] += 1
            if isinstance(ref, str) and ref.strip():
                refs.append(ref)
        else:
            result["review"].append({"unresolved_component": uid, "designator": ref,
                                     "symbol": props.get("Symbol"), "symbol_kind": kind})
    known = {"META", "CANVAS", "TEXT", "POLY", "LINE", "WIRE", "ATTR", "COMPONENT",
             "ELE_PLACEHOLDER"}
    unknown = {k: len(v) for k, v in by_type.items() if k not in known and v}
    if unknown:
        result["review"].append({"unclassified_page_record_types": unknown})
    result["net_names"] = dict(sorted(names.items()))
    return finalize_page(result)


def easy_stream(raw, name):
    # Only SCH_PAGE is an instantiated schematic page. Other documents can have
    # the same record names. Symbol PIN/META are used solely to classify a placement.
    sheets, symbols, sections = [], {}, Counter()
    scope = uid = None
    records = {}
    raw_lines = raw.splitlines(keepends=True)
    first = 1

    def finish(end):
        if scope == "SYMBOL":
            meta = records.get(("META", "META"), {})
            symbols[uid] = (meta.get("docType"), any(k == "PIN" for k, _ in records))
        elif scope == "SCH_PAGE":
            meta = records.get(("META", "META"), {})
            sheets.append(({"title": meta.get("title"), "id": uid, "source": name,
                            "first": first, "last": end, "bytes": b"".join(raw_lines[first-1:end])},
                           records))

    for i, line in enumerate(raw_lines, 1):
        if not line.strip():
            continue
        try:
            header, payload = line.decode("utf-8-sig").rstrip("\r\n").split("||", 1)
            head = json.loads(header)
            kind = head["type"]
            if kind != "DOCHEAD" and scope is None:
                raise ValueError("record before DOCHEAD")
            if kind != "DOCHEAD" and scope != "SCH_PAGE" and not (
                    scope == "SYMBOL" and kind in ("META", "PIN")):
                continue
            payload = payload.removesuffix("|")
            body = json.loads(payload) if payload else None
            if body is not None and not isinstance(body, dict):
                raise ValueError("unrecognized record payload")
            if kind == "DOCHEAD":
                finish(i - 1)
                scope, uid = body["docType"], body["uuid"]
                sections[scope] += 1
                records, first = {}, i
            else:
                key = (kind, head["id"])
                if body is None:
                    records.pop(key, None)  # Empty payload is a native deletion record.
                else:
                    records[key] = body
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{name} line {i}: {exc}") from exc
    finish(len(raw_lines))
    if not sheets:
        raise ValueError("No SCH_PAGE document found in the record stream")
    if len({s["id"] for s, _ in sheets}) != len(sheets):
        raise ValueError("Duplicate SCH_PAGE UUIDs in stream; stacked revisions need native review")
    return [easy_page(s, objects, symbols) for s, objects in sheets], dict(sections)


def kicad_page(data, name):
    lines = data.decode("utf-8-sig").splitlines()
    if not lines or lines[0].strip() != "EESchema Schematic File Version 4":
        raise ValueError("Supported KiCad legacy header is EESchema Schematic File Version 4")
    if not lines[-1].strip() == "$EndSCHEMATC":
        raise ValueError("Missing end of schematic")
    result = page(None, None, name, 1, len(lines), data)
    counts, names = result["counts"], Counter()
    i = 1
    while i < len(lines) - 1:
        line = lines[i].strip()
        if line.startswith("$Descr ") or line in ("$Comp", "$Sheet", "$Bitmap"):
            closing = {"$Comp": "$EndComp", "$Sheet": "$EndSheet", "$Bitmap": "$EndBitmap"}.get(
                line, "$EndDescr")
            try:
                end = lines.index(closing, i + 1)
            except ValueError:
                raise ValueError(f"line {i+1}: missing {closing}") from None
            body = [s.strip() for s in lines[i+1:end]]
            if line == "$Comp":
                lib = next((s.split() for s in body if s.startswith("L ")), [])
                placed = any(re.fullmatch(r"P\s+-?\d+\s+-?\d+", s) for s in body)
                if len(lib) == 3 and placed:
                    if lib[2].startswith("#") and lib[0] == "L" and lib[1].startswith("power:"):
                        if lib[1].split(":", 1)[1] == "PWR_FLAG":
                            counts["power_flags"] = counts.get("power_flags", 0) + 1
                        else:
                            counts["electrical_labels_or_ports"] += 1
                            names[lib[1].split(":", 1)[1]] += 1
                    elif lib[2].startswith("#"):
                        result["review"].append({"unclassified_virtual_symbol": lib[1], "line": i+1})
                    else:
                        counts["component_instances"] += 1
                        fields = [re.match(r'^F\s+0\s+"([^"]+)"', s) for s in body]
                        ref = next((m.group(1) for m in fields if m), lib[2])
                        result["references"].append(ref)
                        if ref != lib[2] or any(s.startswith("AR ") for s in body):
                            result["review"].append({"hierarchical_or_conflicting_reference": lib[2],
                                                     "line": i+1})
                else:
                    result["review"].append({"malformed_component": i+1})
            elif line == "$Sheet":
                result["review"].append({"hierarchical_subsheet": next(
                    (s for s in body if s.startswith("F1 ")), None), "line": i+1,
                    "scope": "only the supplied page was scanned"})
            elif line.startswith("$Descr "):
                result["title"] = next((s[7:-1] for s in body if s.startswith('Title "')), None)
            i = end + 1
            continue
        if re.fullmatch(r"Wire\s+Wire\s+Line", line):
            points = lines[i+1].split()
            if (len(points) == 4 and all(re.fullmatch(r"-?\d+", v) for v in points)
                    and tuple(map(int, points[:2])) != tuple(map(int, points[2:]))):
                counts["wire_objects"] += 1
                counts["wire_segments"] += 1
            else:
                result["review"].append({"invalid_wire": i+1})
            i += 2
            continue
        if line.startswith("Text "):
            kind = line.split()[1]
            value = lines[i+1].strip()
            if kind == "Notes":
                counts["notes"] += 1
            elif kind in ("Label", "GLabel", "HLabel"):
                if len(line.split()) >= 4 and all(re.fullmatch(r"-?\d+", v) for v in line.split()[2:4]) and value and i+1 < len(lines)-1:
                    counts["electrical_labels_or_ports"] += 1
                    names[value] += 1
                else:
                    result["review"].append({"malformed_net_label": i+1})
            else:
                result["review"].append({"unknown_text_record": line, "line": i+1})
            i += 2
            continue
        if line.startswith(("Wire Bus ", "Entry ", "BusAlias ")):
            result["review"].append({"bus_requires_manual_review": i+1})
        i += 1
    result["net_names"] = dict(sorted(names.items()))
    return finalize_page(result)


def inspect(path, expected, exact=False):
    report = {"file": str(path), "sha256": None, "format": None, "pages": [], "expected_refs": sorted(expected),
              "status": "review", "scope": "Source-page object inventory only. Counts establish presence. "
              "Pin attachment, same-name electrical continuity, native reopening and ERC need independent checks."}
    try:
        data = path.read_bytes()
        report["sha256"] = digest(data)
        suffix = path.suffix.lower()
        if suffix == ".sch":
            report["format"] = "KiCad legacy v4 single page"
            report["pages"] = [kicad_page(data, path.name)]
        elif suffix in (".epro2", ".epru", ".esch2"):
            report["format"] = "EasyEDA Pro v2 record stream"
            source = path.name
            if suffix == ".epro2":
                with ZipFile(BytesIO(data)) as archive:
                    streams = [s for s in archive.infolist() if s.filename.lower().endswith(".epru")]
                    if len(streams) != 1:
                        raise ValueError("Expected exactly one .epru member in the native archive")
                    source, data = streams[0].filename, archive.read(streams[0])
            report["stream_sha256"] = digest(data)
            report["pages"], report["document_types"] = easy_stream(data, source)
        else:
            raise ValueError("Unsupported format; use native editor or a supported unmodified source")
    except (OSError, ValueError, KeyError, TypeError, BadZipFile) as exc:
        report["review"] = [str(exc)]
        return report, 2
    pages = report["pages"]
    seen = {ref for p in pages for ref in p["references"]}
    missing = sorted(expected - seen)
    report["expected_refs_not_observed"] = missing
    if exact:
        report["unexpected_refs_observed"] = sorted(seen - expected)
    components = any(p["counts"]["component_instances"] for p in pages)
    connections = any(p["counts"]["wire_segments"] or p["counts"]["electrical_labels_or_ports"] for p in pages)
    report["connection_objects_observed"] = connections
    if exact and report["unexpected_refs_observed"]:
        report["status"] = "unexpected_electrical_refs"
        return report, 1
    if any(p["review"] for p in pages):
        return report, 2
    if missing:
        report["status"] = "missing_expected_refs"
        return report, 1
    if not components and not connections:
        report["status"] = "no_electrical_objects_observed"
        return report, 1
    if not connections or not components:
        report["status"] = "review"
        report["review"] = [
            "Components alone or connection objects alone cannot establish the circuit. "
            "Check the selected pages, then inspect a native netlist for actual pin membership."
        ]
        return report, 2
    report["status"] = "electrical_objects_observed"
    return report, 0


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("source", type=Path)
    args.add_argument("--expect", action="append", default=[], help="comma-separated expected references; repeatable")
    args.add_argument("--exact", action="store_true", help="the expected list covers all electrical references, including intentional DNP parts")
    args.add_argument("--output", type=Path, help="write UTF-8 JSON here instead of stdout")
    opts = args.parse_args()
    refs = {r.strip() for group in opts.expect for r in group.split(",") if r.strip()}
    if opts.exact and not refs:
        args.error("--exact needs the complete electrical reference list in --expect")
    report, status = inspect(opts.source, refs, exact=opts.exact)
    result = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if opts.output:
        opts.output.write_text(result, encoding="utf-8")
    else:
        print(result, end="")
    return status


if __name__ == "__main__":
    sys.exit(main())

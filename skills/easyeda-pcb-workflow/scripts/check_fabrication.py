# /// script
# requires-python = ">=3.10"
# dependencies = ["gerbonara==1.6.3", "shapely==2.1.2"]
# ///
"""Measure a single-board Gerber/Excellon ZIP or flat directory against drawing requirements.

Coordinates supplied to --hole are millimetres relative to the lower-left of
the finished outline's bounding box in the top view. A pass covers only the
checks listed in the JSON report. Use together with check_silkscreen.py.
"""
import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import replace
from functools import partial
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import warnings
import zipfile

EXTENSIONS = {
    ".gtl": "copper.top", ".gbl": "copper.bottom",
    ".gts": "mask.top", ".gbs": "mask.bottom",
    ".gto": "silk.top", ".gbo": "silk.bottom",
    ".gko": "outline", ".gdd": "aux", ".gtp": "aux", ".gbp": "aux",
}
FORMAT = re.compile(r"%\s*FS([LTD]?)([AI]?)X(\d)(\d)Y(\d)(\d)\s*\*\s*%", re.I)
END = re.compile(r"(?:^|(?<=[*%]))\s*M0?2\s*\*", re.I)
ATTR = re.compile(r"(?:%\s*|G04\s+#@!\s*)TF\.FileFunction,([^*%\r\n]+)", re.I)
DRILL_ATTR = re.compile(r"^\s*;\s*(?:#@!\s*)?TF\.FileFunction,(NonPlated|Plated),", re.I | re.M)
PLATING = {"PLATED": "PTH", "NON_PLATED": "NPTH", "NONPLATED": "NPTH"}


def row(check, status, **details):
    return dict(check=check, status=status, **details)


def parse_file(parser, text):
    with warnings.catch_warnings(record=True) as notices:
        warnings.simplefilter("always")
        parsed = parser.from_string(text)
    notes = sorted({str(w.message) for w in notices
                    if not issubclass(w.category, (DeprecationWarning, PendingDeprecationWarning))})
    return parsed, notes


def gerber_role(name, text):
    """Prefer a file-function declaration. Only known extensions or names identify a legacy film."""
    match = ATTR.search(text)
    if match:
        fields = [v.strip().lower() for v in match[1].split(",")]
        function = fields[0]
        if function == "profile":
            return "outline"
        side = next(({"top": "top", "bot": "bottom", "bottom": "bottom"}[v]
                     for v in fields[1:] if v in ("top", "bot", "bottom")), None)
        if function == "copper":
            if side:
                return "copper." + side
            if len(fields) >= 3 and fields[2] == "inr" and re.fullmatch(r"l[2-9]\d*|l1\d+", fields[1]):
                return f"copper.inner.{int(fields[1][1:]) - 1}"
        if function in ("soldermask", "legend") and side:
            return ("mask." if function == "soldermask" else "silk.") + side
        if function in ("paste", "glue", "assemblydrawing", "drillmap", "fabricationdrawing",
                        "component", "carbonmask", "peelablemask"):
            return "aux"
        return "unknown"
    path = Path(name.lower())
    if (path.name == "gerber_documentlayer.gdl"
            and re.search(r"^G04 Layer:\s*DocumentLayer\*\s*$", text, re.I | re.M)
            and re.search(r"^G04 EasyEDA Pro v", text, re.I | re.M)
            and re.search(r"^G04 Copper Areas:\s*0\*\s*$", text, re.I | re.M)):
        return "aux"
    if path.suffix in EXTENSIONS:
        return EXTENSIONS[path.suffix]
    if match := re.fullmatch(r"\.g([1-9]\d*)", path.suffix):
        return "copper.inner." + match[1]
    if re.search(r"edge[._ -]?cuts|board[._ -]?outline|(?:^|[._ -])profile(?:$|[._ -])", path.stem):
        return "outline"
    if match := re.search(r"(?:^|[._ -])([fb])[._ -](cu|mask|silkscreen|silks|paste)$", path.stem):
        kind = {"cu": "copper", "mask": "mask", "silkscreen": "silk", "silks": "silk", "paste": "aux"}[match[2]]
        return "aux" if kind == "aux" else kind + (".top" if match[1] == "f" else ".bottom")
    return "unknown"


def gerber_units(text):
    units = set(re.findall(r"%\s*MO(MM|IN)\s*\*\s*%", text.upper()))
    formats = set(FORMAT.findall(text.upper()))
    if len(units) != 1 or len(formats) != 1:
        raise ValueError("missing or conflicting explicit Gerber MO/FS declarations")
    zero, notation, xi, xd, yi, yd = formats.pop()
    if (xi, xd) != (yi, yd) or notation != "A" or zero not in ("L", "T"):
        raise ValueError("requires equal X/Y digit formats and absolute leading/trailing-zero coordinates")
    if re.search(r"%\s*(?:IPNEG|SR\s*[XY]|AB\s*D)|(?:^|(?<=[*%]))\s*(?:G9[1]|G7[01])\s*\*", text, re.I):
        raise ValueError("image inversion, panel repetition, aperture blocks or mixed/legacy coordinate modes require CAM review")
    return dict(declared_unit=units.pop().upper(), integer_digits=int(xi), decimal_digits=int(xd),
                zero_omission={"L": "leading", "T": "trailing"}[zero])


def gerber_end(text, name):
    comments = re.compile(r"G0?4[^*]*\*", re.I)
    # Preserve offsets: a marker printed inside G04 is only comment text.
    scan = comments.sub(lambda m: " " * (len(m[0])-1) + "*", text)
    ends = list(END.finditer(scan))
    clean = len(ends) == 1 and not text[ends[0].end():].strip()
    # Read only the terminated prefix for diagnostics when junk follows M02.
    # The original bytes and their failed integrity status are retained.
    details = dict(file=name, end_records=len(ends))
    if ends:
        details["first_end_line"] = text.count("\n", 0, ends[0].end()) + 1
    if ends and not clean:
        tail = text[ends[0].end():].strip()
        details["after_first_end"] = tail[:80]
        bare_tail = re.sub(r"G0?4[^*]*\*|%[^%]*%", " ", tail, flags=re.I)
        details["post_end_operation_counts"] = dict(Counter(re.findall(r"D0[123](?=\s*\*)", bare_tail.upper())))
    return row("gerber_end", "pass" if clean else "fail", **details), text[:ends[0].end()] if ends else text


def delimiter_issues(prefix):
    # The Gerbonara parser also understands bare FS/MO/AD. In a manufacturing
    # file each of these extended commands must have its own % delimiters.
    outside = re.sub(r"G0?4[^*]*\*|%[^%]*%", "", prefix, flags=re.I)
    bare = re.findall(r"(?:^|(?<=[*%]))\s*((?:FS[LTDAI]|MO(?:MM|IN)|ADD\d)[^*%]*\*)", outside, re.I)
    if "%" in outside:
        bare.append("unpaired %")
    return bare


def profile(text, size, tolerance):
    from gerbonara import GerberFile
    from gerbonara.graphic_objects import Arc, Line
    from gerbonara.utils import MM
    from shapely.geometry import LineString, MultiLineString, Polygon
    from shapely.ops import linemerge

    details = gerber_units(text)
    parsed, notices = parse_file(GerberFile, text)
    if notices:
        return row("outline", "review", **details, parser_warnings=notices), None
    if not parsed.objects:
        return row("outline", "fail", **details, reason="outline has no drawn objects"), None
    segments, bounds = [], []
    for obj in parsed.objects:
        if not isinstance(obj, (Line, Arc)) or not obj.polarity_dark:
            return row("outline", "review", **details, reason="profile uses other than dark lines/arcs"), None
        obj = obj.converted(MM)
        bounds += list(replace(obj.as_primitive(MM), width=0).bounding_box())
        lines = obj.approximate(max_error=.0001, unit=MM) if isinstance(obj, Arc) else [obj]
        if not lines:
            return row("outline", "review", **details, reason="cannot tessellate outline object"), None
        points = [(obj.x1, obj.y1), *((line.x2, line.y2) for line in lines)]
        points[-1] = (obj.x2, obj.y2)
        segments.append(LineString(points))
    xs, ys = zip(*bounds)
    bbox = [min(xs), min(ys), max(xs), max(ys)]
    actual = [bbox[2]-bbox[0], bbox[3]-bbox[1]]
    if not all(map(math.isfinite, bbox)):
        raise ValueError("non-finite outline geometry")
    details.update(bounds_mm=[round(v, 9) for v in bbox], size_mm=[round(v, 9) for v in actual],
                   expected_size_mm=size, centerline_objects=len(segments))
    chain = linemerge(MultiLineString(segments))
    chains = list(chain.geoms) if chain.geom_type == "MultiLineString" else [chain]
    if not all(line.is_ring for line in chains):
        return row("outline", "fail", **details, reason="open, branching or self-intersecting profile"), None
    if len(chains) != 1:
        return row("outline", "review", **details, reason="multiple contours; distinguish cutouts and panels"), None
    polygon = Polygon(chains[0])
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        return row("outline", "fail", **details, reason="profile does not enclose positive area"), None
    fits = all(abs(a-b) <= tolerance + 1e-9 for a, b in zip(actual, size))
    return row("outline", "pass" if fits else "fail", **details), polygon


def read_probe_pads(path):
    if path is None:
        return []
    pads = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != ["ref", "pin", "side", "x_mm", "y_mm", "diameter_mm"]:
            raise ValueError("Expected probe CSV header ref,pin,side,x_mm,y_mm,diameter_mm")
        for r in rows:
            ref, pin, side = r["ref"], r["pin"], r["side"]
            if None in r or not ref or not pin or side not in ("top", "bottom") or (ref, pin) in seen:
                raise ValueError(f"Invalid or duplicate probe pad on line {rows.line_num}")
            if any(r[k] is None for k in ("x_mm", "y_mm", "diameter_mm")):
                raise ValueError(f"Missing dimension on probe CSV line {rows.line_num}")
            x, y, d = (float(r[k]) for k in ("x_mm", "y_mm", "diameter_mm"))
            if not all(map(math.isfinite, (x, y, d))) or d <= 0:
                raise ValueError(f"Invalid dimensions on probe CSV line {rows.line_num}")
            seen.add((ref, pin))
            pads.append(dict(ref=ref, pin=pin, side=side, x=x, y=y, diameter=d))
    if not pads:
        raise ValueError("Probe pad CSV is empty")
    return pads


def inspect_contact_images(role, parsed, picture, polygon, pads, tolerance):
    from gerbonara.apertures import CircleAperture
    from gerbonara.graphic_objects import Flash
    from gerbonara.utils import MM
    from shapely.geometry import Point

    ox, oy = polygon.bounds[:2]
    coverage = picture.buffer(tolerance + .0001)
    flashes = [(o.unit.convert_to(MM, o.x)-ox, o.unit.convert_to(MM, o.y)-oy,
                o.aperture.unit.convert_to(MM, o.aperture.diameter))
               for o in parsed.objects if isinstance(o, Flash) and o.polarity_dark
               and isinstance(o.aperture, CircleAperture) and not o.aperture.hole_dia]
    results = []
    for pad in pads:
        x, y, d = pad["x"], pad["y"], pad["diameter"]
        disk = Point(ox+x, oy+y).buffer(d/2, quad_segs=64)
        # Gerber curves are polygonized for the area check. The unrounded
        # flash-center and diameter comparisons below use the specified tolerance.
        copper_or_opening = polygon.covers(disk) and coverage.covers(disk)
        check = dict(ref=pad["ref"], pin=pad["pin"], expected_center_mm=[x, y], diameter_mm=d,
                     disk_covered=copper_or_opening, status="pass" if copper_or_opening else "fail")
        if role.startswith("copper."):
            candidates = [f for f in flashes if abs(f[2]-d) <= tolerance + 1e-9]
            nearest = min(candidates, key=lambda f: math.dist(f[:2], (x, y)), default=None)
            error = math.dist(nearest[:2], (x, y)) if nearest is not None else None
            check.update(nearest_flash_center_mm=[round(v, 6) for v in nearest[:2]] if nearest else None,
                         center_error_mm=round(error, 6) if error is not None else None)
            if copper_or_opening and (error is None or error > tolerance + 1e-9):
                check.update(status="review", reason="covered by artwork; a centered round pad flash was not identified")
        results.append(check)
    return results


def inspect_film(role, text, polygon, required, pads=(), tolerance=.01):
    from gerbonara import GerberFile
    from check_silkscreen import render_film

    details = gerber_units(text)
    polarity = re.search(r"(?:%\s*|G04\s+#@!\s*)TF\.FilePolarity,(Positive|Negative)", text, re.I)
    if polarity:
        details["file_polarity"] = polarity[1]
        expected = "negative" if role.startswith("mask.") else "positive"
        if polarity[1].lower() != expected:
            return row(role, "review", **details, reason="material polarity requires a board-specific interpretation")
    parsed, notes = parse_file(GerberFile, text)
    details["object_counts"] = dict(sorted(Counter(type(o).__name__ for o in parsed.objects).items()))
    picture, more_notes = render_film(text)
    if notices := sorted(set(notes + more_notes)):
        return row(role, "review", **details, parser_warnings=notices)
    area = picture.area
    if not math.isfinite(area) or not picture.is_valid:
        raise ValueError("film did not render to finite valid geometry")
    details["image_area_mm2"] = round(area, 9)
    if polygon is not None:
        area = picture.intersection(polygon).area
        details["on_board_image_area_mm2"] = round(area, 9)
    if required and area <= 0:
        return row(role, "fail", **details, reason="no positive image area on the required film")
    if required and polygon is None:
        return row(role, "review", **details, reason="on-board image could not be established without the profile")
    if pads and polygon is not None:
        details["probe_pads"] = inspect_contact_images(role, parsed, picture, polygon, pads, tolerance)
        states = {p["status"] for p in details["probe_pads"]}
        if states != {"pass"}:
            return row(role, "fail" if "fail" in states else "review", **details)
    return row(role, "pass", **details, artwork_required=required)


def inspect_drill(name, text, layer_count):
    from gerbonara import ExcellonFile
    from gerbonara.graphic_objects import Flash
    from gerbonara.utils import MM

    lines = [line.strip().upper() for line in text.splitlines() if line.strip()]
    starts = sum(line == "M48" for line in lines)
    end_indices = [i for i, line in enumerate(lines) if re.fullmatch(r"M(?:30|00)\s*\*?", line)]
    end_ok = len(end_indices) == 1 and end_indices[0] == len(lines) - 1
    checks = [row("drill_structure", "pass" if starts == 1 and end_ok else "fail", file=name,
                  m48_records=starts, terminal_record=lines[-1] if lines else None)]
    declared = {PLATING[m.upper()] for m in DRILL_ATTR.findall(text)}
    declared.update(PLATING[m.upper()] for m in
                    re.findall(r"^\s*;\s*TYPE\s*=\s*(PLATED|NON_PLATED)\s*$", text, re.I | re.M))
    label = re.search(r"(?<![A-Z0-9])(NPTH|PTH)(?![A-Z0-9])", Path(name).stem.upper())
    free_text = sorted({line for line in lines if re.match(r";\s*(?:NPTH|PTH)\b", line)})
    plating = next(iter(declared)) if len(declared) == 1 else None
    problems = []
    if not plating:
        problems.append("no single structured plating declaration")
    if label and plating and plating != label[1]:
        problems.append("filename and declared plating disagree")
        plating = None
    if label and any(re.match(r";\s*(NPTH|PTH)\b", hint)[1] != label[1] for hint in free_text):
        problems.append("filename and informal plating comment disagree")
        plating = None
    unit = {("MM" if re.match(r"(?:METRIC\b|M71$)", line) else "IN")
            for line in lines if re.match(r"(?:METRIC\b|INCH\b|M7[12]$)", line)}
    details = dict(file=name, declared_plating=sorted(declared), filename_plating=label[1] if label else None,
                   informal_plating_comments=free_text, declared_units=sorted(unit))
    spans = {tuple(map(int, span)) for span in re.findall(
        r"^\s*;\s*(?:#@!\s*)?TF\.FileFunction,(?:NonPlated|Plated),L?(\d+),L?(\d+)(?=[,\s*]|$)",
        text, re.I | re.M)}
    specified_through = any(re.match(r";\s*(?:LAYER\s*:.*(?:THROUGH|THRU)|CONTENTS\s*:\s*THRU\s*/)", line)
                            for line in lines)
    if re.search(r"BLIND|BURIED|BACK[ _-]?DRILL|MICRO[ _-]?VIA", name+"\n"+text, re.I):
        problems.append("blind, buried or controlled-depth drill requires review")
    elif spans and spans != {(1, layer_count)}:
        problems.append("declared drill span does not cover the requested outer layers")
    elif layer_count > 2 and not spans and not specified_through:
        problems.append("multilayer drill file lacks an explicit through span")
    if spans:
        details["declared_layer_spans"] = sorted(spans)
    coordinate_lines = [line for line in lines if re.match(r"^[XY][+\-]?\d", line)]
    details["coordinate_records"] = len(coordinate_lines)
    details["coordinate_record_sample"] = coordinate_lines[:3]
    implied_decimal = any("." not in n and any(c in "123456789" for c in n)
                          for line in coordinate_lines for n in re.findall(r"[XY]([+-]?[\d.]+)", line))
    stated_format = re.search(r"(?:METRIC|INCH)[^;\n]*[, ](?:0+\.0+|\d:\d)|;\s*(?:FILE_FORMAT|FORMAT)\s*=\s*\{?\d:\d", text, re.I)
    hits = []
    if len(unit) != 1:
        problems.append("missing or conflicting explicit drill units")
    elif implied_decimal and not stated_format:
        problems.append("drill coordinates use implied decimals without a declared digit format")
    else:
        try:
            parsed, notices = parse_file(ExcellonFile, text)
            # EasyEDA places an explicit G90 (absolute) after %, where it sets
            # the same body mode Gerbonara already uses.
            problems.extend(n for n in notices if "G90 header statement found after end of header" not in n)
            for item in parsed.objects:
                if not isinstance(item, Flash) or item.unit is None or item.tool.unit is None:
                    problems.append("slot/rout or unknown drill geometry")
                    continue
                xy = [item.unit.convert_to(MM, coordinate) for coordinate in (item.x, item.y)]
                diameter = item.tool.unit.convert_to(MM, item.tool.diameter)
                if not all(map(math.isfinite, [*xy, diameter])) or diameter <= 0:
                    raise ValueError("non-finite coordinates or nonpositive drill diameter")
                hits.append((*[round(v, 9) for v in xy], round(diameter, 9), plating))
        except Exception as exc:
            problems.append(str(exc))
    if problems:
        details["review_reasons"] = sorted(set(problems))
    diameters = Counter(d for _, _, d, _ in hits)
    details["parsed_round_hits_by_diameter_mm"] = [{"diameter_mm": d, "hits": diameters[d]} for d in sorted(diameters)]
    details["parsed_hit_sample_xy_diameter_mm"] = [list(h[:3]) for h in hits[:8]]
    checks.append(row("drill_file", "review" if problems else "pass", **details, round_hits_read=len(hits)))
    reliable = not problems and starts == 1 and end_ok
    return checks, hits if reliable else [], not reliable


def member_groups(members, checks, manifest=None):
    groups = defaultdict(list)
    drills = []
    entries = defaultdict(list)
    for name, opener in members:
        entries[name.replace("\\", "/").casefold()].append((name, opener))
    for copies in entries.values():
        name, opener = copies[0]
        ext = Path(name).suffix.lower()
        candidate = ext in EXTENSIONS or re.fullmatch(r"\.(?:g\d+|gm\d+|gbr|ger|pho|gml|drl|xln|exc|ncd|txt)", ext)
        with opener() as handle:
            if candidate:
                raw = handle.read()
            else:
                # Sniff actual CAM text in unusual extensions, leaving design
                # files, binary archives and reports in a flat delivery alone.
                head = handle.read(2048)
                signature = head.removeprefix(b"\xef\xbb\xbf").lstrip().upper()
                if not signature.startswith((b"%", b"G04", b";", b"M48")) or not re.search(
                        rb"%\s*(?:FS[LTD]?[AI]?X\d\dY\d\d|TF\.FILEFUNCTION,)|^\s*M48\s*$", signature, re.M):
                    continue
                raw = head + handle.read()
        if ext == ".txt" and not re.search(rb"^\s*M48\s*$|%\s*(?:FS[LTD]?[AI]?X\d\dY\d\d|TF\.FILEFUNCTION,)", raw, re.I | re.M):
            continue
        drill_ext = ext in (".drl", ".xln", ".exc", ".ncd")
        if manifest is not None:
            manifest[name] = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        if len(copies) > 1:
            digests = [hashlib.sha256(raw).hexdigest()]
            for _, open_other in copies[1:]:
                with open_other() as other:
                    digests.append(hashlib.sha256(other.read()).hexdigest())
            identical = len(set(digests)) == 1
            checks.append(row("duplicate_member", "review" if identical else "fail", file=name,
                              identical_bytes=identical, members=len(copies), member_sha256=digests))
            if not identical:
                checks.append(row("member", "review", file=name, kind="drill" if drill_ext else "unknown",
                                  reason="no unique content for duplicate member"))
                continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeError:
            checks.append(row("member", "review", file=name, kind="drill" if drill_ext else "unknown",
                              reason="unsupported CAM text encoding"))
            continue
        if drill_ext or re.search(r"^\s*M48\s*$", text, re.M | re.I):
            drills.append((name, text))
        else:
            role = gerber_role(name, text)
            integrity, prefix = gerber_end(text, name)
            checks.append(integrity)
            if issues := delimiter_issues(prefix):
                checks.append(row("gerber_parameter_delimiters", "fail", file=name, issues=issues[:8]))
            if role == "unknown":
                checks.append(row("layer_identity", "review", file=name, reason="unrecognized Gerber file function"))
            elif role != "aux":
                groups[role].append((name, prefix))
    return groups, drills


def audit(path, size, layer_count, masks, silks, holes, need_plated, tolerance, probe_pads=()):
    from shapely.geometry import Point

    checks = []
    masks = set(masks) | {p["side"] for p in probe_pads}
    required = {"outline", "copper.top", "copper.bottom",
                *(f"copper.inner.{i}" for i in range(1, layer_count-1)),
                *("mask."+side for side in masks), *("silk."+side for side in silks)}
    if path.is_dir():
        manifest = {}
        members = ((p.name, partial(p.open, "rb")) for p in sorted(path.iterdir()) if p.is_file())
        groups, drills = member_groups(members, checks, manifest)
        source = dict(input_kind="flat_directory", files=manifest)
        if not manifest:
            return dict(status="review", **source, reason="no direct CAM files in this directory")
    else:
        with zipfile.ZipFile(path) as archive:
            members = ((i.filename, partial(archive.open, i)) for i in archive.infolist() if not i.is_dir())
            groups, drills = member_groups(members, checks)
        source = dict(input_kind="zip", archive_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    polygon = None
    unknown_film = any(r["check"] == "layer_identity" or r.get("kind") == "unknown" for r in checks)
    for role in ["outline", *sorted((required | set(groups)) - {"outline"})]:
        sources = groups.get(role, [])
        if len(sources) != 1:
            if sources:
                checks.append(row(role, "review", files=[n for n, _ in sources], reason="duplicate role"))
            else:
                checks.append(row(role, "review" if unknown_film else "fail", files=[],
                                  reason="unidentified film could match" if unknown_film else "required layer missing"))
            continue
        name, text = sources[0]
        if role not in required and role.startswith("copper."):
            checks.append(row("copper_stack", "fail", file=name, reason="extra copper layer outside required stack"))
        declared = ATTR.search(text)
        if declared and role in ("copper.top", "copper.bottom"):
            fields = declared[1].split(",")
            expected = 1 if role == "copper.top" else layer_count
            if len(fields) < 3 or fields[1].strip().upper() != f"L{expected}":
                checks.append(row("copper_stack", "fail", file=name, expected_layer=expected,
                                  declared_function=declared[1]))
        try:
            if role == "outline":
                check, polygon = profile(text, size, tolerance)
                if polygon is not None:
                    origin = check["bounds_mm"][:2]
            else:
                pads = [p for p in probe_pads if role in ("copper."+p["side"], "mask."+p["side"])]
                check = inspect_film(role, text, polygon, role in required, pads, tolerance)
        except ImportError:
            raise
        except Exception as exc:
            check = row(role, "review", reason=f"{type(exc).__name__}: {exc}")
        checks.append(dict(check, file=name))
    hits = set()
    unknown = any(r.get("kind") in ("drill", "unknown") for r in checks)
    for name, text in drills:
        drill_checks, known, ambiguous = inspect_drill(name, text, layer_count)
        checks.extend(drill_checks)
        hits.update(known)
        unknown |= ambiguous
    counter = Counter((x, y) for x, y, diameter, plating in hits)
    collisions = sorted(k for k, count in counter.items() if count > 1)
    if collisions:
        checks.append(row("drill_conflicts", "fail", different_drills_at_mm=collisions))
    counts = dict(Counter(plating for x, y, diameter, plating in hits))
    on_board = {hit for hit in hits if polygon is not None and polygon.covers(Point(hit[:2]))}
    board_counts = dict(Counter(p for _, _, _, p in on_board)) if polygon is not None else None
    checks.append(row("drill_inventory", "review" if unknown else "pass", drill_files=len(drills),
                      verified_unique_round_hits=counts, on_board_verified_round_hits=board_counts))
    if need_plated:
        n = board_counts.get("PTH", 0) if board_counts is not None else None
        status = "pass" if n else "review" if unknown or n is None else "fail"
        checks.append(row("required_plated", status, verified_on_board_plated_hits=n))
    for pad in probe_pads:
        touching = []
        if polygon is not None:
            center = (origin[0] + pad["x"], origin[1] + pad["y"])
            touching = [h for h in sorted(hits) if math.dist(center, h[:2]) < (pad["diameter"]+h[2])/2]
        status = "fail" if touching else "review" if polygon is None or unknown or not drills else "pass"
        checks.append(row("probe_pad_no_drill", status, ref=pad["ref"], pin=pad["pin"], intersecting_drills=touching))
    for plating, x, y, dia in holes:
        request = dict(plating=plating, relative_xy_mm=[x, y], diameter_mm=dia)
        if polygon is None:
            checks.append(row("required_hole", "review", **request, reason="origin needs a confirmed single outline"))
            continue
        bx, by = origin
        center_on_board = polygon.covers(Point(bx+x, by+y))
        close = [hit for hit in sorted(on_board) if math.hypot(hit[0]-bx-x, hit[1]-by-y) <= tolerance + 1e-9]
        match = any(p == plating and abs(d-dia) <= tolerance + 1e-9 for _, _, d, p in close)
        status = "pass" if match else "review" if unknown and center_on_board else "fail"
        checks.append(row("required_hole", status, **request, requested_center_on_board=center_on_board,
                          nearby_verified_hits=close))
    states = {r["status"] for r in checks}
    return dict(status="fail" if "fail" in states else "review" if "review" in states else "pass",
                scope="Gerber structure, single centerline profile, on-board film area, round drills, requested holes and any listed round probe pads. Net assignment, reverse-face exclusivity, legend readability and process rules need separate checks.",
                **source,
                size_and_hole_tolerance_mm=tolerance, required_copper_layers=layer_count,
                required_mask_openings=sorted(masks), required_printed_silk=sorted(silks), checks=checks)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path, help="single ZIP or one flat directory of CAM files")
    ap.add_argument("--size-mm", nargs=2, type=float, required=True, metavar=("WIDTH", "HEIGHT"))
    ap.add_argument("--copper-layers", type=int, required=True)
    ap.add_argument("--mask", nargs="+", choices=("top", "bottom"), default=[], help="sides requiring printed mask-opening geometry")
    ap.add_argument("--silk", nargs="+", choices=("top", "bottom"), default=[], help="sides requiring printed legend")
    ap.add_argument("--hole", action="append", nargs=4, metavar=("PTH|NPTH", "X", "Y", "DIA"), default=[])
    ap.add_argument("--require-plated", action="store_true", help="require at least one round PTH with explicit plating evidence")
    ap.add_argument("--probe-pads", type=Path, help="Round undrilled exposed contacts, CSV ref,pin,side,x_mm,y_mm,diameter_mm in the same top view as --hole")
    ap.add_argument("--tolerance-mm", type=float, default=.01, help="absolute size, hole center distance and diameter tolerance (default 0.01 mm)")
    ap.add_argument("--out", type=Path, help="save the same UTF-8 JSON report to this file")
    args = ap.parse_args()
    try:
        holes = [(p.upper(), float(x), float(y), float(d)) for p, x, y, d in args.hole]
        if (args.copper_layers < 2 or not all(math.isfinite(s) and s > 0 for s in args.size_mm)
            or not math.isfinite(args.tolerance_mm) or args.tolerance_mm < 0
            or any(p not in ("PTH", "NPTH") or not all(map(math.isfinite, (x, y, d))) or d <= 0 for p, x, y, d in holes)):
            raise ValueError("invalid board size, layer count, hole or tolerance")
        result = audit(args.source, args.size_mm, args.copper_layers, args.mask, args.silk, holes, args.require_plated, args.tolerance_mm,
                       read_probe_pads(args.probe_pads))
    except zipfile.BadZipFile as exc:
        result = dict(status="fail", check="archive_integrity", reason=str(exc))
    except (OSError, ImportError, ValueError, RuntimeError, NotImplementedError, csv.Error) as exc:
        result = dict(status="review", reason=f"{type(exc).__name__}: {exc}")
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(output + "\n", encoding="utf-8")
    print(output)
    return {"pass": 0, "fail": 1, "review": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())

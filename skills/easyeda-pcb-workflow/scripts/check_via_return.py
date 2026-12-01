# /// script
# requires-python = ">=3.10"
# dependencies = ["gerbonara==1.6.3", "shapely==2.1.2"]
# ///
"""Measure through-via distances to barrels contacting both specified reference-plane islands."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile

from shapely import get_parts
from shapely.geometry import Point
from gerbonara import GerberFile
from gerbonara.utils import MM

from check_reference_copper import copper_connectivity, read_holes
from check_silkscreen import read_layer, render_film


def copper_stack(archive):
    suffixes = [Path(name).suffix.upper() for name in archive.namelist()]
    inner = sorted((s for s in suffixes if re.fullmatch(r"\.G\d+", s)), key=lambda s: int(s[2:]))
    order = [".GTL", *inner, ".GBL"]
    if (len(order) not in (2, 4, 6) or inner != [f".G{i}" for i in range(1, len(inner) + 1)]
            or any(suffixes.count(s) != 1 for s in order)
            or any(re.fullmatch(r"\.(?:GP\d+|G\d+L|GL\d+)", s) for s in suffixes)):
        raise ValueError("Unrecognized, missing or duplicate copper films")
    films = {}
    for layer, suffix in enumerate(order, 1):
        _, raw = read_layer(archive, suffix)
        if re.search(r"%\s*(?:IPNEG|AB|SR\s*[XY])", raw, re.IGNORECASE):
            raise ValueError(f"L{layer} needs a CAM reader for negative films, aperture blocks or panel repeats")
        copper, warnings = render_film(raw)
        if warnings or copper.is_empty:
            raise ValueError(f"Unreadable or empty L{layer}: {warnings}")
        films[layer] = list(get_parts(copper))
    return films


def probe(archive, name, layer_count, seed):
    files = [p for p in archive.namelist() if Path(p).name == "FlyingProbeTesting.json"]
    if len(files) != 1:
        raise ValueError("Supply the full native Gerber export including FlyingProbeTesting.json")
    doc = json.loads(archive.read(files[0]))
    unit = {"mm": 1.0, "mil": 0.0254}[doc["lengthUnit"]]
    roots = set()
    nets = set()
    for values in doc["pins"]["rows"]:
        row = dict(zip(doc["pins"]["fields"], values))
        if row["PIN_NAME"] == name:
            nets.add(row["NET_NAME"])
            side = {"T": 1, "B": layer_count}[row["LAYER"]]
            roots.add(seed(side, (row["PIN_X"] * unit, row["PIN_Y"] * unit)))
    if len(roots) != 1 or len(nets) != 1 or not all(nets):
        raise ValueError(f"Probe {name} needs one assigned net and one physical copper component")
    return roots.pop(), nets.pop()


def plane_nodes(islands, root, ground, refs):
    """Pick the actual planar island at each reference point BEFORE joining layer roots."""
    selected = set()
    for layer, x, y in refs:
        point = Point(x, y)
        hits = [i for i, part in enumerate(islands[layer]) if part.contains(point)]
        if len(hits) != 1 or root((layer, hits[0])) != ground:
            raise ValueError(f"Reference point L{layer} ({x}, {y}) is outside the identified ground copper")
        selected.add((layer, hits[0]))
    return selected


def check_plane_samples(archive, holes, refs, layer_count):
    """A reference witness on a flashed drill pad cannot distinguish a plane from a bare ring."""
    plated = {(round(h["xy"][0], 4), round(h["xy"][1], 4)) for h in holes if h["plated"]}
    for layer, x, y in refs:
        suffix = {1: ".GTL", layer_count: ".GBL"}.get(layer, f".G{layer - 1}")
        for item in GerberFile.from_string(read_layer(archive, suffix)[1]).objects:
            if type(item).__name__ != "Flash" or not item.polarity_dark:
                continue
            center = (round(item.unit.convert_to(MM, item.x), 4), round(item.unit.convert_to(MM, item.y), 4))
            if center in plated:
                (left, low), (right, high) = item.bounding_box(unit=MM)
                if left <= x <= right and low <= y <= high:
                    raise ValueError(f"L{layer} sample falls on a drill pad. Choose the adjacent ground sheet away from pads.")


def measure_barrels(holes, root, ground, selected, signals, route_layers, limit):
    """Only count holes physically contacting both named planar islands at their barrels."""
    local = [h for h in holes if h["plated"] and selected.issubset(h["contacts"])]
    rows = []
    for name, xy, signal_root in signals:
        if signal_root == ground:
            raise ValueError(f"{name} shares the ground copper component")
        hits = [h for h in holes if math.dist(h["xy"], xy) <= 0.002]
        if len(hits) != 1 or not hits[0]["plated"]:
            raise ValueError(f"{name} at {xy} does not identify one plated hole")
        via = hits[0]
        touched = {layer for layer, i in via["contacts"] if root((layer, i)) == signal_root}
        if not set(route_layers).issubset(touched):
            raise ValueError(f"{name} at {xy} does not physically contact its signal on both route layers")
        nearest = min(local, key=lambda h: math.dist(via["xy"], h["xy"]), default=None)
        distance = math.dist(via["xy"], nearest["xy"]) if nearest else None
        rows.append({
            "signal_pin": name, "signal_via_mm": via["xy"], "signal_bore_mm": via["diameter"],
            "route_layers": route_layers, "local_return_via_mm": nearest["xy"] if nearest else None,
            "return_bore_mm": nearest["diameter"] if nearest else None,
            "center_distance_mm": round(distance, 6) if distance is not None else None,
            "within_limit": distance is not None and distance <= limit + 0.000002,
        })
    return rows


def measure(archive_path, ground_pin, refs, via_specs, route_layers, limit):
    values = [limit, *(v for _, x, y in [*refs, *via_specs] for v in (x, y))]
    if not all(math.isfinite(v) for v in values) or limit <= 0:
        raise ValueError("Coordinates must be finite and the distance limit positive")
    if len(refs) != 2 or len(via_specs) < 1 or len({p[0] for p in refs}) != 2:
        raise ValueError("Choose two distinct reference layers and at least one signal via")
    with ZipFile(archive_path) as archive:
        films = copper_stack(archive)
        if len(set(route_layers)) != 2 or any(
                k not in films or ref not in films or abs(k - ref) != 1
                for k, (ref, _, _) in zip(route_layers, refs)):
            raise ValueError("Map each listed signal layer to its adjacent reference in order")
        holes = read_holes(archive)
        islands, root, seed = copper_connectivity(films, holes)
        ground, ground_net = probe(archive, ground_pin, len(films), seed)
        check_plane_samples(archive, holes, refs, len(films))
        selected = plane_nodes(islands, root, ground, refs)
        reference_areas = {k: round(islands[k][i].area, 6) for k, i in sorted(selected)}
        signals = []
        named_roots = {}
        for pin, x, y in via_specs:
            sig, net = probe(archive, pin, len(films), seed)
            if sig in named_roots and named_roots[sig] != net:
                raise ValueError("Specified signal nets are shorted on CAM copper")
            named_roots[sig] = net
            signals.append((pin, (x, y), sig))
        rows = measure_barrels(holes, root, ground, selected, signals, route_layers, limit)
    return {"status": "pass" if all(row["within_limit"] for row in rows) else "fail",
            "scope": "Only supplied through-via locations and two specified reference islands; verify the complete signal route and reference-plane gaps separately.",
            "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
            "ground_pin": ground_pin, "ground_net": ground_net, "reference_samples_layer_xy_mm": refs,
            "reference_island_areas_mm2": reference_areas, "max_center_distance_mm": limit, "vias": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gerber", type=Path)
    parser.add_argument("--ground-pin", required=True)
    parser.add_argument("--route-layers", nargs=2, type=int, required=True)
    parser.add_argument("--reference", nargs=3, action="append", required=True, metavar=("LAYER", "X", "Y"))
    parser.add_argument("--signal-via", nargs=3, action="append", required=True, metavar=("PIN", "X", "Y"))
    parser.add_argument("--max-mm", type=float, required=True)
    args = parser.parse_args()
    try:
        refs = [(int(k), float(x), float(y)) for k, x, y in args.reference]
        vias = [(pin, float(x), float(y)) for pin, x, y in args.signal_via]
        result = measure(args.gerber, args.ground_pin, refs, vias, args.route_layers, args.max_mm)
    except Exception as exc:
        result = {"status": "review", "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))
    return {"pass": 0, "fail": 1, "review": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())

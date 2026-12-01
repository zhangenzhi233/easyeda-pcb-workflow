# /// script
# requires-python = ">=3.10"
# dependencies = ["gerbonara==1.6.3", "shapely==2.1.2"]
# ///
"""Trace both finished copper layers and real plated holes against EasyEDA probe anchors."""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
import hashlib
import itertools
import json
import math
from pathlib import Path
import re
import zipfile

from gerbonara import GerberFile
from gerbonara.utils import MM
from shapely import get_parts, union_all
from shapely.geometry import LineString, Point, box

from compare_enets import read_enet
from check_silkscreen import read_layer, render_film
from check_reference_copper import copper_connectivity, read_holes


def geometry(archive, extension):
    name, data = read_layer(archive, extension)
    shapes, notes = render_film(data)
    if notes:
        raise ValueError(f"Unreviewed CAM warnings in {name}: {notes}")
    return shapes


def outline_coordinates(archive):
    _, raw = read_layer(archive, ".GKO")
    board_outline = GerberFile.from_string(raw)
    # Measure profile centerlines independently of aperture width.
    points = []
    endpoints = Counter()
    for obj in board_outline.objects:
        if type(obj).__name__ not in ("Line", "Arc") or obj.unit is None:
            raise ValueError("Outline contains objects other than lines/arcs; inspect the profile separately")
        for prim in obj.to_primitives(unit=MM):
            if not prim.polarity_dark:
                raise ValueError("Clear strokes in the outline require profile review")
            points.extend(replace(prim, width=0).bounding_box())
            endpoints.update((round(x,5),round(y,5)) for x,y in
                             ((prim.x1,prim.y1),(prim.x2,prim.y2)))
    if not points or any(n != 2 for n in endpoints.values()):
        raise ValueError("Board outline is open or has branching strokes")
    xs, ys = zip(*points)
    return [min(xs), min(ys), max(xs), max(ys)]


def check(file):
    result = dict(archive=file.name, sha256=hashlib.sha256(file.read_bytes()).hexdigest())
    with zipfile.ZipFile(file) as z:
        if any(re.search(r"\.(?:G\d+|GP\d+|GL\d+|G[12]L)$", n, re.I) or
               re.search(r"(?:inner|internal)layer.*\.gbr$",n,re.I) for n in z.namelist()):
            raise ValueError("Contains inner copper layers; use the stackup-aware procedure")
        films = {1: geometry(z, ".GTL"), 2: geometry(z, ".GBL")}
        edges = outline_coordinates(z)
        result["outline_bounds_mm"] = edges
        result["outline_size_mm"] = [round(edges[2]-edges[0], 6), round(edges[3]-edges[1], 6)]
        holes = read_holes(z)
        islands, root, seed_root = copper_connectivity(
            {layer:list(get_parts(film)) for layer,film in films.items()}, holes)
        drilled_copper = {layer:union_all(parts) for layer,parts in islands.items()}
        result["mounting_holes"] = []
        for hole in holes:
            if not hole["plated"]:
                xy = hole["xy"]
                center = Point(xy)
                result["mounting_holes"].append(dict(
                    relative_to_lower_left_mm=[round(xy[i]-edges[i], 5) for i in (0,1)],
                    diameter_mm=hole["diameter"],
                    copper_to_center_mm={i:round(center.distance(drilled_copper[i]),5) for i in films}))
        result["plated_hole_diameters_mm"] = sorted({h["diameter"] for h in holes if h["plated"]})
        paths = [n for n in z.namelist() if Path(n).name == "FlyingProbeTesting.json"]
        if len(paths) != 1:
            raise ValueError("Expected the EasyEDA probe map for copper anchor verification")
        probe = json.loads(z.read(paths[0]))
        factor = {"mil":0.0254, "mm":1}[probe["lengthUnit"]]
        pins = defaultdict(list)
        physical = defaultdict(set)
        loc_issues = []
        unassigned = []
        pin_nets = {}
        for item in probe["pins"]["rows"]:
            r = dict(zip(probe["pins"]["fields"], item))
            name, net, side = r["PIN_NAME"], r["NET_NAME"], r["LAYER"]
            if not net:
                unassigned.append(name)
                continue
            key = (name, side)
            if key in pin_nets and pin_nets[key] != net:
                raise ValueError(f"Same anchor has conflicting net assignments: {key}")
            pin_nets[key] = net
            xy = r["PIN_X"]*factor, r["PIN_Y"]*factor
            try:
                node = seed_root({"T":1,"B":2}[side], xy)
                physical[node].add(net)
                pins[net].append(dict(pin=name, side=side, xy_mm=[round(v,5) for v in xy], island=node))
            except ValueError as e:
                loc_issues.append(dict(pin=name,net=net,xy_mm=xy,error=str(e)))
        result.update(probe_nets=len({n for n in pin_nets.values()}), probe_anchors=len(pin_nets),
                      unassigned_anchors=unassigned, missing_anchor_copper=loc_issues, pins=pins)
        result["opens"] = {n:sorted({tuple(p["island"]) for p in rows})
                           for n,rows in pins.items() if len({tuple(p["island"]) for p in rows})>1}
        result["shorts"] = [sorted(nets) for nets in physical.values() if len(nets)>1]
        minimum = []
        for side, island_parts in islands.items():
            for (i, a), (j, b) in itertools.combinations(enumerate(island_parts), 2):
                na, nb = physical.get(root((side,i)), set()), physical.get(root((side,j)), set())
                if na and nb and na.isdisjoint(nb):
                    minimum.append((a.distance(b),side,sorted(na),sorted(nb)))
        result["nearest_distinct_anchored_copper"] = min(minimum) if minimum else None
        result["unanchored_islands"] = {side: [round(shape.area,6) for i,shape in enumerate(parts)
                           if root((side,i)) not in physical] for side,parts in islands.items()}
    return result


def evaluate(report, enet, clearance, mount_keepout):
    expected = {f"{ref}_{pin}":net for (ref,pin),net in read_enet(enet,False).pins.items()}
    actual = {(row["pin"],net) for net,rows in report["pins"].items() for row in rows}
    findings = []
    if set(expected.items())!=actual:
        findings.append({"anchor_map_missing":sorted(set(expected.items())-actual),
                         "anchor_map_extra":sorted(actual-set(expected.items()))})
    for key in ("opens","shorts","missing_anchor_copper","unassigned_anchors"):
        if report[key]:
            findings.append({key:report[key]})
    if any(report["unanchored_islands"].values()):
        findings.append({"unanchored_islands_mm2":report["unanchored_islands"]})
    nearest = report["nearest_distinct_anchored_copper"]
    if nearest and nearest[0]+.00001<clearance:
        findings.append({"minimum_gap_mm":nearest[0],"required_gap_mm":clearance})
    for hole in report["mounting_holes"]:
        if min(hole["copper_to_center_mm"].values())+.00001<mount_keepout/2:
            findings.append({"mount_keepout_failure":hole,"radius_required_mm":mount_keepout/2})
    return findings


def measure_lands(cam, pins, requests):
    """Measure centered, axis-aligned two-terminal lands against independent package data."""
    results = []
    if not isinstance(requests,list) or not requests:
        raise ValueError("Expected at least one package reference")
    with zipfile.ZipFile(cam) as archive:
        flashes = {}
        for side,ext in (("T",".GTL"),("B",".GBL")):
            _,raw = read_layer(archive,ext)
            index = defaultdict(list)
            for obj in GerberFile.from_string(raw).objects:
                if type(obj).__name__=="Flash" and obj.polarity_dark:
                    key=tuple(round(obj.unit.convert_to(MM,v),4) for v in (obj.x,obj.y))
                    index[key].append(obj.bounding_box(unit=MM))
            flashes[side]=index
        by_pin={(p["pin"],p["side"]):p["xy_mm"] for rows in pins.values() for p in rows}
        for item in requests:
            numbers,side=item["pins"],item["side"]
            if len(numbers)!=2 or numbers[0]==numbers[1] or not item.get("source"):
                raise ValueError("Two distinct probe pins, a side and a dimensional source are required")
            xy = [by_pin.get((pin,side)) for pin in numbers]
            if any(p is None for p in xy) or side not in flashes:
                raise ValueError(f"Missing two-terminal probe positions: {numbers}")
            dx,dy = (abs(b-a) for a,b in zip(*xy))
            if min(dx,dy)>.0002 or max(dx,dy)<.001:
                raise ValueError(f"Inspect rotated or coincident pads separately: {numbers}")
            boxes=[]
            for p in xy:
                matched=flashes[side][tuple(round(v,4) for v in p)]
                if len(matched)!=1:
                    raise ValueError(f"Expected one centered copper flash at {p}, got {len(matched)}")
                boxes.append(matched[0])
            axis=int(dy>dx)
            a,b=sorted(boxes,key=lambda bounds:bounds[0][axis])
            measures=dict(pitch_mm=math.dist(*xy),inner_gap_mm=b[0][axis]-a[1][axis],
                          outer_span_mm=b[1][axis]-a[0][axis],
                          land_width_min_mm=min(q[1][1-axis]-q[0][1-axis] for q in boxes),
                          land_width_max_mm=max(q[1][1-axis]-q[0][1-axis] for q in boxes))
            limits=item.get("limits",{})
            if not limits or any(k not in measures or len(v)!=2 or not all(math.isfinite(n) for n in v)
                                 or v[0]>v[1] for k,v in limits.items()):
                raise ValueError(f"Supply dimensional intervals from the package drawing: {numbers}")
            issues=[k for k,(lo,hi) in limits.items() if not lo-1e-5<=measures[k]<=hi+1e-5]
            results.append(dict(pins=numbers,side=side,source=item["source"],limits=limits,
                                observed={k:round(v,5) for k,v in measures.items()},outside=issues))
    return results


def printed_profile(cam, bounds):
    """Measure ink beyond a verified rectangular routed profile and across actual NPTH."""
    with zipfile.ZipFile(cam) as archive:
        _,raw=read_layer(archive,".GKO")
        edges=[]
        for obj in GerberFile.from_string(raw).objects:
            if type(obj).__name__!="Line" or not obj.polarity_dark:
                raise ValueError("Silkscreen profile option requires a rectangular line outline")
            for seg in obj.to_primitives(unit=MM):
                edges.append(LineString([(seg.x1,seg.y1),(seg.x2,seg.y2)]))
        board=box(*bounds)
        profile=union_all(edges)
        if not edges or (profile.difference(board.boundary.buffer(.001)).length>.001 or
                         board.boundary.difference(profile.buffer(.001)).length>.001):
            raise ValueError("Silkscreen profile option requires a single rectangular outline")
        ink=geometry(archive,".GTO")
        if ink.is_empty:
            raise ValueError("No measurable top silkscreen")
        outside=ink.difference(board.buffer(.0001))
        holes=union_all([Point(h["xy"]).buffer(h["diameter"]/2,quad_segs=48)
                         for h in read_holes(archive) if not h["plated"]])
        drilled=ink.intersection(holes)
        result={}
        for label,g in (("outside_board",outside),("over_npth",drilled)):
            result[label]={"mm2":round(g.area,7),"bounds_mm":[round(n,4) for n in g.bounds] if not g.is_empty else []}
        return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gerber",type=Path)
    parser.add_argument("pcb_enet",type=Path,help="independent EasyEDA PCB ENET 2.0.0")
    parser.add_argument("out",type=Path)
    parser.add_argument("--clearance",type=float,required=True,help="minimum distinct-net spacing in mm")
    parser.add_argument("--mount-keepout",type=float,default=0,help="minimum copper-free NPTH diameter in mm")
    parser.add_argument("--land-patterns",type=Path,help="optional independent dimensional limits for two-terminal chip lands")
    parser.add_argument("--front-silk-profile",action="store_true",help="check top ink against the rectangular outline and NPTH interiors")
    args = parser.parse_args()
    try:
        if args.clearance<=0 or args.mount_keepout<0:
            raise ValueError("Invalid inspection limits")
        report=check(args.gerber)
        report["findings"]=evaluate(report,args.pcb_enet,args.clearance,args.mount_keepout)
        if args.land_patterns:
            report["lands"]=measure_lands(args.gerber,report["pins"],json.loads(args.land_patterns.read_text("utf-8-sig")))
            report["findings"].extend({"land_pattern":v} for v in report["lands"] if v["outside"])
        if args.front_silk_profile:
            report["silk_profile"]=printed_profile(args.gerber,report["outline_bounds_mm"])
            report["findings"].extend({k:v} for k,v in report["silk_profile"].items() if v["mm2"]>1e-6)
        report["status"]="review" if report["findings"] else "clear"
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
        report={"status":"unverified","reason":str(error)}
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf8")
    print(json.dumps({k:v for k,v in report.items() if k in ("status","findings","reason")},ensure_ascii=False))
    raise SystemExit({"clear":0,"review":1,"unverified":2}[report["status"]])



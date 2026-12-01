# /// script
# requires-python = ">=3.10"
# dependencies = ["gerbonara==1.6.3", "shapely==2.1.2"]
# ///
"""Find overlapping SMD lands of different components in a native CAM export."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import zipfile

from gerbonara import GerberFile, graphic_primitives
from gerbonara.utils import MM
from shapely import STRtree, make_valid
from shapely.geometry import Point, Polygon

from check_silkscreen import read_layer, render_film


def local_flashes(text):
    objects = GerberFile.from_string(text).objects
    points, shapes = [], []
    for obj in objects:
        if type(obj).__name__ != "Flash" or not obj.polarity_dark:
            continue
        members = []
        for primitive in obj.to_primitives(unit=MM):
            contour = primitive if isinstance(primitive, graphic_primitives.ArcPoly) else primitive.to_arc_poly()
            geom = make_valid(Polygon(contour.approximate_arcs(max_error=0.0001).outline))
            members.append((geom, primitive.polarity_dark))
        shape = Polygon()
        for member, dark in members:
            shape = shape.union(member) if dark else shape.difference(member)
        points.append(Point(obj.unit.convert_to(MM,obj.x), obj.unit.convert_to(MM,obj.y)))
        shapes.append(shape)
    return shapes, STRtree(points)


def check(path):
    with zipfile.ZipFile(path) as z:
        probe_name, = [n for n in z.namelist() if Path(n).name=="FlyingProbeTesting.json"]
        raw = json.loads(z.read(probe_name))
        scale = {"mil":.0254,"mm":1}[raw["lengthUnit"]]
        pins = [dict(zip(raw["pins"]["fields"], r, strict=True)) for r in raw["pins"]["rows"]]
        total, unmatched, hits = 0, [], []
        for side, cu, paste in (("T",".GTL",".GTP"),("B",".GBL",".GBP")):
            rows = [p for p in pins if p["LAYER"]==side and p["PIN_TYPE"]=="SMD"]
            total+=len(rows)
            if not rows:
                continue
            _, text = read_layer(z,cu)
            shapes, tree = local_flashes(text)
            paste_film, warnings = render_film(read_layer(z,paste)[1])
            if warnings: raise ValueError(f"{paste}: {warnings}")
            lands, props = [], []
            for p in rows:
                name=p["PIN_NAME"]
                ref, sep, pin=name.partition("_")
                if not sep or not ref or not pin: raise ValueError(f"Cannot map probe name {name!r}")
                xy=(p["PIN_X"]*scale,p["PIN_Y"]*scale)
                if not all(map(math.isfinite,xy)): raise ValueError("Non-finite probe coordinate")
                matches = tree.query(Point(xy), predicate="dwithin", distance=.003)
                if len(matches)>1:
                    # A via flash and a component flash can share the same centre.
                    # Use the native probe's pad dimensions to disambiguate them.
                    expected=sorted([p["PAD_SIZEX"]*scale,p["PAD_SIZEY"]*scale])
                    sized=[]
                    for idx in matches:
                        box=shapes[int(idx)].minimum_rotated_rectangle
                        if box.geom_type!="Polygon": continue
                        corners=list(box.exterior.coords)
                        dims=sorted(math.dist(a,b) for a,b in zip(corners[:2],corners[1:3]))
                        if max(abs(a-b) for a,b in zip(dims,expected))<=.006:
                            sized.append(idx)
                    matches=sized
                if len(matches)!=1:
                    unmatched.append({"side":side,"pin":name,"candidate_flashes":len(matches)})
                    continue
                lands.append(shapes[int(matches[0])])
                props.append((ref,name,p["NET_NAME"]))
            land_tree=STRtree(lands)
            for i,a in enumerate(lands):
                for raw_j in land_tree.query(a, predicate="intersects"):
                    j=int(raw_j)
                    if j<=i or props[i][0]==props[j][0]:
                        continue
                    overlap=a.intersection(lands[j])
                    if overlap.area<=1e-7:
                        continue
                    hits.append({"side":side,"pins":[props[i][1],props[j][1]],"nets":[props[i][2],props[j][2]],
                                 "copper_overlap_mm2":round(overlap.area,6),
                                 "copper_overlap_exposed_by_paste_mm2":round(overlap.intersection(paste_film).area,6)})
        return {"status":"overlap" if hits else "review" if unmatched or not total else "clear",
                "smd_probes": total,"matched_flashes":total-len(unmatched),"unmatched":unmatched,"overlaps":hits,
                "sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                "scope":"Same-face SMD pad flashes of distinct designators, including same-net pads. Copper with paste exposure is measured inside each overlap. Check unassigned shapes, split paste windows, through-hole anchors, bodies and courtyards independently."}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gerber",type=Path)
    args=parser.parse_args()
    try:
        result=check(args.gerber)
    except (KeyError,ValueError,OSError,zipfile.BadZipFile) as exc:
        result={"status":"review","error":str(exc)}
    print(json.dumps(result,indent=2,ensure_ascii=False))
    raise SystemExit({"clear":0,"overlap":1,"review":2}[result["status"]])

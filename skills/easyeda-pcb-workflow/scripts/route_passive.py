# /// script
# requires-python = ">=3.10"
# dependencies = ["shapely==2.1.2"]
# ///
"""Route a fresh, low-speed two-layer passive plan, keeping its netlist and placement."""
import argparse
from collections import defaultdict
import heapq
import itertools
import json
import math
from pathlib import Path

import numpy as np
from shapely import affinity, intersects_xy, union_all
from shapely.geometry import LineString, Point, box


def collect(plan, hole_keepout):
    pads = {}
    for part in plan["parts"]:
        angle = part.get("angle", 0)
        tx, ty = part["at"]
        for number, x, y, w, h, drill, shape in plan["packages"][part["package"]]["pads"]:
            key = f"{part['ref']}.{number}"
            if key in pads or shape not in ("RECT", "ELLIPSE"):
                raise ValueError(f"Duplicate pad or unsupported shape: {key}")
            land = box(x-w/2, y-h/2, x+w/2, y+h/2)
            if shape == "ELLIPSE":
                land = affinity.scale(Point(x,y).buffer(1, quad_segs=32), w/2, h/2, origin=(x,y))
            land = affinity.translate(affinity.rotate(land,angle,origin=(0,0)),tx,ty)
            xy = tuple(round(v,7) for v in land.centroid.coords[0])
            pads[key] = (part["nets"][str(number)], xy, (0,1) if drill else (0,), land)
    holes = union_all([Point(x,y).buffer(max(d,hole_keepout)/2, quad_segs=48)
                       for x,y,d in plan.get("holes",[])])
    return pads, holes


MOVES = [(dx,dy,math.hypot(dx,dy)) for dx,dy in
         ((1,0),(-1,0),(0,1),(0,-1),(1,1),(1,-1),(-1,1),(-1,-1))]


def connect(source, target, masks, via_ok, grid):
    height, width = masks[0].shape
    def entry(term):
        x,y = (round(v/grid) for v in term[1])
        return {(x,y,k) for k in term[2] if 0<=x<width and 0<=y<height and masks[k][y,x]}
    starts, ends = entry(source), entry(target)
    if not starts or not ends:
        return None
    tx,ty,_ = next(iter(ends))
    serial = itertools.count()
    heap, prev, best = [], {}, {}
    def queue(p, cost, parent):
        if cost>=best.get(p, float("inf"))-1e-9:
            return
        prev[p],best[p] = parent,cost
        dx,dy = abs(p[0]-tx),abs(p[1]-ty)
        h = max(dx,dy)+(math.sqrt(2)-1)*min(dx,dy)
        heapq.heappush(heap,(cost+h,h,next(serial),cost,p))
    for s in sorted(starts):
        queue(s,0,None)
    while heap:
        _,_,_,cost,p = heapq.heappop(heap)
        if cost!=best[p]:
            continue
        if p in ends:
            path = []
            while p is not None:
                path.append(p)
                p = prev[p]
            return path[::-1]
        x,y,k = p
        mask = masks[k]
        for dx,dy,length in MOVES:
            a,b = x+dx,y+dy
            if 0<=a<width and 0<=b<height and mask[b,a] and mask[b,x] and mask[y,a]:
                queue((a,b,k),cost+length,p)
        if via_ok[y,x] and masks[1-k][y,x]:
            queue((x,y,1-k),cost+3.0/grid,p)
    return None


def simplify(pts):
    result = []
    for p in pts:
        if result and math.dist(result[-1],p)<1e-6:
            continue
        if len(result)>=2:
            a,b = result[-2:]
            ux,uy = b[0]-a[0],b[1]-a[1]
            vx,vy = p[0]-b[0],p[1]-b[1]
            if abs(ux*vy-uy*vx)<1e-7 and ux*vx+uy*vy>0:
                result.pop()
        result.append(p)
    return result


def route(plan, width, gap, grid, via, drill, hole_keepout):
    if not 0<drill<via or min(width,gap,grid)<=0 or hole_keepout<0:
        raise ValueError("Invalid trace, clearance, grid, via or hole settings")
    pads, holes = collect(plan,hole_keepout)
    size = plan["size_mm"]
    outline = box(0,0,*size)
    if any(math.ceil(v/grid)>800 for v in size) or min(size)<=0:
        raise ValueError("Choose a grid suitable for a small rectangular board")
    for ref,(_,_,_,land) in pads.items():
        if not outline.covers(land.buffer(gap)) or land.intersects(holes):
            raise ValueError(f"Move {ref}: pad reaches the edge margin or mounting keepout")
    for (a,p),(b,q) in itertools.combinations(pads.items(),2):
        if p[0]!=q[0] and p[3].distance(q[3])<gap:
            raise ValueError(f"Move {a} or {b}: pad clearance is {p[3].distance(q[3]):.3f} mm")
    by_net = defaultdict(list)
    for key,p in pads.items():
        by_net[p[0]].append(key)
    xs,ys = [np.arange(math.floor(v/grid)+1)*grid for v in size]
    xx,yy = xs[None,:],ys[:,None]
    inset = grid/math.sqrt(2)+0.005
    pad_union = union_all([p[3] for p in pads.values()])
    order = sorted(by_net,key=lambda net:(-len(by_net[net]),net))
    failure = ""
    for trial_order in (order, list(reversed(order))):
        routes, vias, copper = [], [], [[],[]]
        for net in trial_order:
            keys = sorted(by_net[net])
            obstacles = [union_all([g for n,g in copper[k] if n!=net]+
                          [p[3] for p in pads.values() if p[0]!=net and k in p[2]]) for k in (0,1)]
            def free(objects,radius):
                margin = radius+gap+inset
                blocked = union_all([objects.buffer(margin),holes.buffer(radius+inset)])
                return ((xx>=margin)&(xx<=size[0]-margin)&(yy>=margin)&(yy<=size[1]-margin)
                        & ~intersects_xy(blocked,xx,yy))
            masks = [free(g,width/2) for g in obstacles]
            via_ok = free(union_all([*obstacles,pad_union]),via/2)
            tree, rest = [keys[0]],set(keys[1:])
            while rest:
                _,a,b = min((math.dist(pads[a][1],pads[b][1]),a,b) for a in tree for b in rest)
                path = connect(pads[a],pads[b],masks,via_ok,grid)
                if path is None:
                    failure = f"{net}: no path between {a} and {b}"
                    break
                sections = []
                for x,y,k in path:
                    xy = (round(x*grid,7),round(y*grid,7))
                    if not sections or sections[-1][0]!=k:
                        if sections and not any(v[:3]==[net,*xy] for v in vias):
                            vias.append([net,*xy,drill,via])
                            for layer in (0,1):
                                copper[layer].append((net,Point(xy).buffer(via/2)))
                        sections.append((k,[]))
                    sections[-1][1].append(xy)
                sections[0][1].insert(0,pads[a][1])
                sections[-1][1].append(pads[b][1])
                for k,points in sections:
                    pts = simplify(points)
                    if len(pts)>1:
                        geom = LineString(pts)
                        if not obstacles[k].is_empty and geom.distance(obstacles[k])+1e-6<gap+width/2:
                            raise ValueError(f"Off-grid access at {a} or {b} breaches clearance; revise placement or grid")
                        copper[k].append((net,geom.buffer(width/2)))
                        routes.append([net,k+1,width,pts])
                tree.append(b)
                rest.remove(b)
            if rest:
                break
        else:
            return dict(plan,routes=routes,vias=vias)
    raise ValueError(f"{failure}. Revise placement or grid and retry")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--width", type=float, required=True, help="trace width in mm for all nets")
    parser.add_argument("--clearance", type=float, required=True)
    parser.add_argument("--grid", type=float, default=.2)
    parser.add_argument("--via", type=float, default=.65, help="finished copper diameter in mm")
    parser.add_argument("--drill", type=float, default=.30)
    parser.add_argument("--mount-keepout", type=float, default=0, help="copper-free diameter at each NPTH in mm")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text("utf-8-sig"))
    routed = route(plan,args.width,args.clearance,args.grid,args.via,args.drill,args.mount_keepout)
    with args.output.open("x",encoding="utf8") as file:
        json.dump(routed,file,ensure_ascii=False,indent=2)
    print(f"{len(routed['routes'])} route sections, {len(routed['vias'])} vias")

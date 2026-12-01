"""Check a routed pilot link in EasyEDA Pro before expanding a four- or six-layer design.

The CSV lists reference,pin,net using the header ref,pin,net. Net identities and
physical layer numbers must come from the design brief or verified pinout.
Uses only the standard library. This is an early source check, not final CAM.
"""
import argparse
import itertools
import json
import math
from pathlib import Path
import sys
import zipfile

from check_reference_copper import footprint_pads, native_pad_coordinates
from compare_enets import read_enet, read_expectations
from review_routes import board_records, route_inventory


def audit(source, sch, pcb, expectations, count, net, layers, selector=None):
    pins = read_expectations(expectations)
    wanted = {f"{ref}_{pin}" for (ref,pin),name in pins.items() if name==net}
    if not net.strip() or len(wanted)<2 or len(set(layers))!=len(layers) or any(n<1 or n>count for n in layers):
        raise ValueError("Provide two distinct expected endpoints for the pilot net and valid physical routing layers")
    report = dict(scope="pilot_source_only", net=net, expected_copper_layers=count,
                  expected_signal_layers=sorted(layers), findings=[], needs_review=[])
    board,digest=board_records(source,selector,inventory=True)
    inv=route_inventory(board,[net])
    stack=inv["native_copper_stack"]
    trace=inv["nets"][net]
    actual=sorted(r["stack_position"] for r in trace["layers"] if r["stack_position"] is not None)
    report.update(source_sha256=digest, native_stack=stack, signal_layers=actual,
                  segments=sum(r["segment_count"] for r in trace["layers"]), vias=len(trace["vias"]))
    if len(stack)!=count or sorted(r["stack_position"] or 0 for r in stack)!=list(range(1,count+1)):
        report["findings"].append("physical_stack_mismatch")
    if not trace["known_net"] or not trace["layers"] or actual!=sorted(layers):
        report["findings"].append("pilot_routing_layers_missing_or_wrong")
    if trace["unmeasured_objects"]:
        report["needs_review"].append({"unsupported_or_ambiguous_geometry":trace["unmeasured_objects"]})
    try:
        left=read_enet(sch,True)
        right=read_enet(pcb,False)
    except (ValueError, OSError) as error:
        report["needs_review"].append({"native_netlist_unavailable":str(error)})
        report["status"]="finding" if report["findings"] else "review"
        return report
    report.update(schematic_sha256=left.digest, pcb_enet_sha256=right.digest, expected_pins=len(pins))
    if not left.project_id or left.project_id!=right.project_id or left.digest==right.digest:
        report["needs_review"].append("independent_matching_native_project_exports_required")
    if left.source_hint!="schematic" or right.source_hint!="pcb":
        report["needs_review"].append("verify_native_document_types")
    for (ref,pin),name in pins.items():
        a,b=left.pins.get((ref,pin)),right.pins.get((ref,pin))
        if a!=name or b!=name:
            report["findings"].append(dict(pin=f"{ref}.{pin}",expected=name,schematic=a,pcb=b))
        if not left.footprints.get(ref) or left.footprints.get(ref)!=right.footprints.get(ref):
            issue={"unresolved_footprint":ref}
            if issue not in report["needs_review"]:
                report["needs_review"].append(issue)
    library=footprint_pads(source)
    points={}
    for name in sorted(set(pins.values())-{""}):
        selected={f"{ref}_{pin}" for (ref,pin),expected in pins.items() if expected==name}
        locations=native_pad_coordinates(board,name,library,[],selected)
        for (ref,pin),expected in pins.items():
            if name!=expected:
                continue
            key=f"{ref}_{pin}"
            if key not in locations:
                report["findings"].append({"missing_native_net_pad":key,"expected":name})
            else:
                points[key]=(name,locations[key])
    report["native_pin_centers_mm"]={key:xy for key,(_,xy) in points.items()}
    for (a,(na,pa)),(b,(nb,pb)) in itertools.combinations(points.items(),2):
        if na!=nb and math.dist(pa,pb)<.002:
            report["findings"].append({"coincident_distinct_net_pads":[a,b],"xy_mm":pa})
    report["status"]="finding" if report["findings"] else "review" if report["needs_review"] else "pilot_checked"
    return report


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for label in ("source","schematic_enet","pcb_enet"):
        cli.add_argument(label,type=Path)
    cli.add_argument("--expect",required=True,type=Path,help="Independent ref,pin,net CSV")
    cli.add_argument("--layers",required=True,type=int,choices=(4,6))
    cli.add_argument("--net",required=True)
    cli.add_argument("--on",required=True,type=int,nargs="+",help="Physical signal layers for this link")
    cli.add_argument("--pcb",help="Board name or UUID when the project contains several PCBs")
    cli.add_argument("--out",type=Path)
    a=cli.parse_args()
    try:
        result=audit(a.source,a.schematic_enet,a.pcb_enet,a.expect,a.layers,a.net,a.on,a.pcb)
    except (ImportError,KeyError,IndexError,TypeError,ValueError,OSError,zipfile.BadZipFile) as error:
        result={"scope":"pilot_source_only","status":"review","reason":str(error)}
    output=json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)
    if a.out:
        a.out.write_text(output+"\n","utf8")
    sys.stdout.reconfigure(encoding="utf8")
    print(output)
    raise SystemExit({"pilot_checked":0,"finding":1,"review":2}[result["status"]])

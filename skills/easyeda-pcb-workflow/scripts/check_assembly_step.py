"""Compare a native EasyEDA Pro assembly STEP's named occurrences to the assembly variant."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re


ID = r"[A-Za-z][A-Za-z0-9_+.-]*\d[A-Za-z0-9_+.-]*"
STR = r"'(?:[^']|'')*'"
START = r"#\d+\s*=\s*NEXT_ASSEMBLY_USAGE_OCCURRENCE\s*\("
ROW = re.compile(START + rf"\s*({STR})\s*,\s*{STR}\s*,\s*(?:{STR}|\$)\s*,\s*#(\d+)\s*,\s*#(\d+)\s*,[^;]*?\)\s*;", re.I)


def check(path, fitted, bare):
    wanted, empty = set(fitted), set(bare)
    if (not wanted or len(wanted) != len(fitted) or len(empty) != len(bare)
            or wanted & empty or not all(re.fullmatch(ID, ref) for ref in wanted | empty)):
        raise ValueError("Supply distinct, valid reference designators for populated and bare positions")
    source = path.read_text(encoding="utf-8-sig", errors="replace").strip()
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    if not source.startswith("ISO-10303-21;") or not source.rstrip().endswith("END-ISO-10303-21;"):
        raise ValueError("A complete STEP Part 21 file is required")
    rows = ROW.findall(source)
    if not rows or len(rows) != len(re.findall(START, source, re.I)):
        raise ValueError("No complete readable assembly occurrence graph")
    children = defaultdict(list)
    child_nodes = set()
    for field, parent, child in rows:
        children[parent].append((field[1:-1].replace("''", "'"), child))
        child_nodes.add(child)
    roots = set(children) - child_nodes
    if len(roots) != 1:
        raise ValueError("Expected one native assembly root")
    counts = Counter()
    unresolved = []
    for label, node in children[roots.pop()]:
        if label.isdecimal():
            continue  # Native board layers use numeric occurrence IDs.
        if not re.fullmatch(ID, label):
            raise ValueError(f"Unrecognized top-level occurrence {label!r}; inspect the STEP in mechanical CAD")
        counts[label] += 1
        if not any(re.fullmatch(re.escape(label) + r"->\d+", child_label) for child_label, _ in children[node]):
            unresolved.append(label)
    if not counts:
        raise ValueError("No designator-bearing component instances in the native assembly")
    found = set(counts)
    issues = {"missing_fitted": sorted(wanted-found), "models_at_bare_positions": sorted(empty&found),
              "unspecified_models": sorted(found-wanted-empty),
              "duplicate_instances": sorted(ref for ref, n in counts.items() if n!=1)}
    status = "fail" if any(issues.values()) else "review" if unresolved else "pass"
    return {"status":status, "component_instances":sorted(found), **issues,
            "unconfirmed_model_children":sorted(unresolved),
            "scope":"Named native assembly instances only. Check lead-to-pad position and fixture volumes in geometry."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("step", type=Path)
    p.add_argument("--fitted", nargs="+", required=True, help="All mounted reference designators")
    p.add_argument("--bare", nargs="+", default=[], help="Copper-only or explicitly unpopulated positions")
    args = p.parse_args()
    try:
        result = check(args.step, args.fitted, args.bare)
    except (OSError, ValueError) as exc:
        result = {"status":"review", "error":str(exc)}
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return {"pass":0,"fail":1,"review":2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())

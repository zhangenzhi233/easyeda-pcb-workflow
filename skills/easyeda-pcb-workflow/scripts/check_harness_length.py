"""Compare the usable length of one harness span with its routed length in each pose."""
import argparse
import json
import math
from pathlib import Path


def number(value, field):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{field} needs a finite number in mm")
    return value


def limits(values, field, allow_unknown):
    if not isinstance(values, list) or len(values) != 2:
        raise ValueError(f"{field} needs [minimum, maximum]")
    lo, hi = values
    for value in values:
        if allow_unknown and value is None:
            continue
        if number(value, field) < 0:
            raise ValueError(f"{field} cannot be negative")
    if lo is not None and hi is not None and lo > hi:
        raise ValueError(f"{field} minimum exceeds its maximum")
    return lo, hi


def routed_length(pose):
    if ("path_mm" in pose) == ("points_mm" in pose):
        raise ValueError("Give exactly one of path_mm and points_mm for each pose")
    if ("path_mm" in pose) == ("points_mm" in pose):
        raise ValueError("Supply one of path_mm or points_mm in each pose")
    if "path_mm" in pose:
        length = number(pose["path_mm"], "path_mm")
    else:
        pts = pose["points_mm"]
        if not isinstance(pts, list) or len(pts) < 2:
            raise ValueError("points_mm needs at least two ordered XYZ points")
        for point in pts:
            if not isinstance(point, list) or len(point) != 3:
                raise ValueError("Each point must have three coordinates in mm")
            for value in point:
                number(value, "points_mm")
        length = math.fsum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    if not math.isfinite(length) or length <= 0:
        raise ValueError("The routed length must be positive and finite")
    return length


def assess(data):
    if not isinstance(data, dict) or not isinstance(data.get("datum"), str) or not data["datum"].strip():
        raise ValueError("Identify the common measurement datum in datum")
    poses = data.get("poses")
    if not isinstance(poses, list) or not poses:
        raise ValueError("Include a measured or modeled pose")
    candidate = data.get("usable_mm")
    if candidate is not None:
        candidate = limits(candidate, "usable_mm", allow_unknown=False)
        if candidate[0] <= 0:
            raise ValueError("Usable harness length must be positive")
    lower, upper = 0.0, math.inf
    rows, missing, failures = {}, [], []
    for pose in poses:
        name = pose.get("name") if isinstance(pose, dict) else None
        if not isinstance(name, str) or not name.strip() or name in rows:
            raise ValueError("Use a distinct, nonempty name for each pose")
        length = routed_length(pose)
        reserve, capacity = limits(pose.get("slack_mm", [None, None]), "slack_mm", allow_unknown=True)
        shortest = length + (reserve or 0.0)
        longest = length + capacity if capacity is not None else math.inf
        lower, upper = max(lower, shortest), min(upper, longest)
        rows[name] = dict(path_mm=round(length, 3), slack_mm=[reserve, capacity],
                          known_length_bounds_mm=[round(shortest, 3), round(longest, 3) if math.isfinite(longest) else None])
        if reserve is None:
            missing.append(f"{name}: required reserve")
        if capacity is None:
            missing.append(f"{name}: stowable reserve")
        if candidate is not None:
            if candidate[0] < shortest - 1e-8:
                failures.append({"pose":name, "short_by_mm":round(shortest-candidate[0], 3)})
            if candidate[1] > longest + 1e-8:
                failures.append({"pose":name, "excess_mm":round(candidate[1]-longest, 3)})
    if lower > upper + 1e-8:
        failures.append({"no_common_length":True, "gap_mm":round(lower-upper, 3)})
    if candidate is None:
        missing.append("candidate length range on the declared datum")
    status = "within_declared_lengths"
    if failures:
        status = "outside_limits"
    elif missing:
        status = "needs_data"
    return dict(status=status, datum=data["datum"], usable_mm=candidate, poses=rows,
                common_known_bounds_mm=[round(lower, 3), round(upper, 3) if math.isfinite(upper) else None],
                findings=failures, missing=missing)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        result = assess(json.loads(args.input.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError) as exc:
        result = {"status":"invalid_input", "reason":str(exc)}
    print(json.dumps(result, ensure_ascii=True, indent=2))
    raise SystemExit({"within_declared_lengths":0,"outside_limits":1,"needs_data":2,"invalid_input":2}[result["status"]])

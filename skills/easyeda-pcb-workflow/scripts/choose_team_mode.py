# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Select the PCB collaboration mode without launching a worker or changing settings."""
import argparse
import json
from pathlib import Path
import tomllib


MODES = ("auto", "codex-only", "with-deepseek")


def installed_mode(profile):
    try:
        data = json.loads(profile.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return "codex-only"
    mode = data.get("default_mode") if isinstance(data, dict) else None
    return mode if mode in MODES else "codex-only"


def harness_enabled(config):
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8-sig"))
        return data["mcp_servers"]["dsh-crew"]["enabled"] is True
    except (KeyError, OSError, TypeError, ValueError):
        return False


def choose(mode, scoped_work, config, phase=None, peak_authorized=False, worker_available=False):
    route = "codex-only"
    allow_peak = False
    if mode == "codex-only":
        reason = "已选择仅 Codex"
    elif not scoped_work:
        reason = "当前工作可直接完成"
    elif not harness_enabled(config):
        reason = "用户级 Harness 开关关闭或无法确认"
    elif phase is None:
        route, reason = "check-pricing", "派活前取本次价格状态并确认受保护通道可用"
    elif phase not in {"off_peak", "peak"} or not worker_available:
        reason = "实时状态或派工通道不可用"
    elif phase == "off_peak" or peak_authorized:
        route, reason = "with-deepseek", "由受保护的 Harness 工具复查本次派发"
        allow_peak = phase == "peak"
    else:
        reason = "当前为高价，本任务没有单次高价协作授权"
    return {"mode": mode, "route": route, "allow_peak_pricing": allow_peak, "reason": reason}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=MODES, help="此次任务明确选择的分工；默认读取安装包")
    parser.add_argument("--scoped-work", action="store_true", help="已有可独立交付且值得委派的工作包")
    parser.add_argument("--phase", choices=("off_peak", "peak", "unknown", "unavailable"),
                        help="本次受保护通道的实时结果；通道不可调用时用 unavailable")
    parser.add_argument("--worker-available", action="store_true", help="本会话可调用受保护的 DSH 派工工具")
    parser.add_argument("--peak-authorized", action="store_true",
                        help="仅在用户明确要求本任务使用 DeepSeek 协作时传入")
    args = parser.parse_args()
    profile = Path(__file__).resolve().parents[1] / "assets" / "team-profile.json"
    mode = args.mode or installed_mode(profile)
    config = Path.home() / ".codex" / "config.toml"
    result = choose(mode, args.scoped_work, config, args.phase, args.peak_authorized, args.worker_available)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Write power-connectivity.json from separately captured VPWR and VGND logs."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import re


NETS = ("VPWR", "VGND")
MARKER_CODES = ("PSM-0038", "PSM-0039", "PSM-0043")
COORD = r"-?\d+(?:\.\d+)?"
SHORT = re.compile(
    r"\[WARNING PSM-0043\] Shorted shape on net (?P<net>\S+) to instance "
    r"lanes(?:\[[01]\]|\\\[[01]\\\])\.present\.store\.impl\.sram at "
    rf"\((?P<x_min>{COORD})um, (?P<y_min>{COORD})um\) - "
    rf"\((?P<x_max>{COORD})um, (?P<y_max>{COORD})um\), layer: Metal4\."
)
Y_MIN = Decimal("77.355")
Y_MAX = Decimal("83.475")


def allowed_short(line, net):
    match = SHORT.fullmatch(line)
    return (
        match is not None
        and match["net"] == net
        and Decimal(match["x_min"]) < Decimal(match["x_max"])
        and Y_MIN <= Decimal(match["y_min"]) < Decimal(match["y_max"]) <= Y_MAX
    )


def inspect_log(path, net):
    problems = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        lines = []
        problems.append("log unavailable")
    lines = [line.strip() for line in lines]
    markers = {code: [line for line in lines if re.search(rf"\b{code}\b", line)] for code in MARKER_CODES}
    counts = {code: len(entries) for code, entries in markers.items()}
    rejected = [line for line in markers["PSM-0043"] if not allowed_short(line, net)]
    success = f"[INFO PSM-0040] All shapes on net {net} are connected."
    known_failure = f"[ERROR PSM-0069] Check connectivity failed on {net}."
    marker_counts = [
        int(match[1]) for line in lines
        if (match := re.fullmatch(rf"PSM marker count for {net}: (\d+)", line))
    ]
    if success not in lines and not marker_counts:
        problems.append("no check completion evidence for this net")
    if counts["PSM-0038"] or counts["PSM-0039"]:
        problems.append("unconnected shapes or instances")
    if rejected:
        problems.append("short outside the reviewed SRAM obstruction")
    if marker_counts and marker_counts != [sum(counts.values())]:
        problems.append("marker count disagrees with the log")
    if any(re.search(r"\bPSM-00(?:42|44)\b", line) for line in lines):
        problems.append("unconnected nodes or incomplete short checking")
    if any(
        line.startswith("Power connectivity Tcl error:")
        or (line.startswith("[ERROR ") and line != known_failure)
        for line in lines
    ):
        problems.append("unexpected OpenROAD or Tcl error")
    if known_failure in lines and (not counts["PSM-0043"] or success in lines):
        problems.append("failed check without a consistent short report")
    if success in lines and any(counts.values()):
        problems.append("connected status conflicts with reported markers")
    return {
        "log": path.name,
        "counts": counts,
        "marker_count": marker_counts[0] if len(marker_counts) == 1 else None,
        "allowed_shorts": counts["PSM-0043"] - len(rejected),
        "rejected_shorts": rejected,
        "problems": problems,
        "verdict": "FAIL" if problems else "PASS",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vpwr_log", type=Path)
    parser.add_argument("vgnd_log", type=Path)
    parser.add_argument("--output", type=Path, default=Path("power-connectivity.json"))
    args = parser.parse_args()
    nets = {net: inspect_log(path, net) for net, path in zip(NETS, (args.vpwr_log, args.vgnd_log))}
    verdict = "PASS" if all(result["verdict"] == "PASS" for result in nets.values()) else "FAIL"
    args.output.write_text(json.dumps({"verdict": verdict, "nets": nets}, indent=2) + "\n", encoding="utf-8")
    for net, result in nets.items():
        counts = ", ".join(f"{code}={count}" for code, count in result["counts"].items())
        print(f"{net} {result['verdict']} | {counts} | {result['log']}")
    print(f"Power connectivity {verdict} | {args.output}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Check recorded sign-off results in one downloaded GDS_logs runs/wokwi directory."""

import argparse
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re


def last_step(run, step):
    candidates = []
    for path in run.glob(f"*-{step}*"):
        match = re.fullmatch(rf"(\d+)-{step}(?:-(\d+))?", path.name)
        if match and path.is_dir():
            order, repeat = match.groups()
            candidates.append((int(order), int(repeat or 0), path))
    return max(candidates)[2] if candidates else run / f"*-{step}"


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def read_json(path):
    try:
        data = json.loads(read_text(path))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def timing_rows(report):
    """LibreLane dev8 and rc1 use the same 13 columns under different headers."""
    lines = read_text(report).splitlines()
    headers = [line.strip("┃").split("┃") for line in lines if line.startswith("┃")]
    if not lines or not lines[-1].startswith("└") or not headers:
        return {}
    if any(len(line) != 13 for line in headers):
        return {}
    titles = [" ".join(cell.strip() for cell in column).strip() for column in zip(*headers)]
    for index, prefix in (
        (0, "Corner/Group"), (1, "Hold W"), (4, "Hold Vio"), (6, "Setup W"),
        (9, "Setup Vio"), (11, "Max Cap"), (12, "Max Slew"),
    ):
        if not " ".join(titles[index].split()).startswith(prefix):
            return {}
    rows = {}
    for line in lines:
        if not line.startswith("│"):
            continue
        fields = [field.strip() for field in line.strip("│").split("│")]
        if len(fields) != 13 or not fields[0] or fields[0] in rows:
            return {}
        rows[fields[0]] = fields
    return rows if len(rows) > 1 and "Overall" in rows else {}


def timing_check(rows, slack_col, count_col):
    details = []
    passed = True
    for corner, fields in rows.items():
        slack, count = Decimal(fields[slack_col]), int(fields[count_col])
        if not slack.is_finite() or count < 0:
            raise ValueError("invalid timing value")
        passed &= slack >= 0 and count == 0
        details.append(f"{corner} WS {slack:+f} ns, {count} violations")
    return passed, " | ".join(details)


def electrical_check(rows, column):
    counts = {corner: int(fields[column]) for corner, fields in rows.items()}
    if min(counts.values()) < 0:
        raise ValueError("invalid violation count")
    return not any(counts.values()), ", ".join(f"{corner}={count}" for corner, count in counts.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="path to the downloaded runs/wokwi directory")
    run = parser.parse_args().run
    results = []

    def record(check, path, result=None, detail="no usable result"):
        status = "MISSING" if result is None else "PASS" if result else "FAIL"
        print(f"{check} {status} | {detail} | {path.relative_to(run)}")
        results.append(status)

    timing = last_step(run, "openroad-stapostpnr") / "summary.rpt"
    rows = timing_rows(timing)
    configured = read_json(timing.parent / "config.json").get("STA_CORNERS", [])
    if not isinstance(configured, list) or any(not isinstance(corner, str) for corner in configured):
        rows = {}
        configured = []
    missing = set(configured) - rows.keys()
    for name, check, columns in (
        ("Setup", timing_check, (6, 9)),
        ("Hold", timing_check, (1, 4)),
        ("Max slew", electrical_check, (12,)),
        ("Max cap", electrical_check, (11,)),
    ):
        if not rows or missing:
            detail = "missing configured corners: " + ", ".join(sorted(missing)) if missing else "no usable summary"
            record(name, timing, detail=detail)
            continue
        try:
            passed, detail = check(rows, *columns)
        except (InvalidOperation, ValueError):
            record(name, timing, detail="invalid value in summary")
        else:
            record(name, timing, passed, detail)

    drc = last_step(run, "checker-trdrc") / "state_in.json"
    metrics = read_json(drc).get("metrics", {})
    count = metrics.get("route__drc_errors") if isinstance(metrics, dict) else None
    if type(count) is int and count >= 0:
        record("Routing DRC", drc, count == 0, f"{count} errors")
    else:
        record("Routing DRC", drc)

    antenna_step = last_step(run, "openroad-checkantennas")
    antenna = antenna_step / f"{antenna_step.name.split('-', 1)[1]}.log"
    matches = re.findall(r"^\[INFO ANT-0002\] Found (\d+) net violations\.$", read_text(antenna), re.M)
    if len(matches) == 1:
        count = int(matches[0])
        record("Antenna", antenna, count == 0, f"{count} violating nets")
    else:
        record("Antenna", antenna)

    # Both Netgen's verdict and LibreLane's error count must be present and clean.
    lvs = last_step(run, "netgen-lvs")
    report = lvs / "reports" / "lvs.netgen.rpt"
    verdicts = re.findall(r"^Final result: (.+)$", read_text(report), re.M)
    metrics = read_json(lvs / "state_out.json").get("metrics", {})
    count = metrics.get("design__lvs_error__count") if isinstance(metrics, dict) else None
    if len(verdicts) == 1 and type(count) is int and count >= 0:
        verdict = verdicts[0].strip()
        record("LVS", report, verdict == "Circuits match uniquely." and count == 0,
               f"{verdict} {count} errors")
    else:
        record("LVS", report)

    final = run / "final"
    gds = sorted(path for path in final.rglob("*.gds") if path.is_file())
    if gds:
        record("Flow finished", gds[0], True, f"{len(gds)} GDS file(s)")
    else:
        record("Flow finished", final, detail="0 GDS files")

    power = run / "power-connectivity.json"
    verdict = read_json(power).get("verdict")
    if power.is_file():
        record("Power connectivity", power, verdict == "PASS", f"verdict={verdict or 'invalid'}")
    else:
        record("Power connectivity", power)
    return 0 if all(result == "PASS" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

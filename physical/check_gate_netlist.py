"""Diagnostic pin-level simulation of an explicit physical checkpoint netlist.

This does not replace official final-netlist simulation, timing or precheck.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REV = "e73adb4045731ddec21634146d536380057f6a26"
MODELS = {
    "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
    "sg13cmos5l_stdcell.v": "485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735",
}
# Exact upstream bytes, including its license header.


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path)
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "build/gate-diagnostic")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    models = ROOT / "build/pdk/stdcell-models"
    models.mkdir(parents=True, exist_ok=True)
    for name, expected in MODELS.items():
        path = models / name
        if not path.exists():
            url = f"https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{REV}/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/{name}"
            path.write_bytes(urllib.request.urlopen(url, timeout=60).read())
        if sha(path) != expected:
            raise ValueError(f"Unexpected PDK model bytes: {path}")
    subprocess.run([sys.executable, "physical/fetch_sram_views.py", "--models-only"], cwd=ROOT, check=True)
    files = [*(models / n for n in MODELS),
             ROOT / "build/pdk/sram/RM_IHPSG13_1P_core_behavioral_bm_bist.v",
             ROOT / "build/pdk/sram/RM_IHPSG13_1P_256x32_c2_bm_bist.v",
             args.netlist.resolve(), ROOT / "verification/tb_top.sv"]
    report = {"source_run": args.source_run, "runner_sha256": sha(Path(__file__)),
              "audit_commit": os.environ.get("GITHUB_SHA"), "pdk_revision": REV,
              "scope": "Diagnostic public-pin simulation of explicit checkpoint netlist, without SDF. Not final physical acceptance.",
              "files_sha256": {str(p): sha(p) for p in files}, "steps": [], "status": "FAIL"}
    iv, vv = shutil.which("iverilog"), shutil.which("vvp")
    if not iv or not vv:
        raise RuntimeError("Icarus iverilog and vvp must be on PATH")
    report["tools"] = {tool: subprocess.run([exe, "-V"], capture_output=True, text=True).stdout for tool, exe in [("iverilog", iv), ("vvp", vv)]}
    commands = [[iv, "-g2012", "-DFUNCTIONAL", "-DSIM", "-s", "tb_top", "-o", str(output / "top.vvp"), *map(str, files)],
                [vv, str(output / "top.vvp")]]
    for command in commands:
        try:
            proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=args.timeout)
            step = {"command": command, "exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        except subprocess.TimeoutExpired:
            step = {"command": command, "exit_code": None, "status": "TIMEOUT"}
        report["steps"].append(step)
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(step), flush=True)
        if step["exit_code"] != 0:
            return 1
    if "PASS tb_top" in report["steps"][-1]["stdout"]:
        report["status"] = "PASS"
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

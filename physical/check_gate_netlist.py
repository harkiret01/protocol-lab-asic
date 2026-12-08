"""Diagnostic pin-level simulation of an explicit physical checkpoint netlist.

This does not replace official final-netlist simulation, timing or precheck.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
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


def source_model_contract(config: dict, lock: dict) -> dict:
    """Check actual checkpoint paths, not merely the expected precheck PDK pin."""
    if config.get("PDK") != "ihp-sg13cmos5l" or config.get("STD_CELL_LIBRARY") != "sg13cmos5l_stdcell":
        raise ValueError("checkpoint PDK/standard-cell library differs from diagnostic models")
    if config.get("DESIGN_NAME") != "tt_um_harkiret_protocol_lab":
        raise ValueError("checkpoint design name differs from public-pin bench")
    if config.get("meta", {}).get("step") != "Project.AuditSramPower":
        raise ValueError("configuration is not from the source SRAM power-audit checkpoint")
    pdk_root = PurePosixPath(config["PDK_ROOT"])
    if not pdk_root.is_absolute() or pdk_root.name != REV or pdk_root.parent.name != "versions":
        raise ValueError("actual checkpoint PDK_ROOT does not select the pinned revision")
    if lock.get("pdk_revision") != REV or lock.get("macro") != "RM_IHPSG13_1P_256x32_c2_bm_bist":
        raise ValueError("SRAM lock revision/macro differs from actual checkpoint contract")
    if any(f"/IHP-Open-PDK/{REV}/" not in item.get("url", "") for item in lock["files"].values()):
        raise ValueError("SRAM lock contains a view URL from another revision")
    prefix = str(pdk_root / "ihp-sg13cmos5l/libs.ref")
    standard = prefix + "/sg13cmos5l_stdcell"
    model_paths = config.get("CELL_VERILOG_MODELS")
    if model_paths != [standard + "/verilog/sg13cmos5l_stdcell.v"]:
        raise ValueError("actual checkpoint CELL_VERILOG_MODELS differs from pinned standard-cell model")
    cell_libs = config.get("CELL_LIBS", {})
    expected_libs = {standard + "/lib/sg13cmos5l_stdcell_" + suffix + ".lib" for suffix in
                     ("typ_1p20V_25C", "fast_1p32V_m40C", "slow_1p08V_125C")}
    if not isinstance(cell_libs, dict) or set(p for paths in cell_libs.values() for p in paths) != expected_libs:
        raise ValueError("actual checkpoint CELL_LIBS does not match the pinned library paths")
    macro = lock["macro"]
    macros = config.get("MACROS", {})
    if set(macros) != {macro}:
        raise ValueError("checkpoint macros differ from the single supported SRAM type")
    spec = macros[macro]
    macro_prefix = prefix + "/sg13cmos5l_sram"
    for kind in ("gds", "lef"):
        if spec.get(kind) != [f"{macro_prefix}/{kind}/{macro}.{kind}"]:
            raise ValueError(f"actual SRAM {kind} path differs from pinned macro")
    macro_libs = {p for paths in spec.get("lib", {}).values() for p in paths}
    expected_macro_libs = {macro_prefix + "/lib/" + name for name in lock["files"] if name.endswith(".lib")}
    if macro_libs != expected_macro_libs or not macro_libs:
        raise ValueError("actual SRAM Liberty paths differ from checksum-pinned macro views")
    if any(spec.get(kind) for kind in ("vh", "nl", "pnl")):
        raise ValueError("checkpoint contains an unsupported alternate macro netlist/model")
    instances = sorted(spec.get("instances", {}))
    if instances != [f"lanes[{i}].present.store.impl.sram" for i in range(2)]:
        raise ValueError("checkpoint does not contain the expected two SRAM instances")
    return {"actual_pdk": config["PDK"], "actual_pdk_root": str(pdk_root),
            "actual_librelane_version": config["meta"].get("librelane_version"),
            "actual_cell_verilog_models": model_paths, "actual_cell_libs": cell_libs,
            "actual_sram_paths": {key: spec[key] for key in ("gds", "lef", "lib")},
            "actual_sram_instances": instances,
            "udp_support_model": "sg13cmos5l_udp.v from the same pinned revision",
            "sram_alias": lock.get("cm5l_note")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path)
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--source-config", type=Path, required=True)
    parser.add_argument("--source-state", type=Path, required=True)
    parser.add_argument("--source-run-metadata", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "build/gate-diagnostic")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = {"source_run": args.source_run, "runner_sha256": sha(Path(__file__)),
              "audit_commit": os.environ.get("GITHUB_SHA"), "pdk_revision": REV,
              "scope": "Diagnostic public-pin simulation of explicit checkpoint netlist, without SDF. Not final physical acceptance.",
              "files_sha256": {}, "steps": [], "status": "FAIL"}
    def save():
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    save()  # A failed prerequisite must not leave an old PASS report in place.
    try:
        if not args.source_run.isdecimal() or args.timeout <= 0:
            raise ValueError("source run must be numeric and timeout must be positive")
        lock_path = ROOT / "physical/sram_views.lock.json"
        config = json.loads(args.source_config.read_text(encoding="utf-8"))
        state = json.loads(args.source_state.read_text(encoding="utf-8"))
        source_run = json.loads(args.source_run_metadata.read_text(encoding="utf-8"))
        if (source_run.get("id") != int(args.source_run) or source_run.get("path") != ".github/workflows/gds.yaml"
                or source_run.get("status") != "completed"):
            raise ValueError("source-run metadata does not describe the requested completed GDS run")
        if not re.fullmatch(r"[0-9a-f]{40}", source_run.get("head_sha", "")):
            raise ValueError("source-run metadata lacks a full source commit")
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        report["source_models"] = source_model_contract(config, lock)
        report["source_commit"] = source_run["head_sha"]
        report["source_conclusion"] = source_run.get("conclusion")
        report["original_netlist_path"] = state["nl"]
        suffix = state["nl"].split("/runs/wokwi/", 1)[1]
        if not args.netlist.resolve().as_posix().endswith("/runs/wokwi/" + suffix):
            raise ValueError("selected netlist path differs from source checkpoint state")
        if args.source_state.resolve().parent != args.source_config.resolve().parent:
            raise ValueError("source state and configuration must belong to the same checkpoint")
        provenance = [args.source_config.resolve(), args.source_state.resolve(),
                      args.source_run_metadata.resolve(), lock_path]
        report["provenance_sha256"] = {str(path): sha(path) for path in provenance}
        report["netlist_sha256_before"] = sha(args.netlist.resolve())
        save()
        models = ROOT / "build/pdk/stdcell-models"
        models.mkdir(parents=True, exist_ok=True)
        for name, expected in MODELS.items():
            path = models / name
            if not path.exists():
                url = f"https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{REV}/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/{name}"
                path.write_bytes(urllib.request.urlopen(url, timeout=60).read())
            if sha(path) != expected:
                raise ValueError(f"Unexpected PDK model bytes: {path}")
        fetch = [sys.executable, "physical/fetch_sram_views.py", "--models-only"]
        fetched = subprocess.run(fetch, cwd=ROOT, capture_output=True, text=True, timeout=args.timeout)
        report["model_fetch"] = {"command": fetch, "exit_code": fetched.returncode,
                                 "stdout": fetched.stdout, "stderr": fetched.stderr}
        fetched.check_returncode()
        files = [*(models / n for n in MODELS),
                 ROOT / "build/pdk/sram/RM_IHPSG13_1P_core_behavioral_bm_bist.v",
                 ROOT / "build/pdk/sram/RM_IHPSG13_1P_256x32_c2_bm_bist.v",
                 args.netlist.resolve(), ROOT / "verification/tb_top.sv"]
        report["files_sha256"] = {str(path): sha(path) for path in files}
        iv, vv = shutil.which("iverilog"), shutil.which("vvp")
        if not iv or not vv:
            raise RuntimeError("Icarus iverilog and vvp must be on PATH")
        report["tools"] = {}
        for tool, executable in (("iverilog", iv), ("vvp", vv)):
            version = subprocess.run([executable, "-V"], capture_output=True, text=True, timeout=30)
            report["tools"][tool] = {"path": executable, "binary_sha256": sha(Path(executable)), "exit_code": version.returncode,
                                     "stdout": version.stdout, "stderr": version.stderr}
            version.check_returncode()
        commands = [[iv, "-g2012", "-DFUNCTIONAL", "-DSIM", "-s", "tb_top", "-o", str(output / "top.vvp"), *map(str, files)],
                    [vv, str(output / "top.vvp")]]
        for command in commands:
            try:
                proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=args.timeout)
                step = {"command": command, "exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
            except subprocess.TimeoutExpired:
                step = {"command": command, "exit_code": None, "status": "TIMEOUT"}
            report["steps"].append(step)
            save()
            print(json.dumps(step), flush=True)
            if step["exit_code"] != 0:
                return 1
        report["inputs_unchanged"] = all(sha(Path(path)) == expected for path, expected in
                                         {**report["files_sha256"], **report["provenance_sha256"]}.items())
        if not report["inputs_unchanged"]:
            raise ValueError("a model, source, checkpoint or provenance file changed during the diagnostic")
        passes = re.findall(r"^PASS tb_top checks=(\d+)\s*$", report["steps"][-1]["stdout"], re.MULTILINE)
        if len(passes) == 1 and int(passes[0]) > 0:
            report["checks"] = int(passes[0])
            report["status"] = "PASS"
        else:
            report["error"] = "simulator did not emit exactly one completed public-pin bench result"
    except Exception as exc:
        report["status"] = "FAIL"
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["failure_kind"] = "infrastructure_or_provenance_error"
        print(report["error"], flush=True)
    finally:
        save()
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

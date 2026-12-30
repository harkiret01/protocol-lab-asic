#!/usr/bin/env python3
"""Compile and execute independent Icarus benches; emit honest reproducible evidence."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
SUITES = {
    "core": ("tb_core", ["src/pl_engine.v", "verification/tb_core.sv"]),
    "l1": ("tb_l1", ["src/pl_engine.v", "verification/tb_l1.sv"]),
    "core256": ("tb_core", ["src/pl_engine.v", "verification/tb_core.sv"]),
    "fifo": ("tb_fifo", ["src/pl_fifo.v", "verification/tb_fifo.sv"]),
    "protocols": ("tb_protocols", ["src/pl_engine.v", "verification/tb_protocols.sv"]),
    "firmware": ("tb_firmware_protocols", ["src/pl_engine.v", "verification/tb_firmware_protocols.sv"]),
    "top": ("tb_top", ["src/pl_engine.v", "src/pl_receiver.v", "src/pl_fifo.v", "src/pl_ihp_sram.v", "src/pl_store.v", "src/pl_host.v", "src/project.v", "verification/tb_top.sv"]),
    "top_sram": ("tb_top", ["src/pl_engine.v", "src/pl_receiver.v", "src/pl_fifo.v", "src/pl_ihp_sram.v", "src/pl_store.v", "src/pl_host.v", "src/project.v", "verification/tb_top.sv"]),
    "timer": ("tb_timer", ["src/pl_engine.v", "verification/tb_timer.sv"]),
}

def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def execute(argv: list[str], env: dict[str, str], timeout: int) -> dict:
    try:
        proc = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
        return {"command": argv, "exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
    except subprocess.TimeoutExpired as err:
        return {"command": argv, "exit_code": None, "status": "TIMEOUT", "stdout": str(err.stdout or ""), "stderr": str(err.stderr or "")}

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=[*SUITES, "all", "formal-engine"], default="all")
    parser.add_argument("--tool-dir", type=Path)
    parser.add_argument("--pdk-model-dir", type=Path, help="Directory containing the two unmodified IHP SRAM Verilog models")
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build" / "verification")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    env = os.environ.copy()
    tool_dir = args.tool_dir or ROOT.parents[1] / "work" / "tools" / "oss-cad-suite"
    if tool_dir.is_dir():
        env["PATH"] = os.pathsep.join([str(tool_dir / "bin"), str(tool_dir / "lib"), env.get("PATH", "")])
    if args.suite == "formal-engine":
        return subprocess.run([sys.executable, "verification/formal_engine.py", "--check-top"], cwd=ROOT, env=env).returncode
    iv = shutil.which("iverilog", path=env.get("PATH"))
    vv = shutil.which("vvp", path=env.get("PATH"))
    args.build_dir.mkdir(parents=True, exist_ok=True)
    selected = list(SUITES) if args.suite == "all" else [args.suite]
    model_dir = args.pdk_model_dir
    if model_dir is None:
        model_dir = next((p for p in [ROOT / "build/pdk/sram", ROOT.parents[1] / "work/pdk/sram"] if p.is_dir()), ROOT / "build/pdk/sram")
    sram_models = [model_dir / "RM_IHPSG13_1P_256x32_c2_bm_bist.v", model_dir / "RM_IHPSG13_1P_core_behavioral_bm_bist.v"]
    source_paths = sorted(set(p for name in selected for p in SUITES[name][1]))
    if "top_sram" in selected: source_paths += [str(p) for p in sram_models]
    program_paths = sorted(ROOT.glob("programs/*.hex"))
    report = {
        "evidence_level": "RTL simulation",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "sources_sha256": {p: digest(ROOT / p) for p in source_paths if (ROOT / p).is_file()},
        "programs_sha256": {str(p.relative_to(ROOT)): digest(p) for p in program_paths},
        "runner_sha256": digest(Path(__file__)),
        "suites": {},
        "limitations": "No physical, gate-level, analog/metastability or fabricated-silicon claims.",
    }
    if not iv or not vv:
        report.update(status="BLOCKED", reason="iverilog/vvp unavailable; set --tool-dir or PATH")
    else:
        report["tools"] = {"iverilog": execute([iv, "-V"], env, 20), "vvp": execute([vv, "-V"], env, 20)}
        for name in selected:
            top, sources = SUITES[name]
            sources = list(sources)
            compile_flags = ["-Ptb_core.IMEM_AW=8"] if name == "core256" else []
            if name == "top_sram":
                sources += [str(p) for p in sram_models]
                compile_flags += ["-DSIM", "-DFUNCTIONAL", "-DPL_USE_IHP_SRAM"]
            missing = [p for p in sources if not (ROOT / p).is_file()]
            if missing:
                report["suites"][name] = {"status": "BLOCKED", "missing": missing}
                print(f"BLOCKED {name}: missing {', '.join(missing)}")
                continue
            executable = args.build_dir / f"{name}.vvp"
            compile_result = execute([iv, "-g2012", "-Wall", *compile_flags, "-s", top, "-o", str(executable), *sources], env, args.timeout)
            result = {"compile": compile_result}
            if compile_result["exit_code"] != 0:
                result["status"] = "FAIL"
            else:
                argv = [vv, str(executable)]
                if name == "firmware":
                    argv = [sys.executable, "verification/firmware_protocols.py",
                            "--rtl", str(executable), "--vvp", vv,
                            "--build-dir", str(args.build_dir / "firmware")]
                result["run"] = execute(argv, env, args.timeout)
                result["status"] = "PASS" if result["run"]["exit_code"] == 0 and f"PASS {top}" in result["run"]["stdout"] else "FAIL"
            report["suites"][name] = result
            print(f"{result['status']} {name}")
            print(result.get("run", compile_result)["stdout"].strip())
            if result["status"] != "PASS":
                print(result.get("run", compile_result)["stderr"].strip(), file=sys.stderr)
        report["status"] = "PASS" if all(r["status"] == "PASS" for r in report["suites"].values()) else "FAIL"
    target = args.build_dir / f"report-{args.suite}.json"
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Evidence: {target}")
    return 0 if report["status"] == "PASS" else 1

if __name__ == "__main__":
    raise SystemExit(main())

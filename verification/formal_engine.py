#!/usr/bin/env python3
"""Run the fetch-address contract preflight on unmodified engine RTL."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil

from run import ROOT, digest, execute

OUT = ROOT / "build" / "formal-engine"
PROPERTIES = ROOT / "verification" / "engine_formal.sv"
BOUND = 6
COUNTEREXAMPLE = "SAT proof finished - model found: FAIL!"
WITNESS = "SAT solving finished - model found:"
PROVEN = "Induction step proven: SUCCESS!"


def solve(yosys: str, path: Path, options: str, stem: str) -> tuple[dict, str]:
    """Keep the SAT inputs, complete log and any model in the artifact."""
    proof = path / "engine.ys"
    log = path / f"{stem}.log"
    vcd = path / f"{stem}.vcd"
    if vcd.exists():
        vcd.unlink()
    trace = ("-show-ports -show state -show pc -show proof_previous_addr "
             "-show proof_fetch_authorized -show proof_compare_valid")
    command = (
        f'script {proof.relative_to(ROOT)}; '
        f'sat -set-assumes -set-def-inputs -set-init-def -timeout 40 {options} '
        f'{trace} -dump_vcd {vcd.relative_to(ROOT)}'
    )
    result = execute([yosys, "-p", command], os.environ.copy(), 60)
    output = result.pop("stdout")
    log.write_text(output + result.pop("stderr"), encoding="utf-8")
    return {
        "exit_code": result["exit_code"],
        "log": str(log.relative_to(OUT)),
        "trace": str(vcd.relative_to(OUT)) if vcd.is_file() else None,
    }, output


def prove_variant(yosys: str, label: str, rtl_dir: Path, source_ref: str | None) -> dict:
    source = rtl_dir / "pl_engine.v"
    rtl = source.read_text(encoding="utf-8")
    if len(re.findall(r"^endmodule\s*$", rtl, flags=re.MULTILINE)) != 1:
        raise ValueError(f"{label}: expected exactly one engine module")
    path = OUT / label
    path.mkdir(parents=True, exist_ok=True)
    instrumented = path / "pl_engine.v"
    instrumented.write_text(rtl.replace("endmodule", PROPERTIES.read_text(encoding="utf-8")
                                        + "\nendmodule", 1), encoding="utf-8")

    parameters = ["IMEM_AW"]
    if re.search(r"\binput\s+wire\s+l1_i\b", rtl):
        parameters.append("L1_SUPPORTED")
    if re.search(r"\binput\s+wire\s+shifter_i\b", rtl):
        parameters.append("SHIFTER_SUPPORTED")
    settings = " ".join(f"-set {name} {8 if name == 'IMEM_AW' else 1}" for name in parameters)
    (path / "engine.ys").write_text(
        f'read_verilog -formal -sv {instrumented.relative_to(ROOT)}\n'
        f"chparam {settings} pl_engine\n"
        "prep -top pl_engine -flatten\n"
        "memory_map; opt; async2sync; chformal -lower; opt\n",
        encoding="utf-8",
    )

    check, output = solve(yosys, path, f"-seq {BOUND} -prove-asserts", "fetch-address")
    check.update(method="bounded SAT falsification", bound=BOUND)
    if check["exit_code"] == 0 and COUNTEREXAMPLE in output and check["trace"]:
        check["status"] = "COUNTEREXAMPLE"
    elif check["exit_code"] == 0 and "SAT proof finished - no model found: SUCCESS!" in output:
        check["status"] = "PASS"
        induction, output = solve(yosys, path, "-tempinduct -seq 2 -maxsteps 6 -prove-asserts",
                                  "fetch-address-induction")
        k = re.findall(r"\[induction step (\d+)\]", output)
        if induction["exit_code"] == 0 and PROVEN in output and k:
            check.update(method="k-induction", bound=None, induction_depth=int(k[-1]))
        check["induction"] = induction
    else:
        check["status"] = "TIMEOUT" if check["exit_code"] is None else "ERROR"

    cover, output = solve(yosys, path, f"-seq {BOUND} -set-at {BOUND} proof_cover_fetch 1",
                          "fetch-address-cover")
    cover.update(bound=BOUND, status="REACHED" if cover["exit_code"] == 0 and WITNESS in output
                 and cover["trace"] else "UNCONFIRMED")
    print(f"{label}: {check['status']} fetch_address, cover {cover['status']}", flush=True)
    return {
        "source_commit": source_ref,
        "engine_sha256": digest(source),
        "parameters": {name: 8 if name == "IMEM_AW" else 1 for name in parameters},
        "properties": {"fetch_address": {**check, "cover": cover, "mutant": "not run"}},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", type=Path, default=ROOT / "src")
    parser.add_argument("--target", action="append", nargs=3, metavar=("LABEL", "RTL_DIR", "COMMIT"),
                        help="Check additional pinned RTL variants in the same artifact")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    main_ref = os.environ.get("ENGINE_MAIN_SOURCE_COMMIT")
    variants = [("main", args.rtl, main_ref)]
    for label, source_dir, commit in args.target or []:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", label) or any(label == item[0] for item in variants):
            parser.error(f"invalid or duplicate target label {label!r}")
        variants.append((label, Path(source_dir), commit))

    report = {
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "workflow_commit": os.environ.get("GITHUB_SHA"),
        "harness_sha256": {str(p.relative_to(ROOT)): digest(p)
                           for p in [PROPERTIES, Path(__file__).resolve()]},
        "assumptions": [
            "The first modelled rising edge samples reset low.",
            "All later input values, including reset, transfer controls, instruction data and time, are unrestricted binary values.",
        ],
        "statement": {
            "fetch_address": "For every pair of consecutive samples after the initial reset edge, "
                             "imem_addr_o may differ only if the earlier sample had "
                             "running_o || (rst_n && !stop_i && start_i && !running_o).",
        },
        "limitations": [
            "This preflight covers only the fetch-address rule. It does not check invalid EXEC, "
            "ownership, open-drain, reset release, STOP, FIFO, trace or top-level integration.",
            "No physical, asynchronous, analog or pad behavior is modelled.",
        ],
    }
    yosys = shutil.which("yosys")
    if yosys is None:
        report.update(status="BLOCKED", reason="yosys unavailable on PATH")
    else:
        version = execute([yosys, "-V"], os.environ.copy(), 15)
        report["tool"] = version["stdout"].strip()
        if version["exit_code"] == 0 and report["tool"]:
            with ThreadPoolExecutor(max_workers=min(os.cpu_count() or 1, len(variants))) as pool:
                jobs = {label: pool.submit(prove_variant, yosys, label, directory, commit)
                        for label, directory, commit in variants}
                report["engines"] = {label: future.result() for label, future in jobs.items()}
            checks = [v["properties"]["fetch_address"] for v in report["engines"].values()]
            report["status"] = "PASS" if all(c["status"] == "PASS" and c["cover"]["status"] == "REACHED"
                                             for c in checks) else "FAIL"
        else:
            report.update(status="BLOCKED", reason="could not identify yosys")

    evidence = OUT / "report.json"
    evidence.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{report['status']} {evidence.relative_to(ROOT)}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

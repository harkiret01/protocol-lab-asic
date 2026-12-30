#!/usr/bin/env python3
"""Run the locked external-pin workload as a candidate regression."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time

import reviewer_heldout as locked

ROOT = locked.ROOT
MODES = {"both_off": 0, "l1_early_fetch": 1, "shifter_usb_ethernet_send": 2}
# The withheld program counts clocks at the two-clock cadence, so it runs with
# L1 (early fetch) off. The L1 result is measured and reported as it is, but
# only the other two modes can pass or fail the regression.
REQUIRED_MODES = ("both_off", "shifter_usb_ethernet_send")
FROZEN_TRACE = ROOT / "evidence/functional/heldout-complete/external_pins.csv"
CASE_MATRIX = [
    (mode, byte, phase)
    for phase in (3, 11, 19)
    for mode, byte in [(0, b) for b in range(256)] + [(m, 90) for m in (1, 2, 3)]
]
MODE_COMMAND = "  command(14,0,k);"  # Host opcode 0x0E.


def candidate_bench(source, *, omit_mode_command=False):
    """Patch only initial host setup in a build copy of the recorder."""
    hook = "  command(3,0,2);"
    if source.count(hook) != 1:
        raise ValueError("locked recorder setup hook changed")
    setup = [
        '  if(!$value$plusargs("EXEC_MODE=%d",k))$fatal(1,"EXEC_MODE required");',
        MODE_COMMAND,
        "  command(6,6,0);",
        '  if(response[31:0]!==k)$fatal(1,"candidate mode readback mismatch");',
    ]
    if omit_mode_command:
        setup.remove(MODE_COMMAND)
    return source.replace(hook, "\n".join(setup + [hook]))


def summarize(cases):
    response_times, release_times = [], []
    rows = []
    for case in cases:
        errors = locked.check_case(case)
        row = {
            "id": case["id"], "mode": case["mode"], "byte": case["byte"],
            "phase_ns": case["phase"], "errors": errors,
        }
        requests = case["requests"]
        if case["mode"] == 0 and requests:
            tx_start = next((t for t, pins, _, _ in case["states"] if (pins & 2) == 0), None)
            if tx_start is not None:
                latency = round((tx_start - requests[-1][0]) / locked.PERIOD, 5)
                row["response_start_clocks"] = latency
                response_times.append(latency)
        elif case["mode"] != 0:
            reference = requests[-1][0] if requests else case["start"]
            # START clears the preceding case's sticky fault. Find the start
            # of the final fault/release interval, ignoring any stale flag
            # sampled before the new START took effect.
            release = None
            for t, _, oe, flags in reversed(case["states"]):
                if oe or not (flags & 8):
                    break
                release = t
            if release is not None:
                latency = round((release - reference) / locked.PERIOD, 5)
                row["timeout_release_clocks"] = latency
                release_times.append(latency)
        rows.append(row)
    observed = [(c["id"], c["mode"], c["byte"], c["phase"]) for c in cases]
    complete = observed == [(i, *item) for i, item in enumerate(CASE_MATRIX)]
    return {
        "status": "PASS" if complete and all(not r["errors"] for r in rows) else "FAIL",
        "cases_passed": sum(not r["errors"] for r in rows),
        "complete_case_matrix": complete,
        "response_window_clocks": [min(response_times), max(response_times)] if response_times else None,
        "response_observations": len(response_times),
        "latest_timeout_release_clocks": max(release_times, default=None),
        "timeout_release_observations": len(release_times),
        "cases": rows,
    }


def relative_rows(path):
    """Rows with each case's times measured from its own start."""
    start = 0.0
    rows = []
    for line in path.read_text().splitlines():
        kind, case, *rest = line.split(",")
        if kind == "B":
            start = float(rest[-1])
            rest[-1] = "0"
        elif kind in "SRE":
            rest[0] = f"{float(rest[0]) - start:.3f}"
        rows.append((kind, case, *rest))
    return rows


def run_logged(command, log, timeout):
    started = time.monotonic()
    with log.open("w") as stream:
        try:
            result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"exit": None, "seconds": round(time.monotonic() - started, 2), "reason": "timeout"}
    return {"exit": result.returncode, "seconds": round(time.monotonic() - started, 2)}


def run_suite(out, timeout, *, negative_only=False):
    out.mkdir(parents=True, exist_ok=True)
    bench = Path(locked.__file__).with_name("tb_heldout.sv")
    program = ROOT / "programs/pulse_uart_heldout.hex"
    model_lock = ROOT / "physical/sram_views.lock.json"
    # The locked list names the frozen files. The Receiver was added afterwards.
    rtl = [ROOT / name for name in (*locked.RTL, "src/pl_receiver.v")]
    models = [ROOT / "build/pdk/sram" / filename for filename in (
        "RM_IHPSG13_1P_256x32_c2_bm_bist.v", "RM_IHPSG13_1P_core_behavioral_bm_bist.v",
    )]
    report = {"label": "candidate regression", "status": "PENDING", "modes": {}}
    report_path = out / "report.json"
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        report["hardware_commit"] = commit
        report["source_sha256"] = {
            str(path.relative_to(ROOT)): locked.digest(path)
            for path in rtl + [bench, program, model_lock, Path(locked.__file__).resolve(), Path(__file__).resolve()]
        }
        for path in rtl + [bench, program, model_lock]:
            name = path.relative_to(ROOT).as_posix()
            if subprocess.check_output(["git", "show", f"{commit}:{name}"], cwd=ROOT) != path.read_bytes():
                raise ValueError(f"{name} differs from committed candidate inputs")
        iv, vv = shutil.which("iverilog"), shutil.which("vvp")
        if not iv or not vv:
            raise ValueError("Icarus Verilog and vvp are required")
        model_hashes = json.loads(model_lock.read_text())["files"]
        for path in models:
            sha = locked.digest(path)
            if sha != model_hashes[path.name]["sha256"]:
                raise ValueError(f"checksum mismatch: {path.name}")
            report["source_sha256"][str(path.relative_to(ROOT))] = sha
        report["tools"] = {
            "iverilog": subprocess.check_output([iv, "-V"], text=True, stderr=subprocess.STDOUT),
            "vvp": subprocess.check_output([vv, "-V"], text=True, stderr=subprocess.STDOUT),
        }
        words = [int(word, 16) for word in program.read_text().split()]
        if not 1 <= len(words) <= 256 or any(not 0 <= word < 2**32 for word in words):
            raise ValueError("program must contain 1..256 unsigned hex words")
        image = out / "input.hex"
        image.write_text("".join(f"{word:08x}\n" for word in words))
        report["program_sha256"] = locked.digest(image)
        report["program_words"] = len(words)

        recorder = out / "tb_heldout.sv"
        executable = out / "heldout.vvp"
        recorder.write_text(candidate_bench(bench.read_text(), omit_mode_command=negative_only))
        report["build_recorder_sha256"] = locked.digest(recorder)
        command = [iv, "-g2012", "-Wall", "-DSIM", "-DFUNCTIONAL", "-DPL_USE_IHP_SRAM",
                   "-s", "tb_heldout", "-o", str(executable), *map(str, rtl + models + [recorder])]
        report["compile"] = run_logged(command, out / "compile.log", timeout)
        if report["compile"]["exit"] != 0:
            report["status"] = "PENDING" if report["compile"]["exit"] is None else "FAIL"
            return report
        modes = {"omitted_l1_command": 1} if negative_only else MODES
        for name, mode in modes.items():
            trace, log = out / f"{name}.csv", out / f"{name}.log"
            command = [vv, str(executable), f"+TRACE={trace}", f"+PROGRAM={image}",
                       f"+WORDS={len(words)}", f"+EXEC_MODE={mode}"]
            if negative_only:
                command.append("+LIMIT=1")
            run = run_logged(command, log, timeout)
            run["exec_mode"] = mode
            report["modes"][name] = run
            output = log.read_text()
            if negative_only:
                rejected = run["exit"] not in (0, None) and "candidate mode readback mismatch" in output
                run["status"] = "PASS" if rejected else "FAIL"
            elif run["exit"] is None:
                run["status"] = "PENDING"
            elif run["exit"] != 0 or "RECORDER_COMPLETE cases=777" not in output:
                run["status"] = "FAIL"
                run["reason"] = "recorder did not complete 777 cases"
            else:
                run["trace_sha256"] = locked.digest(trace)
                run.update(summarize(locked.read_trace(trace)))
                # Every pin change, request edge and final status, not just the limits.
                run["identical_to_rtl_freeze_1"] = relative_rows(trace) == relative_rows(FROZEN_TRACE)
            summary = {key: val for key, val in run.items() if key != "cases"}
            print(name, json.dumps(summary, sort_keys=True), flush=True)
        report["required_modes"] = list(modes if negative_only else REQUIRED_MODES)
        statuses = {report["modes"][name]["status"] for name in report["required_modes"]}
        if not negative_only and "cases" not in report["modes"]["l1_early_fetch"]:
            statuses.add(report["modes"]["l1_early_fetch"]["status"])  # It never finished.
        report["status"] = "FAIL" if "FAIL" in statuses else "PENDING" if "PENDING" in statuses else "PASS"
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        report["reason"] = str(error)
    finally:
        report_path.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build/candidate-heldout")
    parser.add_argument("--timeout", type=int, default=600, help="seconds per mode")
    parser.add_argument("--negative-only", action="store_true", help="require detection of a missing L1 command")
    args = parser.parse_args()
    report = run_suite(args.build_dir.resolve(), args.timeout, negative_only=args.negative_only)
    print(f'{report["label"]}: {report["status"]}', report.get("reason", ""))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

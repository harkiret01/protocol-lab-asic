#!/usr/bin/env python3
"""Check named protocol-engine contracts, reachability and mutation sensitivity."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from run import ROOT, digest, execute

OUT = ROOT / "build/formal-engine"
HARNESS = ROOT / "verification/engine_formal.sv"
PROOF_DEPTH = 14
INDUCTION_DEPTH = 7
SAT_TIMEOUT = 45
COVER_BOUNDS = {
    "staged_commit": 10, "stop_match": 9, "stop_deadline": 9, "stop_commit": 10,
    "reset_while_driving": 7, "stop_start": 7, "stream_end": 12,
}


@dataclass(frozen=True)
class Property:
    statement: str
    covers: tuple[str, ...]
    original: str
    mutant: str
    helpers: tuple[str, ...] = ()


PROPERTIES = {
    "ownership": Property(
        "(oe_o & ~owner) == 0",
        ("owned_drive", "staged_commit"),
        "if (|(mask & ~owner)) fail(8'd3);",
        "if (1'b0) fail(8'd3);",
        ("f_aux_owner",),
    ),
    "open_drain": Property(
        "(oe_o & open_drain & pins_o) == 0",
        ("open_drain_low", "open_drain_release"),
        "pins_o <= updated_pins;",
        "pins_o <= updated_pins | (open_drain & mask);",
        ("f_ok_open_drain_value",),
    ),
    "open_drain_value": Property(
        "(pins_o & open_drain) == 0, even when the pin is released",
        ("open_drain_release",),
        "pins_o <= updated_pins;",
        "pins_o <= updated_pins | (open_drain & mask & value);",
    ),
    "reset_release": Property(
        "previous !rst_n implies !running_o && oe_o == 0",
        ("reset_while_driving",),
        "            pins_o <= 0;\n            oe_o <= 0;",
        "            pins_o <= 0;\n            oe_o <= oe_o;",
    ),
    "stop_release": Property(
        "previous stop_i implies !running_o && oe_o == 0, including simultaneous START, "
        "WAIT match, DELAY deadline or staged commit",
        ("stop_start", "stop_match", "stop_deadline", "stop_commit"),
        "            if (stop_i) begin\n                state <= IDLE;\n                oe_o <= 0;",
        "            if (stop_i) begin\n                state <= IDLE;\n                oe_o <= oe_o;",
    ),
    "fifo_tx_ready": Property(
        "tx_pop_o implies tx_valid_i on the consuming edge",
        ("pull",),
        "assign tx_pop_o = rst_n && !stop_i && !start_i && tx_valid_i &&",
        "assign tx_pop_o = rst_n && !stop_i && !start_i &&",
    ),
    "fifo_rx_space": Property(
        "rx_push_o implies !rx_full_i on the consuming edge",
        ("push",),
        "assign rx_push_o = rst_n && !stop_i && !start_i && !rx_full_i &&",
        "assign rx_push_o = rst_n && !stop_i && !start_i &&",
    ),
    "fifo_exclusive": Property(
        "!(tx_pop_o && rx_push_o)",
        ("pull", "push"),
        "assign rx_push_o = rst_n && !stop_i && !start_i && !rx_full_i &&",
        "assign rx_push_o = tx_pop_o || (rst_n && !stop_i && !start_i && !rx_full_i) &&",
    ),
    "fifo_inhibited": Property(
        "!rst_n || stop_i || start_i implies !tx_pop_o && !rx_push_o",
        ("inhibited_pull",),
        "assign tx_pop_o = rst_n && !stop_i && !start_i && tx_valid_i &&",
        "assign tx_pop_o = tx_valid_i &&",
    ),
    "fetch_address": Property(
        "A changed imem_addr_o implies previous !rst_n || running_o || accepted START",
        ("start_addr", "running_addr"),
        "                    IDLE: begin end",
        "                    IDLE: pc <= pc + 1'b1;",
    ),
    "fetch_reset": Property(
        "previous !rst_n implies imem_addr_o == 0",
        ("reset_addr",),
        "            pc <= 0;",
        "            pc <= 1;",
    ),
    "invalid_exec": Property(
        "EXEC with !imem_valid_i outside RESET/STOP/START samples no FIFO pulse, then faults "
        "with code 2, goes idle with OE zero and done low, and preserves pin values, PC, "
        "shifters, loop counters, owner, open-drain, anchor and deadline values, staged "
        "payload, wait selection/history and symbol/stream state",
        ("invalid_load",),
        "if (!imem_valid_i) begin\n                            fail(8'd2);",
        "if (!imem_valid_i) begin\n                            fail(8'd2); osr <= imem_data_i[7:0];",
    ),
    "trace": Property(
        "The previous edge has zero or one decoded cause. event_valid_o iff it has one. "
        "The event kind equals that cause's kind (pins, WAIT, RX, TX, HALT or FAULT)",
        ("trace_pins", "trace_wait", "trace_rx", "trace_tx", "trace_halt", "trace_fault"),
        "            event_valid_o <= 1'b1;",
        "            event_valid_o <= 1'b0;",
        ("f_aux_wait_pc",),
    ),
    "trace_time": Property(
        "A decoded cause on the previous edge produces a valid event with event_time_o "
        "equal to that edge's time_i",
        ("trace_time",),
        "            event_time_o <= time_i;",
        "            event_time_o <= 0;",
    ),
}

# The shifter engine commits every pin update through one task.
SHARED_COMMIT_MUTANTS = {
    "open_drain": ("pins_o <= new_pins;", "pins_o <= new_pins | (open_drain & pin_mask);"),
    "open_drain_value": ("pins_o <= new_pins;",
                         "pins_o <= new_pins | (open_drain & pin_mask & pin_value);"),
}

# Further one-line defects on other paths to the same outputs. Each entry names
# the property that must reject it. "features" lists the capabilities it needs.
EXTRA_MUTANTS = {
    "stage_ownership": ("ownership", "if (|(mask & ~owner)) fail(8'd3);",
                        "if (1'b0) fail(8'd3);", 1, ()),
    "shift_ownership": ("ownership", "if (!owner[bit_pin]) fail(8'd3);",
                        "if (1'b0) fail(8'd3);", 0, ()),
    "symbol_ownership": ("ownership",
                         "if (|(mask & ~owner)) begin // Symbol ownership check.",
                         "if (1'b0) begin // Symbol ownership check.", 0, ("SHIFTER_SUPPORTED",)),
    "shift_open_drain": ("open_drain_value",
                         "pins_o[bit_pin] <= osr_bit && !open_drain[bit_pin];",
                         "pins_o[bit_pin] <= osr_bit;", 0, ()),
    "stop_loses_to_start": ("stop_release", "            if (stop_i) begin",
                            "            if (stop_i && !start_i) begin", 0, ()),
}
EXTRA_DEPTH = 12

# Paths inside the uploaded artifact are relative to its root.
WORDING_CORRECTIONS = {
    "fetch_address": {
        "original": "A changed imem_addr_o implies previous running_o or accepted START",
        "reason": "The synchronous reset branch takes priority and clears PC. Amendment 1 "
                  "permits that edge and separately requires the resulting address to be zero.",
        "run_id": "51158935013",
        "witnesses": {
            "main": {"trace": "main/fetch-address.vcd", "edge_sample": 5, "addr_before": 16},
            "l1": {"trace": "l1/fetch-address.vcd", "edge_sample": 5, "addr_before": 38},
            "shifter": {"trace": "shifter/fetch-address.vcd", "edge_sample": 5, "addr_before": 1},
        },
        "trace_summary": "At sample 5 the engine is idle with rst_n low and a nonzero address. "
                         "At sample 6 the address is zero. START was not accepted on that edge.",
    },
}


def variant_properties(l1: bool, shifter: bool) -> str:
    response = "response_eligible" if l1 else "1'b1"
    snapshot = "l1" if l1 else "1'b0"
    prefetch = "sequential_request && imem_addr_o != pc" if l1 else "1'b0"
    symbol_ownership = "1'b1"
    exec_fault = "1'b0"
    state_fault = "state == 3'd7"
    pin_event = "1'b0"
    width = 1
    if shifter:
        symbols = [f"symbol_states[{i}]" for i in range(4)]
        symbol_ownership = " && ".join(f"({s}[23:16] & ~owner) == 0" for s in symbols)
        snapshot = ", ".join([*symbols, "symbol_period", "stream_wait", "stream_remaining",
                              "stream_left", "stream_shift", "stream_buffer", "stream_addr",
                              "stream_resume", "stream_first", "stream_read_ready",
                              "stream_buffered", "stream_buffer_valid", "shifter", "l1"])
        width = 214 + 2 * 8
        exec_fault = ("opcode == 4'hf && ((imem_data_i[27:24] >= 3 && imem_data_i[27:24] <= 6 "
                      "&& !f_pins_allowed) || (imem_data_i[27:24] == 8 && "
                      "(|resume_sum[RESUME_WIDTH-1:IMEM_AW])))")
        state_fault = ("state == STREAM && (!shifter || (stream_wait <= 1 && "
                       "stream_remaining != 0 && stream_word_ready && !stream_word_valid))")
        pin_event = "state == STREAM && shifter && stream_wait <= 1 && stream_remaining == 0"
    return (
        f"localparam F_VARIANT_WIDTH = {width};\n"
        f"wire [F_VARIANT_WIDTH-1:0] f_variant_state = {{{snapshot}}};\n"
        f"wire f_response = {response};\n"
        f"wire f_symbol_ownership = {symbol_ownership};\n"
        f"wire f_variant_exec_fault = {exec_fault};\n"
        f"wire f_variant_state_fault = {state_fault};\n"
        f"wire f_variant_pin_event = {pin_event};\n"
        f"wire f_variant_prefetch = {prefetch};\n"
    )


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def yosys_call(yosys: str, script: str, log: Path, trace: Path | None = None) -> tuple[dict, str]:
    if trace is not None:
        if trace.exists():
            trace.unlink()
        script += f" -dump_vcd {relative(trace)}"
    result = execute([yosys, "-p", script], os.environ.copy(), SAT_TIMEOUT + 15)
    output = result["stdout"]
    log.write_text(output + result["stderr"], encoding="utf-8")
    return {
        "exit_code": result["exit_code"],
        "log": log.relative_to(OUT).as_posix(),
        "trace": trace.relative_to(OUT).as_posix() if trace and trace.is_file() else None,
    }, output


def compile_engine(yosys: str, rtl: str, directory: Path, settings: dict[str, int]) -> tuple[Path, dict]:
    directory.mkdir(parents=True, exist_ok=True)
    if len(re.findall(r"^endmodule\s*$", rtl, flags=re.MULTILINE)) != 1:
        raise ValueError("expected exactly one engine module")
    source = directory / "pl_engine.v"
    include = variant_properties("L1_SUPPORTED" in settings, "SHIFTER_SUPPORTED" in settings)
    source.write_text(rtl.replace("endmodule", include + HARNESS.read_text() + "\nendmodule", 1))
    netlist = directory / "engine.il"
    params = " ".join(f"-set {name} {value}" for name, value in settings.items())
    prep = (f"read_verilog -sv -formal {relative(source)}; chparam {params} pl_engine; "
            "prep -top pl_engine -flatten; memory_map; opt; async2sync; chformal -lower; "
            f"opt; write_rtlil {relative(netlist)}")
    result, _ = yosys_call(yosys, prep, directory / "compile.log")
    return netlist, result


SHOW = ("-show-ports -show state -show pc -show owner -show open_drain "
        "-show staged_valid -show staged_mask -show staged_oe -show f_prev_causes "
        "-show f_fetch_allowed -show f_addr -show f_reset -show f_stop -show f_bad_fetch")


def sat(yosys: str, netlist: Path, stem: str, options: str, signals: str = "",
        show: str = SHOW) -> tuple[dict, str]:
    base = netlist.parent / stem
    # SAT defaults to binary values. Unlike -set-init-zero, it leaves each
    # uninitialized register free until the mandatory reset edge.
    script = (f"read_rtlil {relative(netlist)}; sat -set-assumes "
              f"-timeout {SAT_TIMEOUT} {options} {show} {signals}")
    return yosys_call(yosys, script, base.with_suffix(".log"), base.with_suffix(".vcd"))


def solver_problem(result: dict, output: str) -> str:
    timed_out = (result["exit_code"] is None or "Interrupted SAT solver" in output or
                 "TIMEOUT!" in output)
    return "TIMEOUT" if timed_out else "ERROR"


def bounded(yosys: str, netlist: Path, name: str, *, stem: str, depth: int = PROOF_DEPTH) -> dict:
    signal = f"f_ok_{name}"
    result, output = sat(yosys, netlist, stem, f"-seq {depth} -prove {signal} 1",
                         f"-show {signal}")
    if result["exit_code"] == 0 and "SAT proof finished - model found: FAIL!" in output and result["trace"]:
        status = "COUNTEREXAMPLE"
    elif result["exit_code"] == 0 and "SAT proof finished - no model found: SUCCESS!" in output:
        status = "PASS"
    else:
        status = solver_problem(result, output)
    return {**result, "status": status, "method": "bounded SAT", "bound": depth}


def prove(yosys: str, netlist: Path, name: str, prop: Property) -> dict:
    signal = f"f_ok_{name}"
    goals = " ".join(f"-prove {s} 1" for s in (signal, *prop.helpers))
    induction, output = sat(yosys, netlist, f"{name}-induction",
                            f"-tempinduct -seq 3 -maxsteps {INDUCTION_DEPTH} {goals}", f"-show {signal}")
    steps = re.findall(r"\[induction step (\d+)\]", output)
    if induction["exit_code"] == 0 and "Induction step proven: SUCCESS!" in output and steps:
        return {**induction, "status": "PASS", "method": "k-induction", "bound": None,
                "induction_depth": int(steps[-1]), "joint_goals": list(prop.helpers)}
    # A bounded call excludes helper goals and distinguishes a reachable named
    # failure from a failed induction step or a failing auxiliary invariant.
    result = bounded(yosys, netlist, name, stem=f"{name}-bounded")
    result["induction_attempt"] = induction
    if result["status"] == "PASS" and solver_problem(induction, output) == "TIMEOUT":
        result["status"] = "TIMEOUT"
    return result


def cover(yosys: str, netlist: Path, name: str) -> dict:
    signal = f"f_cover_{name}"
    depth = COVER_BOUNDS.get(name, 6)
    result, output = sat(yosys, netlist, f"cover-{name}",
                         f"-seq {depth} -set-at {depth} {signal} 1", f"-show {signal}")
    if result["exit_code"] == 0 and "SAT solving finished - model found:" in output and result["trace"]:
        status = "REACHED"
    elif result["exit_code"] == 0 and "SAT solving finished - no model found." in output:
        status = "UNREACHED"
    else:
        status = solver_problem(result, output)
    return {**result, "status": status, "bound": depth}


def apply_mutation(rtl: str, name: str, original: str, mutant: str, occurrence: int,
                   count: int) -> str:
    if rtl.count(original) != count:
        raise ValueError(f"{name}: expected {count} mutation sites, found {rtl.count(original)}")
    pieces = rtl.split(original)
    candidate = (original.join(pieces[:occurrence + 1]) + mutant +
                 original.join(pieces[occurrence + 1:]))
    if sum(a != b for a, b in zip(rtl.splitlines(), candidate.splitlines())) != 1:
        raise ValueError(f"{name}: mutation must affect one source line")
    return candidate


def mutations(rtl: str, settings: dict[str, int]) -> dict:
    """Select every one-line defect that applies to this engine, or fail loudly."""
    selected = {}
    for name, prop in PROPERTIES.items():
        original, mutant = prop.original, prop.mutant
        if original not in rtl and name in SHARED_COMMIT_MUTANTS:
            original, mutant = SHARED_COMMIT_MUTANTS[name]
        # PINS and STAGE share the guard text. The first occurrence is PINS.
        count = 2 if name == "ownership" else 1
        selected[name] = (name, original, mutant, 7,
                          apply_mutation(rtl, name, original, mutant, 0, count))
    for name, (prop, original, mutant, occurrence, features) in EXTRA_MUTANTS.items():
        if any(feature not in settings for feature in features):
            continue
        count = 2 if name == "stage_ownership" else 1
        selected[name] = (prop, original, mutant, EXTRA_DEPTH,
                          apply_mutation(rtl, name, original, mutant, occurrence, count))
    return selected


def mutate(yosys: str, label: str, name: str, mutation: tuple, settings: dict[str, int]) -> dict:
    prop, original, mutant, depth, candidate = mutation
    directory = OUT / "mutants" / label / name
    netlist, compile_result = compile_engine(yosys, candidate, directory, settings)
    change = {"property": prop, "original": original, "replacement": mutant,
              "compile": compile_result}
    if compile_result["exit_code"] != 0:
        return {**change, "status": "COMPILE_ERROR"}
    result = bounded(yosys, netlist, prop, stem="mutant", depth=depth)
    return {**change, **result,
            "status": "KILLED" if result["status"] == "COUNTEREXAMPLE" else
                      "SURVIVED" if result["status"] == "PASS" else result["status"]}


def source_commit(path: Path) -> str | None:
    result = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return None
    prefix = subprocess.check_output(["git", "-C", str(path), "rev-parse", "--show-prefix"],
                                     text=True).strip()
    original = subprocess.run(["git", "-C", str(path), "show", f"HEAD:{prefix}pl_engine.v"],
                              capture_output=True)
    if original.returncode == 0 and original.stdout == (path / "pl_engine.v").read_bytes():
        return result.stdout.strip()
    return None


def run_gate(yosys: str, variants: list[tuple[str, Path, str | None]], workers: int) -> dict:
    engines = {}
    futures = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        compiles = []
        for label, directory, commit in variants:
            source = directory / "pl_engine.v"
            rtl = source.read_text(encoding="utf-8")
            settings = {"IMEM_AW": 8}
            for port, param in [("l1_i", "L1_SUPPORTED"), ("shifter_i", "SHIFTER_SUPPORTED")]:
                if re.search(rf"\binput\s+wire\s+{port}\b", rtl):
                    settings[param] = 1
            variant_covers = [name for feature, name in [("L1_SUPPORTED", "l1_prefetch"),
                               ("SHIFTER_SUPPORTED", "stream_end")] if feature in settings]
            engines[label] = {"source_commit": commit, "engine_sha256": digest(source),
                              "parameters": settings, "properties": {}, "covers": {}, "mutants": {},
                              "variant_covers": variant_covers}
            compiles.append((label, mutations(rtl, settings),
                             pool.submit(compile_engine, yosys, rtl, OUT / label, settings)))
        for label, defects, future in compiles:
            engine = engines[label]
            netlist, result = future.result()
            engine["compile"] = result
            if result["exit_code"] != 0:
                continue
            for name, prop in PROPERTIES.items():
                futures.append((label, "properties", name, pool.submit(prove, yosys, netlist, name, prop)))
            for name in dict.fromkeys(c for p in PROPERTIES.values() for c in p.covers):
                futures.append((label, "covers", name, pool.submit(cover, yosys, netlist, name)))
            for name in engine["variant_covers"]:
                futures.append((label, "covers", name, pool.submit(cover, yosys, netlist, name)))
            for name, mutation in defects.items():
                futures.append((label, "mutants", name, pool.submit(
                    mutate, yosys, label, name, mutation, engine["parameters"])))
        for label, kind, name, future in futures:
            result = future.result()
            engines[label][kind][name] = result
            print(f"{label} {kind} {name}: {result['status']}", flush=True)

    success = all(
        engine["compile"]["exit_code"] == 0 and
        all(engine["covers"][name]["status"] == "REACHED" for name in engine["variant_covers"]) and all(
            engine["properties"][name]["status"] == "PASS" and
            all(engine["covers"][cover_name]["status"] == "REACHED" for cover_name in prop.covers)
            for name, prop in PROPERTIES.items())
        and all(mutant["status"] == "KILLED" for mutant in engine["mutants"].values())
        for engine in engines.values()
    )
    return {"status": "PASS" if success else "FAIL", "engines": engines}


BASE_REF = "828c64097a76b2416274274498f24808e721e8e5"
L1_REF = "4c0c592df204f20bea4cf650b2dd5e19ef6160b1"
SHIFTER_REF = "fe49b106f8ae259b9296ff688b288d7523b65297"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", type=Path, default=ROOT / "src")
    parser.add_argument("--source-ref", help="Exact Git object used for a separately extracted --rtl")
    parser.add_argument("--variants", type=Path, help="Directory containing fetched l1/src and shifter/src")
    parser.add_argument("--check-top", action="store_true",
                        help="Also prove the two-lane top level and run its SPI replay")
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    args = parser.parse_args()
    if not 1 <= args.jobs <= (os.cpu_count() or 1):
        parser.error("--jobs must be within the available CPU count")
    OUT.mkdir(parents=True, exist_ok=True)
    commit = args.source_ref or source_commit(args.rtl)
    # When the gate is on top of the original main RTL, preserve the exact
    # hardware source identity even after adding verification-only commits.
    if args.source_ref is None:
        legacy = subprocess.run(["git", "show", f"{BASE_REF}:src/pl_engine.v"],
                                cwd=ROOT, capture_output=True)
        if legacy.returncode == 0 and (args.rtl / "pl_engine.v").read_bytes() == legacy.stdout:
            commit = BASE_REF
    variants = [("main" if commit == BASE_REF else "rtl", args.rtl, commit)]
    if args.variants is not None:
        variants.extend([("l1", args.variants / "l1/src", L1_REF),
                         ("shifter", args.variants / "shifter/src", SHIFTER_REF)])

    report = {
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "workflow_commit": os.environ.get("GITHUB_SHA"),
        "harness_sha256": {relative(p): digest(p) for p in [HARNESS, Path(__file__).resolve()]},
        "assumptions": [
            "The first rising edge samples rst_n low. No pre-reset pin or register values are assumed.",
            "All inputs are arbitrary binary values on subsequent rising edges, including time_i, "
            "instruction words/validity, reset, START/STOP and supported feature selection.",
        ],
        "solver_semantics": "Binary SAT with unconstrained initial RTL state and explicit reset.",
        "properties": {name: {"statement": prop.statement, "covers": list(prop.covers)}
                       for name, prop in PROPERTIES.items()},
        "wording_corrections": WORDING_CORRECTIONS,
        "limitations": [
            "IMEM_AW=8 only. The engine interface is the boundary for the mandatory gate.",
            "Trace uses RTL decode and condition predicates to independently map causes to the kind "
            "and time. It does not establish full ISA decode correctness or event payload correctness.",
            "Fault bookkeeping (staged cancellation, sticky anchor expiry and L1 read tags) and "
            "the fault trace are allowed on invalid EXEC. Full instruction semantics, FIFO data order, "
            "memory response consistency and progress/liveness are outside the gate.",
            "No physical, analog, asynchronous signal timing or silicon properties are established.",
        ],
    }
    evidence = OUT / "report.json"
    yosys = shutil.which("yosys")
    if yosys is None:
        report.update(status="BLOCKED", reason="yosys unavailable on PATH")
    else:
        version = execute([yosys, "-V"], os.environ.copy(), 15)
        report["tool"] = version["stdout"].strip()
        if version["exit_code"] == 0 and report["tool"]:
            report.update(run_gate(yosys, variants, args.jobs))
            if args.check_top:
                from formal_engine_top import run_top
                report["engine_status"] = report["status"]
                # Retain completed engine evidence even if the optional
                # top-level diagnostic exits before producing its own result.
                report["status"] = "INCOMPLETE"
                evidence.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                report["top"] = run_top(yosys, args.jobs)
                report["status"] = (report["engine_status"] if report["top"]["status"] == "PASS"
                                    else "FAIL")
        else:
            report.update(status="BLOCKED", reason="could not identify yosys")
    evidence.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{report['status']} {relative(evidence)}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

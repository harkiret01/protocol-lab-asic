#!/usr/bin/env python3
"""SAT proofs for Receiver isolation and the disabled engine interface.

Both safety properties are proved for any number of clocks by one-step
induction: reset establishes an invariant, every clock preserves it, and the
invariant implies the property. The seeded defects use a bounded search.

The Receiver leaf is abstracted at its port boundary. Arbitrary requests on
its write and done outputs overapproximate all possible recovered waveforms.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/verification/receiver-formal"
BASE = "3c1e9a1"
DEPTH = 32

PORTS = (
    ("imem_addr_o", 8), ("pc_o", 8), ("tx_pop_o", 1), ("rx_push_o", 1),
    ("rx_data_o", 8), ("pins_o", 8), ("oe_o", 8), ("running_o", 1),
    ("done_o", 1), ("fault_o", 8), ("event_valid_o", 1),
    ("event_kind_o", 4), ("event_data_o", 8), ("event_time_o", 24),
)

ABSTRACT_RECEIVER = """
module pl_receiver (
  input clk, rst_n, clear_i, arm_i, active_i,
  input [7:0] rise_i, fall_i,
  input config_i, input [2:0] select_i, input [31:0] data_i,
  output ready_o,
  output [7:0] mask_o,
  output done_o, write_o,
  output [31:0] word_o,
  output [7:0] status_o,
  output [15:0] count_o
);
  (* anyseq *) reg [66:0] arbitrary_result;
  assign {ready_o, mask_o, done_o, write_o, word_o, status_o, count_o} = arbitrary_result;
endmodule
"""

WINDOW_MONITOR = """
    reg [8:0] f_window_start, f_window_limit;
    reg f_window_live;
    always @(posedge clk) begin
        if (!rst_n || stop_i || start_i) begin
            f_window_live <= 0;
            f_window_start <= 0;
            f_window_limit <= 0;
        end else if (rx_arm) begin
            f_window_live <= 1;
            f_window_start <= {1'b0, pc_o} + 9'd1;
            f_window_limit <= {1'b0, pc_o} + 9'd1 + {1'b0, imem_data_i[7:0]};
        end else if (rx_done) begin
            f_window_live <= 0;
        end
    end
    (* keep *) wire f_window = !imem_write_o ||
        (rst_n && !stop_i && !start_i && f_window_live && f_window_limit < 9'd256 &&
         {1'b0, imem_write_addr_o} >= f_window_start &&
         {1'b0, imem_write_addr_o} < f_window_limit);
"""


# Every engine register that exists without the Receiver.
SHARED = """pins_o oe_o done_o fault_o event_valid_o event_kind_o event_data_o event_time_o
pc l1 shifter symbol_states[0] symbol_states[1] symbol_states[2] symbol_states[3] symbol_period
stream_wait stream_remaining stream_left stream_shift stream_buffer stream_addr stream_resume
stream_first stream_read_ready stream_buffered stream_buffer_valid read_tag read_eligible osr isr
loop_count loop_count_y owner open_drain anchor deadline anchor_valid staged_mask staged_value
staged_oe staged_valid scheduled_commit wait_mode wait_pin wait_previous""".split()


def registers(state, mode):
    """Expose the shared state so the two engines can be related after flattening."""
    return f"\n    (* keep *) wire [511:0] f_regs = {{{mode}, {state}, {', '.join(SHARED)}}};\n"


WINDOW_INVARIANT = """
    (* keep *) wire f_invariant = state != RECEIVE || (f_window_live &&
        f_window_start == {1'b0, pc} + 9'd1 && f_window_limit == {1'b0, rx_resume} &&
        f_window_limit < 9'd256);
"""


def miter():
    ports = ("clk, rst_n, start_i, stop_i, input [7:0] start_pc_i, owner_i, "
             "open_drain_i, pins_i, tx_data_i, input l1_i, shifter_i, input [23:0] time_i, "
             "input [31:0] imem_data_i, input imem_valid_i, tx_valid_i, rx_full_i")
    common = ("clk rst_n start_i stop_i start_pc_i owner_i open_drain_i l1_i shifter_i "
              "time_i pins_i imem_data_i imem_valid_i tx_valid_i tx_data_i rx_full_i")
    declarations = []
    instances = []
    for suffix in ("base", "new"):
        decl = [f"wire [{bits - 1}:0] {suffix}_{name};" for name, bits in PORTS]
        declarations.extend(decl)
        params = ".IMEM_AW(8), .L1_SUPPORTED(1), .SHIFTER_SUPPORTED(1)"
        pins = [f".{n}({n})" for n in common.split()]
        pins.extend(f".{n}({suffix}_{n})" for n, _ in PORTS)
        if suffix == "new":
            params += ", .RECEIVER_SUPPORTED(1)"
            pins.extend([".receiver_i(1'b0)", ".fall_pins_i(pins_i)",
                         ".receiving_o(new_active)", ".imem_write_o(new_write)"])
        module = "pl_engine" if suffix == "new" else "base_engine"
        instances.append(f"{module} #({params}) {suffix}_lane ({', '.join(pins)});")
    lhs = ", ".join(f"base_{n}" for n, _ in PORTS)
    rhs = ", ".join(f"new_{n}" for n, _ in PORTS)
    return "\n".join([f"module miter(input {ports});", "wire new_active, new_write;",
                      *declarations, *instances,
                      f"(* keep *) wire f_equal = {{{lhs}}} == {{{rhs}}} && !new_active && !new_write;",
                      "endmodule"])


def yosys_run(yosys, case, sources, top, settings, query, success_text):
    script = f"read_verilog -sv -formal {' '.join(sources)}; {settings}"
    script += f"prep -top {top} -flatten; memory_map; opt; sat {query}"
    log = OUT / (case + ".log")
    try:
        result = subprocess.run([yosys, "-Q", "-p", script], cwd=ROOT,
                                capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired as error:
        data = error.stdout or b""
        log.write_bytes(data if isinstance(data, bytes) else data.encode())
        return "TIMEOUT"
    log.write_text(result.stdout + result.stderr)
    if result.returncode != 0:
        return "ERROR"
    return "EXPECTED_RESULT" if success_text in result.stdout else "UNEXPECTED_RESULT"


def main():
    yosys = shutil.which("yosys")
    if not yosys:
        print("BLOCKED: yosys unavailable")
        return 1
    OUT.mkdir(exist_ok=True, parents=True)
    old = subprocess.check_output(["git", "show", BASE + ":src/pl_engine.v"], cwd=ROOT, text=True)
    new = (ROOT / "src/pl_engine.v").read_text()
    paths = {}
    end = "endmodule"
    contents = {
        "base": old.replace("module pl_engine", "module base_engine", 1).replace(
            end, registers("1'b0, state", "1'b0") + end),
        "miter": miter(), "leaf": ABSTRACT_RECEIVER,
        "new": new.replace(end, registers("state", "receiver_mode") + end),
        "window": new.replace(end, WINDOW_MONITOR + WINDOW_INVARIANT + end),
        "unguarded": new.replace("rx_address > pc && rx_address < rx_resume",
                                  "rx_address > pc"),
        "unguarded_mode": new.replace("9: instruction_legal = receiver &&",
                                       "9: instruction_legal ="),
    }
    assert contents["unguarded"] != new and contents["unguarded_mode"] != new
    contents["unguarded"] = contents["unguarded"].replace(end, WINDOW_MONITOR + WINDOW_INVARIANT + end)
    contents["unguarded_mode"] = contents["unguarded_mode"].replace(
        end, registers("state", "receiver_mode") + end)
    for name, data in contents.items():
        path = OUT / (name + ".v")
        path.write_text(data)
        paths[name] = path.relative_to(ROOT).as_posix()
    bounded = f"-seq {DEPTH} -set-at 1 rst_n 0 -prove-skip 1"
    settings = "chparam -set IMEM_AW 8 -set RECEIVER_SUPPORTED 1 pl_engine; "
    success = "SAT proof finished - no model found: SUCCESS!"
    failed = "SAT proof finished - model found: FAIL!"
    reachable = "SAT solving finished - model found:"
    same = "base_lane.f_regs new_lane.f_regs"
    engines, engine = ["base", "new", "miter", "leaf"], ["window", "leaf"]
    reset = "-seq 2 -set-at 1 rst_n 0 -prove-skip 1 -prove"
    tests = {
        "disabled-reset": (engines, "miter", "", f"{reset} {same}", success),
        "disabled-step": (engines, "miter", "",
                          f"-seq 2 -set-at 1 {same} -prove-skip 1 -prove {same}", success),
        "disabled-outputs": (engines, "miter", "", f"-seq 1 -set-at 1 {same} -prove f_equal 1", success),
        "disabled-step-mutation": (["base", "unguarded_mode", "miter", "leaf"], "miter", "",
                                   f"-seq 2 -set-at 1 {same} -prove-skip 1 -prove {same}", failed),
        "disabled-mutation": (["base", "unguarded_mode", "miter", "leaf"], "miter", "",
                              f"{bounded} -prove f_equal 1", failed),
        "window-reset": (engine, "pl_engine", settings, f"{reset} f_invariant 1", success),
        "window-step": (engine, "pl_engine", settings,
                        "-seq 2 -set-at 1 f_invariant 1 -prove-skip 1 -prove f_invariant 1", success),
        "window-writes": (engine, "pl_engine", settings,
                          "-seq 1 -set-at 1 f_invariant 1 -prove f_window 1", success),
        "window-writes-mutation": (["unguarded", "leaf"], "pl_engine", settings,
                                   "-seq 1 -set-at 1 f_invariant 1 -prove f_window 1", failed),
        "window-mutation": (["unguarded", "leaf"], "pl_engine", settings,
                            f"{bounded} -prove f_window 1", failed),
        "write-cover": (["window", "leaf"], "pl_engine", settings,
                        "-seq 12 -set-at 1 rst_n 0 -set-at 12 imem_write_o 1", reachable),
    }
    outcomes = {}
    for case, (names, top, params, query, expected) in tests.items():
        outcomes[case] = yosys_run(yosys, case, [paths[n] for n in names], top, params, query, expected)
        print(f"{case}: {outcomes[case]}", flush=True)
    report = {
        "base": subprocess.check_output(["git", "rev-parse", BASE], cwd=ROOT, text=True).strip(),
        "yosys": subprocess.check_output([yosys, "-V"], text=True).strip(),
        "proof": "one-step induction, any number of clocks",
        "mutation_search_edges": DEPTH,
        "assumptions": "One sampled reset edge from any state; arbitrary binary engine inputs afterwards. "
        "Receiver leaf outputs are arbitrary per edge. Disabled miter ties receiver_i low.",
        "generated_source_sha256": {n: hashlib.sha256(s.encode()).hexdigest() for n, s in contents.items()},
        "outcomes": outcomes,
    }
    (OUT / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return 0 if all(value == "EXPECTED_RESULT" for value in outcomes.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Check resolved RTL pin captures with the Ubuntu sigrok protocol decoders."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from sigrok_capture import ROOT, Capture, Trace, command
from sigrok_vectors import DECODERS, select_cases, validate_table

VCD_TICK_PS = 10_000
DIAGNOSTIC = re.compile(r"\b(?:warn(?:ing)?s?|errors?|invalid|malformed|mismatch|"
                        r"bad\s+(?:crc|parity|checksum|stop|start|sync)|"
                        r"(?:(?:crc|parity|checksum)\s+(?:fail(?:ed|ure)?|incorrect)))\b", re.I)


def write_vcd(path, trace, pins):
    """Write a compact 100 MS/s VCD. Quantize to the nearest 10 ns."""
    ids = dict(zip(pins, "!\"#$%&'("))
    if len(ids) != len(pins) or any(pin not in range(8) for pin in pins):
        raise ValueError("VCD pin indices must be distinct and in range 0..7")

    def tick(ps):
        return (ps + VCD_TICK_PS // 2) // VCD_TICK_PS

    # Within a sample interval the probe sees the final state. Keep the
    # declared sampling grid and merge any transitions that quantize together.
    grid = {tick(ps): value for ps, value in trace.rows}
    initial = grid.pop(0)
    mask = sum(1 << pin for pin in pins)
    with path.open("w", encoding="ascii") as handle:
        handle.write("$timescale 10 ns $end\n$scope module probe $end\n")
        for pin, identifier in ids.items():
            handle.write(f"$var wire 1 {identifier} p{pin} $end\n")
        handle.write("$upscope $end\n$enddefinitions $end\n#0\n$dumpvars\n")
        for pin, identifier in ids.items():
            handle.write(f"{initial >> pin & 1}{identifier}\n")
        handle.write("$end\n")
        previous = initial
        last_tick = 0
        for time, value in grid.items():
            changed = (value ^ previous) & mask
            if changed:
                handle.write(f"#{time}\n")
                for pin, identifier in ids.items():
                    if changed & (1 << pin):
                        handle.write(f"{value >> pin & 1}{identifier}\n")
                last_tick = time
            previous = value
        end = tick(trace.end_ps)
        if end > last_tick:
            handle.write(f"#{end}\n")


def freeze_pin(trace, pin, edge):
    """Inject a stuck-at-previous-level fault from the chosen physical edge."""
    mask = 1 << pin
    previous = trace.rows[0][1] & mask
    changes = 0
    damaged = []
    for time, bus in trace.rows:
        level = bus & mask
        if changes < edge and level != previous:
            changes += 1
            if changes < edge:
                previous = level
        if changes == edge:
            bus = (bus & ~mask) | previous
        damaged.append((time, bus))
    if changes != edge:
        raise ValueError(f"pin {pin}: no transition {edge} for the deliberate defect")
    return Trace(tuple(damaged), trace.end_ps)


def annotation_text(stdout):
    """Read sigrok-cli's default text lines, with optional sample numbers."""
    for line in stdout.splitlines():
        match = re.fullmatch(r"\s*(?:\d+\s*-\s*\d+\s+)?([\w-]+):\s*(.*?)\s*", line)
        if match:
            decoder, payload = match.groups()
            yield re.sub(r"-\d+$", "", decoder), payload.strip('"')


def discrepancies(case, stdout, stream=None):
    annotations = list(annotation_text(stdout))
    errors = [f"decoder diagnostic: {decoder}: {text}" for decoder, text in annotations
              if DIAGNOSTIC.search(text)]
    terminal = case.stack().split(",")[-1].split(":")[0]
    payloads = [text for decoder, text in annotations if decoder == terminal]
    if not payloads:
        errors.append(f"no text annotations from {terminal}")
    if case.decoder == "modbus":
        errors.extend(f"UART diagnostic: {text}" for decoder, text in annotations if decoder == "uart")
    if stream is None:
        if case.streams:
            raise ValueError(f"{case.name} requires separate annotation streams")
        rules = case.expected
    else:
        # Every annotation in a selected SPI direction is either its data
        # or a warning. Reject extra text even when it has no warning keyword.
        _, patterns = case.expected[stream]
        rules = ((r".*", patterns),)
    for selector, patterns in rules:
        actual = [text for text in payloads if re.fullmatch(selector, text, re.I)]
        if len(actual) != len(patterns) or any(
                not re.fullmatch(pattern, text, re.I) for pattern, text in zip(patterns, actual)):
            errors.append(f"{selector!r}: expected {patterns!r}, got {actual!r}")
    return errors


def compare_pair(case, good, bad, stream=None):
    """A failing baseline and a mutant with the same payload both fail the run."""
    errors = [f"baseline: {problem}" for problem in discrepancies(case, good, stream)]
    if not discrepancies(case, bad, stream):
        errors.append("defect: decoder still accepted the expected payload")
    return errors


def run_decoder(case, path, binary, selection="", stream_name=""):
    spec = DECODERS[case.decoder]
    # --loglevel 2 keeps tool warnings and errors on stderr. A nonzero exit or
    # stderr is an execution failure, even on the deliberately damaged input.
    argv = [binary, "-l", "2", "-i", str(path), "-I", "vcd", "-P", case.stack()]
    if selection or spec.annotations:
        argv += ["-A", selection or spec.annotations]
    result = command(argv, 35)
    path.with_suffix(f"{stream_name}.stdout.txt").write_text(result.stdout)
    path.with_suffix(f"{stream_name}.stderr.txt").write_text(result.stderr)
    return result


def append_ps2_start(case, trace):
    """Add the next frame's start bit, which is not part of the RTL capture.

    The packaged decoder reports a frame at the following falling clock edge,
    and each program transfers a single frame. Both lines must be idle first.
    """
    clock, data = (1 << pin for pin in case.pins)
    bus = trace.rows[-1][1]
    if not bus & clock or not bus & data:
        raise ValueError("PS/2 bus is not idle at the end of the capture")
    start = trace.end_ps + case.next_start_ns * 1000
    return type(trace)(trace.rows + ((start, bus & ~clock & ~data),), start + 10_000_000)


def check_case(case, trace, build, binary):
    if case.next_start_ns:
        trace = append_ps2_start(case, trace)
    base = build / f"{case.name}.vcd"
    defect = build / f"{case.name}.defect.vcd"
    write_vcd(base, trace, case.pins)
    write_vcd(defect, freeze_pin(trace, *case.freeze), case.pins)
    if base.read_bytes() == defect.read_bytes():
        raise ValueError("deliberate defect disappeared at the VCD sampling rate")
    results = {}
    errors = []
    defect_rejected = False
    for index, selection in enumerate(case.streams or ("",)):
        stream = index if selection else None
        stream_name = selection.partition("=")[2].partition(":")[0]
        suffix = f".{stream_name}" if stream_name else ""
        runs = {}
        stream_errors = []
        for label, path in (("baseline", base), ("defect", defect)):
            run = run_decoder(case, path, binary, selection, suffix)
            runs[label] = run
            results[label + suffix] = run
            if run.returncode or run.stderr.strip():
                stream_errors.append(f"{label}: sigrok exit {run.returncode} or diagnostic on stderr")
        if not stream_errors:
            stream_errors.extend(f"baseline: {problem}"
                                 for problem in discrepancies(case, runs["baseline"].stdout, stream))
            if discrepancies(case, runs["defect"].stdout, stream):
                defect_rejected = True
        errors.extend(f"{stream_name}: {error}" if stream_name else error for error in stream_errors)
    if not errors and not defect_rejected:
        errors.append("defect: decoder still accepted the expected payload")
    if errors:
        for label, run in results.items():
            print(f"--- {case.name} {label}, raw stdout ---\n{run.stdout}", file=sys.stderr)
            print(f"--- {case.name} {label}, raw stderr ---\n{run.stderr}", file=sys.stderr)
    return {"case": case.name, "program": case.program, "decoder_stack": case.stack(),
            "annotations": case.streams or DECODERS[case.decoder].annotations,
            "rtl_runner": case.runner, "fixture": case.fixture, "vcd_tick_ps": VCD_TICK_PS,
            "capture_end_ps": trace.end_ps, "idle_tail_ns": case.idle_tail_ns,
            "synthetic_next_start_ns": case.next_start_ns,
            "defect_pin_edge": case.freeze, "errors": errors,
            "vcd_sha256": {p.name: sha256(p.read_bytes()).hexdigest() for p in (base, defect)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="list the selected captures without tools")
    parser.add_argument("--case", help="exact case name, decoder group, or case prefix")
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build" / "sigrok")
    parser.add_argument("--sigrok-cli", default="sigrok-cli")
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    validate_table()
    selected = select_cases(args.case)
    if not selected:
        parser.error("no matching capture")
    if args.list:
        for case in selected:
            print(f"{case.name:26s} {case.program:26s} {case.runner:8s} "
                  f"{str(case.fixture):<34s} {case.stack()}"
                  + "".join(f" -A {selection}" for selection in
                            case.streams or (DECODERS[case.decoder].annotations,) if selection))
        return 0

    build = args.build_dir.resolve()
    build.mkdir(parents=True, exist_ok=True)
    tools = {}
    for binary, flag in ((args.sigrok_cli, "--version"), (args.iverilog, "-V"), (args.vvp, "-V")):
        result = command([binary, flag], 15)
        if result.returncode:
            print(result.stdout + result.stderr, file=sys.stderr)
            parser.error(f"cannot get version of {binary}")
        tools[binary] = (result.stdout + result.stderr).strip()
    print(tools[args.sigrok_cli], flush=True)

    # Decoder help is evidence of the version-specific CLI interface. Retain
    # it even when a package or mapping is missing and a later decode fails.
    definitions = {}
    for case in selected:
        for layer in case.stack().split(","):
            decoder_id = layer.split(":")[0]
            if decoder_id not in definitions:
                result = command([args.sigrok_cli, "--show", "-P", decoder_id], 15)
                definitions[decoder_id] = result.stdout + result.stderr
    (build / "decoder-help.json").write_text(json.dumps(definitions, indent=2) + "\n")

    capture = Capture(args, build, selected)
    revision = command(["git", "rev-parse", "HEAD"], 10)
    sources = [*sorted((ROOT / "src").glob("*.v")), *sorted((ROOT / "verification").glob("*.py")),
               *sorted((ROOT / "verification").glob("*.sv")), ROOT / "test/test.py", ROOT / "test/tb.v",
               ROOT / "test/Makefile", ROOT / ".github/workflows/sigrok.yaml",
               *sorted((ROOT / "tools").glob("*.py")), ROOT / "docs/architecture.md",
               *sorted((ROOT / "programs").glob("*.*"))]
    report = {"source_revision": revision.stdout.strip(), "tools": tools,
              "python": sys.version.split()[0], "evidence": "digital RTL pin captures",
              "sources_sha256": {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
                                 for p in sources}, "cases": []}
    for case in selected:
        try:
            result = check_case(case, capture.trace(case), build, args.sigrok_cli)
        except (OSError, RuntimeError, ValueError) as error:
            result = {"case": case.name, "program": case.program, "errors": [str(error)]}
            for suffix in (".stdout.txt", ".stderr.txt", ".defect.stdout.txt", ".defect.stderr.txt"):
                path = build / f"{case.name}{suffix}"
                if path.is_file():
                    print(f"--- {path.name} ---\n{path.read_text()}", file=sys.stderr)
        report["cases"].append(result)
        print(f"{'FAIL' if result['errors'] else 'PASS'} {case.name}", flush=True)
        for error in result["errors"]:
            print(error, file=sys.stderr, flush=True)
        (build / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return 1 if any(case["errors"] for case in report["cases"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())

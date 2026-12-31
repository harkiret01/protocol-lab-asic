"""Adapt the existing RTL runners to a common resolved-wire trace."""

import csv
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Trace:
    # Integer picoseconds and eight-bit resolved bus state, relative to start.
    rows: tuple
    end_ps: int

    def __post_init__(self):
        if not self.rows or self.rows[0][0] != 0:
            raise ValueError("pin trace needs an initial sample at time zero")
        if any(not 0 <= value <= 255 for _, value in self.rows):
            raise ValueError("pin trace contains a non-binary bus value")
        if any(a[0] >= b[0] for a, b in zip(self.rows, self.rows[1:])):
            raise ValueError("pin trace timestamps must be strictly increasing")
        if self.end_ps < self.rows[-1][0] or self.end_ps <= 0:
            raise ValueError("invalid observation end")


def command(argv, timeout, cwd=ROOT, env=None):
    try:
        return subprocess.run(argv, cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"timeout after {timeout}s: {argv!r}\n"
                           f"stdout: {error.stdout!r}\nstderr: {error.stderr!r}") from error


def checked(argv, timeout, marker=None, **kwargs):
    result = command(argv, timeout, **kwargs)
    if result.returncode or (marker is not None and marker not in result.stdout):
        raise RuntimeError(f"{argv!r}\n{result.stdout}\n{result.stderr}")
    return result


def clock_trace(rows, tick_ps):
    final = rows[-1]
    if not final["done"] or final["running"] or final["fault"] or final["oe"]:
        raise ValueError("RTL program did not halt successfully and release the bus")
    return Trace(tuple((row["cycle"] * tick_ps, row["bus"]) for row in rows),
                 final["cycle"] * tick_ps)


def read_legacy(path, fixture):
    rows = []
    end = None
    with path.open() as handle:
        for record, identifier, time, bus in csv.reader(handle):
            if int(identifier) != fixture:
                continue
            ps = int(Decimal(time) * 1000)
            if record == "S":
                rows.append((ps, int(bus)))
            elif record == "E":
                end = ps
            else:
                raise ValueError(f"unknown trace record {record!r}")
    if not rows or end is None:
        raise ValueError(f"missing start/end of fixture {fixture} in {path.name}")
    start = rows[0][0]
    return Trace(tuple((time - start, value) for time, value in rows), end - start)


class Capture:
    def __init__(self, args, build, selected):
        self.args = args
        self.build = build
        self.host_cases = [case.fixture for case in selected if case.runner == "host"]
        self.group_errors = {}

    @lru_cache(maxsize=None)
    def compile(self, top, sources):
        exe = self.build / f"{top}.vvp"
        checked([self.args.iverilog, "-g2012", "-Wall", "-s", top, "-o", str(exe), *sources], 45)
        return exe

    @lru_cache(maxsize=None)
    def legacy(self, family):
        bench = "tb_protocols" if family == "legacy" else "tb_uart_service"
        top = f"tb_sigrok_{family}"
        exe = self.compile(top, ("src/pl_engine.v", f"verification/{bench}.sv",
                                 "verification/tb_sigrok_legacy.sv"))
        path = self.build / f"{family}.csv"
        checked([self.args.vvp, str(exe), f"+TRACE={path}"], 150, f"PASS {bench}")
        return path

    @lru_cache(maxsize=None)
    def named_fixtures(self):
        from named_protocols import cases
        return {fixture.name: fixture for fixture in cases()}

    def named(self, case):
        from named_protocols import assemble, model_samples, rtl_samples

        fixture = self.named_fixtures()[case.fixture]
        if fixture.program != case.program or fixture.reject or not fixture.match_artifacts:
            raise ValueError(f"unexpected named fixture {fixture.name}")
        original = ROOT / "programs" / fixture.program
        words = assemble(fixture.source)[0]
        image = [int(word, 16) for word in original.with_suffix(".hex").read_text().split()]
        if words + [0] * (256 - len(words)) != image:
            raise ValueError(f"stale image for {fixture.name}")
        # Model supplies peer drive times only. The VCD gets its bus values
        # from the actual tri-state nets in tb_named_protocols.
        _, drives = model_samples(fixture, words, False)
        exe = self.compile("tb_named_protocols", ("src/pl_engine.v", "verification/tb_named_protocols.sv"))
        args = SimpleNamespace(build_dir=self.build, vvp=self.args.vvp, rtl=exe,
                               idle_tail_ns=case.idle_tail_ns)
        return clock_trace(rtl_samples(fixture, words, drives, False, args), 25_000)

    def firmware(self, case):
        from firmware_protocols import cases, program_words, rtl_samples

        fixture = next(f for f in cases() if f.name == case.fixture and f.program == case.program)
        exe = self.compile("tb_firmware_protocols", ("src/pl_engine.v",
                                                    "verification/tb_firmware_protocols.sv"))
        return clock_trace(rtl_samples(fixture, program_words(fixture), self.build,
                                       self.args.vvp, exe), 25_000)

    def heldout(self, case):
        from reviewer_heldout import RTL, read_trace

        exe = self.compile("tb_heldout", (*RTL, "src/pl_receiver.v", "verification/tb_heldout.sv"))
        program = ROOT / "programs" / f"{case.program}.hex"
        metadata = json.loads(program.with_suffix(".json").read_text())
        path = self.build / "heldout.csv"
        checked([self.args.vvp, str(exe), f"+TRACE={path}", f"+PROGRAM={program}",
                 f"+WORDS={metadata['words']}", "+LIMIT=1"], 30, "RECORDER_COMPLETE cases=1")
        (capture,) = read_trace(path)
        if capture["id"] != case.fixture or capture["mode"] != 0 or capture["byte"] != 0:
            raise ValueError("unexpected held-out request vector")
        if capture["status"] >> 24 or capture["status"] & 1:
            raise ValueError("held-out engine did not halt successfully")
        start = capture["start"]
        # The observer emits more than one record at coincident events.
        rows = {round((time - start) * 1000): bus for time, bus, _, _ in capture["states"]}
        return Trace(tuple(sorted(rows.items())), round((capture["end"] - start) * 1000))

    @lru_cache(maxsize=None)
    def host(self):
        test_dir = ROOT / "test"
        env = dict(os.environ, PWD=str(test_dir), SIGROK_CAPTURE_DIR=str(self.build),
                   SIGROK_CAPTURE_CASES=",".join(self.host_cases),
                   PYTHONPATH=os.pathsep.join((str(ROOT / "verification"), str(ROOT / "test"),
                                               os.environ.get("PYTHONPATH", ""))))
        output = self.build / "host-results.xml"
        argv = ["make", "SIM=icarus", "COCOTB_TEST_MODULES=sigrok_host_capture",
                f"COCOTB_RESULTS_FILE={output}", f"SIM_BUILD={self.build / 'host-sim'}"]
        if Path(self.args.iverilog).is_absolute():
            argv.append(f"ICARUS_BIN_DIR={Path(self.args.iverilog).parent}")
        result = checked(argv, 150, cwd=test_dir, env=env)
        (self.build / "host.log").write_text(result.stdout + result.stderr)
        try:
            suite = ET.parse(output)
        except ET.ParseError as error:
            raise ValueError(f"invalid cocotb report: {output.name}: {error}") from error
        tests = suite.findall(".//testcase")
        if not tests or any(test.find("failure") is not None or test.find("error") is not None
                            for test in tests):
            raise RuntimeError(result.stdout + result.stderr)

    def shared_run(self, runner):
        if runner not in self.group_errors:
            try:
                return self.host() if runner == "host" else self.legacy(runner)
            except (OSError, RuntimeError, ValueError) as error:
                self.group_errors[runner] = str(error)
        raise RuntimeError(self.group_errors[runner])

    def trace(self, case):
        if case.runner in ("legacy", "service"):
            return read_legacy(self.shared_run(case.runner), case.fixture)
        if case.runner == "named":
            return self.named(case)
        if case.runner == "firmware":
            return self.firmware(case)
        if case.runner == "heldout":
            return self.heldout(case)
        if case.runner == "host":
            self.shared_run(case.runner)
            path = self.build / f"{case.fixture}.host.json"
            data = json.loads(path.read_text())
            return Trace(tuple(tuple(row) for row in data["rows"]), data["end_ps"])
        raise ValueError(f"unknown capture runner {case.runner}")

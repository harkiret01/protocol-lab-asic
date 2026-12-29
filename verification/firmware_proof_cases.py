#!/usr/bin/env python3
"""Run proof contracts, oracle falsification and one-line mutation checks."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from plasm import assemble
from plprove import prove
from timing_check import analyze


PROGRAMS = ("uart_tx", "manchester_tx", "ws2812b_tx", "nec_tx",
            "spi_mode0", "spi_mode1", "spi_mode2", "spi_mode3",
            "i2c_write_400k", "i2c_read_400k", "uart_rx", "pulse_uart_heldout", "i2c_device")

# Independent parity fixture: after each transmitted bit has reached the
# sampled loopback, toggle parity for a high bit. Frame ends with even parity.
PARITY = """PULL 400000
LDI X, 8
PINS 1, 1, 1
MARK
PINS 1, 0, 1
bits:
WAIT_AT 347
OUT LSB, 0
NOP
JMP PINLOW, 0, even
XOR ISR, 1
even:
JMP LOOP, bits
MOV OSR, ISR
WAIT_AT 347
OUT LSB, 0
WAIT_AT 347
PINS 1, 1, 1
WAIT_AT 347
HALT
"""


def sha(contents):
    return sha256(contents).hexdigest()


def load(name):
    source = (ROOT / f"programs/{name}.plasm").read_text()
    contract = (ROOT / f"contracts/{name}.json").read_text()
    return source, json.loads(contract), sha(source.encode()), sha(contract.encode())


def replace_line(source, old, new):
    lines = source.splitlines()
    assert old in lines, old
    lines[lines.index(old)] = new
    return "\n".join(lines) + "\n"


def proof_cases():
    proofs = {}
    vacuity = {}
    for name in PROGRAMS:
        source, spec, source_hash, spec_hash = load(name)
        words = assemble(source)[0]
        report = prove(words, spec)
        report.update(program_sha256=source_hash, contract_sha256=spec_hash)
        expected = "UNKNOWN" if spec.get("open_ended") else "PROVED"
        assert report["verdict"] == expected and report["paths"] > 0, (name, report)
        assert report["paths"] >= report["scenarios"], (name, report)
        proofs[name] = report
        impossible = prove(words, dict(spec, assume=False))
        assert impossible["verdict"] == "INVALID" and not impossible["paths"], impossible
        vacuity[name] = {"nonempty_terminal_classes": report["paths"],
                         "impossible_assumption": impossible["reason"]}
        print(name, report["verdict"], report["paths"], report["clocks"], report["seconds"], flush=True)
    return proofs, vacuity


def program_mutants():
    _, uart, _, _ = load("uart_tx")
    parity_spec = dict(uart, parity="even", loopback=1,
                       scope="Every preloaded byte; even-parity 8E1 waveform and empty FIFO timeout")
    parity_base = prove(assemble(PARITY)[0], parity_spec)
    assert parity_base["verdict"] == "PROVED", parity_base
    targets = (
        ("wrong bit order", "uart_tx", "OUT LSB, 0", "OUT MSB, 0", True),
        ("one clock late", "uart_tx", "WAIT_AT BIT", "WAIT_AT 348", True),
        ("dropped branch", "uart_tx", "JMP LOOP, bits", "NOP", True),
        ("lost path condition", "parity", "JMP PINLOW, 0, even", "JMP even", True),
        ("wrong parity", "parity", "XOR ISR, 1", "XOR ISR, 0", True),
        ("swapped pin", "spi_mode0", "OUT MSB, 1", "OUT MSB, 0", True),
        ("Manchester bit order", "manchester_tx", "OUT MSB, 1", "OUT LSB, 1", False),
        ("WS2812B bit order", "ws2812b_tx", "OUT MSB, 1", "OUT LSB, 1", False),
        ("NEC wrong complement", "nec_tx", "XOR ISR, 255", "XOR ISR, 254", False),
        ("SPI mode 1 wrong receive order", "spi_mode1", "IN MSB, 2", "IN LSB, 2", False),
        ("SPI mode 2 wrong receive order", "spi_mode2", "IN MSB, 2", "IN LSB, 2", False),
        ("SPI mode 3 wrong receive order", "spi_mode3", "IN MSB, 2", "IN LSB, 2", False),
        ("I2C write bit order", "i2c_write_400k", "OUT MSB, 1", "OUT LSB, 1", False),
        ("I2C read bit order", "i2c_read_400k", "IN MSB, 1", "IN LSB, 1", False),
        ("UART receive bit order", "uart_rx", "IN LSB, 0", "IN MSB, 0", False),
        ("held-out wrong transform", "pulse_uart_heldout", "XOR ISR, 0xa5", "XOR ISR, 0xa4", False),
        ("I2C device wrong address ACK", "i2c_device", "XOR ISR, 0xa0", "XOR ISR, 0xa2", False),
    )
    result = []
    for label, name, old, new, requires_timing in targets:
        if name == "parity":
            source, spec = PARITY, parity_spec
        else:
            source, spec, _, _ = load(name)
        mutated = replace_line(source, old, new)
        words = assemble(mutated)[0]
        measured = prove(words, spec)
        assert measured["verdict"] == "FAILED" and measured["model_replay"], (label, measured)
        timing = analyze(words, tx_ready_max=0, wait_ready_max=1, rx_space=True, owner=spec["owner"])
        if requires_timing:
            assert timing["status"] == "bounded_under_assumptions", (label, timing)
        result.append(dict(category="program", label=label, program=name, old=old, new=new,
                           sha256=sha(mutated.encode()), timing_only=timing["status"],
                           replay=measured["model_replay"], witness=measured["counterexample"]))
        print("caught", label, flush=True)
    return result


def contract_mutants():
    mutants = (
        ("UART wrong period", "uart_tx", "cell", 348),
        ("Manchester changed half-cell", "manchester_tx", "cell", 19),
        ("SPI shifted clock phase", "spi_mode2", "mode", 3),
        ("I2C too-long START setup minimum", "i2c_read_400k", "delimiter_setup", 100),
        ("held-out wrong response XOR", "pulse_uart_heldout", "xor", 164),
    )
    results = []
    for label, name, field, value in mutants:
        source, spec, _, _ = load(name)
        report = prove(assemble(source)[0], dict(spec, **{field: value}))
        assert report["verdict"] == "FAILED" and report["model_replay"], (label, report)
        results.append(dict(category="contract", label=label, program=name, field=field, value=value,
                            replay=report["model_replay"]))
        print("caught", label, flush=True)
    return results


def semantics_mutants():
    targets = (
        ("wrong symbolic XOR", "plproof_bits.py", 'return self.operation("^", other)',
         'return self.operation("|", other)', "halt", "symbolic byte XOR"),
        ("lost inherited path guard", "plproof_bits.py", 'no = self.apply("&", self.condition, self.invert(node))',
         'no = self.invert(node)', "halt", "unnecessary split"),
        ("wrong WAIT edge polarity", "plproof_model.py", 'int(mode == 2))',
         'int(mode == 3))', "wait_rise", "silent span"),
        ("symbolic ISR right shift reversed", "plproof_bits.py",
         'self.nodes[n:] + (0,) * n', '(0,) * n + self.nodes[:8 - n]',
         "nested_loops", "isr:"),
    )
    results = []
    with TemporaryDirectory(prefix="firmware-proof-mutants-", dir=ROOT) as folder:
        scratch = Path(folder)
        shutil.copytree(ROOT / "tools", scratch / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        (scratch / "verification").mkdir()
        shutil.copy2(ROOT / "verification/firmware_proof_differential.py", scratch / "verification")
        shutil.copytree(ROOT / "programs", scratch / "programs")
        for label, name, old, new, case_name, expected in targets:
            target = scratch / "tools" / name
            baseline = (ROOT / "tools" / name).read_text()
            assert baseline.count(old) == 1
            target.write_text(baseline.replace(old, new, 1))
            run = subprocess.run([sys.executable, "-B", str(scratch / "verification/firmware_proof_differential.py"),
                                  "--case", case_name], text=True, capture_output=True, check=False)
            assert run.returncode == 1 and "AssertionError:" in run.stderr and expected in run.stderr, (
                label, run.returncode, run.stderr)
            results.append(dict(category="semantics", label=label, file=name, old=old, new=new,
                                rejection=run.stderr.splitlines()[-1]))
            target.write_text(baseline)
            print("caught", label, flush=True)
        target = scratch / "tools/plprove.py"
        original = target.read_text()
        old, new = "pending.extend((branch.no, branch.yes))", "pending.append(branch.yes)"
        assert original.count(old) == 1
        target.write_text(original.replace(old, new))
        run = subprocess.run([sys.executable, "-B", str(target), "programs/ws2812b_tx.plasm",
                              "contracts/ws2812b_tx.json", "--json"], cwd=ROOT,
                             text=True, capture_output=True, check=False)
        report = json.loads(run.stdout)
        assert run.returncode == 1 and report["verdict"] == "UNKNOWN" and (
            "terminal conditions do not cover" in report["reason"]), report
        results.append(dict(category="semantics", label="drop one symbolic branch", file="plprove.py",
                            old=old, new=new, rejection=report["reason"]))
        print("caught drop one symbolic branch", flush=True)
    return results


def option_findings():
    result = {}
    for name in ("uart_tx", "manchester_tx", "pulse_uart_heldout"):
        source, spec, _, _ = load(name)
        report = prove(assemble(source)[0], spec, l1=True)
        assert report["verdict"] == "FAILED" and report["model_replay"], (name, report)
        result[name] = report
    for mode in range(4):
        name = f"spi_mode{mode}"
        source, spec, _, _ = load(name)
        report = prove(assemble(source)[0], dict(spec, first_edge=[20, 20]))
        assert report["verdict"] == "FAILED" and report["model_replay"], (name, report)
        result[f"{name}_extra_cs_grid"] = report
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--mutants-only", action="store_true")
    args = parser.parse_args()
    report = {}
    if not args.mutants_only:
        report["proofs"], report["vacuity"] = proof_cases()
        report["option_findings"] = option_findings()
        words, spec, _, _ = load("uart_tx")
        limited = prove(assemble(words)[0], spec, max_steps=1)
        assert limited["verdict"] == "UNKNOWN", limited
        report["limit_test"] = limited
    report["mutants"] = program_mutants() + contract_mutants() + semantics_mutants()
    report["python"] = sys.version.split()[0]
    paths = [Path(__file__).resolve(), ROOT / "src/pl_engine.v", ROOT / "src/project.v",
             *(ROOT / "tools").glob("plproof*.py"), ROOT / "tools/plprove.py",
             *(ROOT / "tools" / n for n in ("plasm.py", "plmodel.py", "timing_check.py"))]
    report["sources_sha256"] = {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in sorted(paths)}
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"PASS {len(report['mutants'])} mutants rejected")


if __name__ == "__main__":
    main()

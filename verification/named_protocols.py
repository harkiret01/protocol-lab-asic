#!/usr/bin/env python3
"""Run named firmware against independent digital peers, then replay in RTL."""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys

from firmware_protocols import FIELDS, Machine, Pins, ProtocolError, ROOT, assemble, require
from differential import compare_rows
from extra_cases import extra_cases
import named_can
import named_jtag
import named_ps2
import named_spi
import named_swd
from named_programs import can_rx, can_tx, jtag_host, ps2_host_rx, ps2_host_tx, ps2_keyboard_command, ps2_keyboard_tx, spi_device, swd_host


@dataclass(frozen=True)
class Run:
    name: str
    program: str
    source: str
    peer: object
    judge: object
    tx: tuple = ()
    owner: int = 1
    open_drain: int = 0
    bias: int = 3
    limit: int = 60000
    reject: str = ""
    phase_ns: int = 1
    match_artifacts: bool = False


def can_cases():
    examples = ((0x123, b"\x00\xff"), (0x000, b""), (0x7ff, bytes(range(8))),
                (0x555, b"\xff"*8))
    for rate in (125_000, 500_000):
        for role, generator in (("tx", can_tx), ("rx", can_rx)):
            program = f"can_{'rx_match' if role == 'rx' else role}_{rate//1000}k"
            for index, (identifier, payload) in enumerate(examples):
                source = generator(rate, identifier, payload)
                modes = ("ack", "no_ack") if role == "tx" else ("valid", "corrupt_crc", "corrupt_delimiter")
                if role == "tx" and index == 0:
                    modes += ("lost",)
                for scenario in modes:
                    late = (40_000_000 // rate) * 3 // 4 - 3
                    for skew in ((0, 2, late) if role == "tx" else (0, 1)):
                        def peer(r=rate, i=identifier, p=payload, d=role, s=scenario, k=skew):
                            return named_can.Peer(r, i, p, d, s, k)

                        def judge(pins, r=rate, i=identifier, p=payload, d=role, s=scenario):
                            return named_can.check(pins, r, i, p, d, s)

                        name = f"{program}_{index}_{scenario}_{skew}"
                        case = Run(name, program, source, peer, judge, match_artifacts=(index == 0))
                        yield case
                        if index == skew == 0 and scenario in ("ack", "valid", "lost"):
                            if scenario == "ack":
                                bad = source.replace("JMP PINLOW, 1, end", "NOP", 1)
                                rejection = "CAN ACK status"
                            elif scenario == "valid":
                                bad = source.replace("STAGE 1, 0, 1", "STAGE 1, 1, 1", 1)
                                rejection = "CAN receiver ACK timing"
                            else:
                                bad = source.replace("lost:\n", "lost:\nDELAY 320\n")
                                rejection = "CAN arbitration release"
                            yield replace(case, name=name+"_defect", source=bad, reject=rejection,
                                          match_artifacts=False)
                            if scenario == "ack":
                                yield replace(case, name=name+"_bad_crc",
                                              source=source.replace("LDI OSR, 160", "LDI OSR, 32", 1),
                                              reject="CAN CRC", match_artifacts=False)


def swd_cases():
    vectors = ((0x2ba01477, 0x01000000, 1, 1, 0), (0, 0, 1, 1, 0),
               (0xffffffff, 0xffffffff, 1, 1, 0), (0x80000000, 0x21, 1, 1, 0),
               (0x2ba01477, 0, 2, 1, 0), (0x2ba01477, 0, 4, 1, 0),
               (1, 0, 1, 2, 0), (1, 0, 1, 4, 0),
               (0x80000000, 0, 1, 1, 1), (0, 0, 1, 1, 1))
    source = swd_host()
    for index, vector in enumerate(vectors):
        data, word, rd, wr, bad = vector
        tx = (*word.to_bytes(4, "little"), named_swd.parity(word)) if rd == wr == 1 and not bad else ()
        for lag in (0, 4):
            def peer(d=data, r=rd, w=wr, b=bad, k=lag):
                return named_swd.Target(d, r, w, b, k)

            def judge(pins, v=vector):
                return named_swd.check(pins, *v)

            case = Run(f"swd_host_{index}_{lag}", "swd_host", source, peer, judge,
                       tx=tx, owner=3, bias=2, match_artifacts=True)
            yield case
            if lag == 0 and index == 0:
                yield replace(case, name=case.name+"_write_parity", tx=(*tx[:4], 1-tx[4]),
                              reject="SWD SELECT parity")
            if lag == 0 and index == 8:
                yield replace(case, name=case.name+"_read_parity",
                              source=source.replace("LDI ISR, 0x80", "LDI ISR, 0x00"),
                              reject="SWD result or read parity handling", match_artifacts=False)


def jtag_cases():
    vectors = ((0x12345679, 0x3c, 5, 2, 0xa5), (1, 0, 1, 3, 0),
               (0x7fffffff, 0xff, 13, 2, 0xff))
    source = jtag_host()
    for index, vector in enumerate(vectors):
        identifier, data, capture, ir, write = vector
        for initial in named_jtag.NEXT:
            for lag in (0, 4):
                def peer(s=initial, i=identifier, d=data, c=capture, k=lag):
                    return named_jtag.Tap(s, i, d, c, k)

                def judge(pins, v=vector):
                    return named_jtag.check(pins, *v)

                case = Run(f"jtag_host_{index}_{initial}_{lag}", "jtag_host", source, peer, judge,
                           tx=(ir, write), owner=7, bias=2, match_artifacts=True, limit=5000)
                yield case
                if index == lag == 0 and initial == "reset":
                    yield replace(case, name=case.name+"_short_reset",
                                  source=source.replace("LDI X, 5", "LDI X, 4", 1),
                                  match_artifacts=False, reject="JTAG reset needs five")
                    yield replace(case, name=case.name+"_wrong_order",
                                  source=source.replace("OUT LSB, 2", "OUT MSB, 2", 1),
                                  match_artifacts=False, reject="JTAG TDI scan data")


def ps2_cases():
    generators = {"host_rx": ps2_host_rx, "host_tx": ps2_host_tx, "keyboard_tx": ps2_keyboard_tx}
    vectors = ((0x00, False, 1), (0xff, False, 1), (0x96, False, 1),
               (0x1c, False, 1), (0xf4, False, 1),
               (0x1c, True, 1), (0xa5, False, 0))
    for role, generator in generators.items():
        source = generator()
        program = f"ps2_{role}"
        for index, (byte, bad, stop) in enumerate(vectors):
            if role != "host_rx" and (bad or not stop):
                continue
            phases = ((30_000, 5_000), (50_000, 25_000)) if role != "keyboard_tx" else ((40_000, 0),)
            for phase, offset in phases:
                def judge(pins, r=role, b=byte, p=bad, s=stop):
                    return named_ps2.check(pins, r, b, p, s)

                if role == "host_rx":
                    def peer(b=byte, t=phase, o=offset, p=bad, s=stop):
                        return named_ps2.DeviceSender(b, t, o, p, s)
                    tx = ()
                elif role == "host_tx":
                    def peer(t=phase, o=offset):
                        return named_ps2.DeviceReceiver(t, 100_000 if o == 5_000 else 15_000_000, True)
                    tx = (byte, named_ps2.parity(byte))
                else:
                    def peer():
                        return lambda cycle, bus, pins, oe: (0, 0)
                    tx = (byte,)
                owner = 0 if role == "host_rx" else 3
                case = Run(f"{program}_{index}_{phase}", program, source, peer, judge,
                           tx=tx, owner=owner, open_drain=owner, match_artifacts=True,
                           limit=660_000 if role == "host_tx" else 60_000)
                yield case
                if role == "host_rx" and bad and phase == 30_000:
                    yield replace(case, name=case.name+"_false_parity",
                                  source=source.replace("LDI ISR, 1", "LDI ISR, 0", 1),
                                  match_artifacts=False, reject="PS/2 receive framing/parity status")
                elif role == "host_tx" and index == 0 and phase == 30_000:
                    yield replace(case, name=case.name+"_no_ack",
                                  peer=lambda: named_ps2.DeviceReceiver(30_000, 100_000, False),
                                  judge=lambda pins: named_ps2.check(pins, "host_tx", 0, ack=False))
                    yield replace(case, name=case.name+"_short_inhibit",
                                  source=source.replace("DELAY 4800", "DELAY 3700", 1),
                                  peer=lambda: named_ps2.DeviceReceiver(30_000, 100_000, True, minimum_inhibit=3900),
                                  match_artifacts=False, reject="PS/2 request-to-send inhibit")
                elif role == "keyboard_tx" and index == 0:
                    yield replace(case, name=case.name+"_bad_parity",
                                  source=source.replace("PINS 2, 2, 2\nJMP parity", "PINS 2, 0, 2\nJMP parity"),
                                  match_artifacts=False, reject="PS/2 parity on wire")


def ps2_command_cases():
    source = ps2_keyboard_command()
    for byte, bad in ((0xf4, False), (0xf4, True), (0, False), (255, False)):
        for inhibit, setup in ((4000, 200), (5000, 1000)):
            def peer(b=byte, e=bad, i=inhibit, s=setup):
                return named_ps2.HostSender(b, e, 1, i, s)

            def judge(pins, b=byte, e=bad):
                return named_ps2.check_command(pins, b, e)

            case = Run(f"ps2_keyboard_command_{byte:02x}_{int(bad)}_{inhibit}",
                       "ps2_keyboard_command", source, peer, judge, owner=3,
                       open_drain=3, match_artifacts=True, limit=100_000)
            yield case
            if byte == 0xf4 and bad and inhibit == 4000:
                yield replace(case, name=case.name+"_wrong_resend",
                              source=source.replace("LDI OSR, 0xfe", "LDI OSR, 0xfa"),
                              match_artifacts=False, reject="PS/2 keyboard ACK/Resend")


def spi_cases():
    for mode in range(4):
        program = f"spi_device_mode{mode}"
        source = spi_device(mode)
        # Sweep both sides of the timing bound. The minimum and maximum
        # tested subclock offsets share the same synchronized cycle class.
        for mosi, miso in ((0x96, 0x69), (0, 255), (255, 0), (0x81, 0x7e)):
            for start in range(16, 20):
                for half in (5, 6):
                    offsets = range(1, 25) if mosi == 0x96 and half == 5 else (1, 24)
                    for phase in offsets:
                        def peer(m=mode, value=mosi, s=start, h=half):
                            return named_spi.controller(m, value, s, h)

                        def judge(pins, m=mode, sent=mosi, reply=miso, h=half, k=phase):
                            return named_spi.check(pins, m, sent, reply, h, k)

                        name = f"{program}_{mosi:02x}_{miso:02x}_{start}_{phase}_{half}"
                        yield Run(name, program, source, peer, judge, tx=(miso,),
                                  owner=4, bias=8+(mode >> 1), limit=300,
                                  match_artifacts=True, phase_ns=phase)
        case = Run(f"{program}_too_fast", program, source,
                   lambda m=mode: named_spi.controller(m, 0x96, 16, 4),
                   lambda pins, m=mode: named_spi.check(pins, m, 0x96, 0x69, 4, 1),
                   tx=(0x69,), owner=4, bias=8+(mode >> 1), limit=300,
                   reject="SPI MISO")
        yield case
        yield replace(case, name=f"{program}_wrong_order",
                      peer=lambda m=mode: named_spi.controller(m, 0x96, 16, 6),
                      judge=lambda pins, m=mode: named_spi.check(pins, m, 0x96, 0x69, 6, 1),
                      source=source.replace("IN MSB, 1", "IN LSB, 1"),
                      reject="SPI MOSI sampled data")


def model_samples(case, words, l1):
    machine = Machine(words, owner=case.owner, open_drain=case.open_drain, l1=l1)
    require(len(case.tx) <= 8, f"{case.name}: fixture TX FIFO exceeds hardware capacity")
    machine.tx.extend(case.tx)
    peer = case.peer()
    bus = sync1 = sync2 = case.bias
    rows, drives = [], []
    previous = None
    for cycle in range(case.limit):
        observed = sync2
        sync1, sync2 = bus, sync1
        event = machine.step(observed, start=(cycle == 0))
        base = (machine.pins & machine.oe) | (case.bias & ~machine.oe)
        mask, value = peer(cycle, base, machine.pins, machine.oe)
        require(not ((value ^ machine.pins) & mask & machine.oe), "peer/firmware contention")
        drives.append((mask << 8) | (value & mask))
        bus = (base & ~mask) | (value & mask)
        push = event is not None and event.kind == 3
        sample = (bus, machine.pins, machine.oe, observed, 0,
                  int(event is not None and event.kind == 4), int(push),
                  event.data if push else 0, machine.fault, int(machine.running), int(machine.done))
        if sample != previous:
            rows.append(dict(zip(FIELDS, sample), cycle=cycle))
            previous = sample
        if not machine.running:
            return rows, drives
    raise RuntimeError(f"{case.name}: model watchdog ({case.limit} clocks)")


def check(case, rows):
    require(rows[-1]["done"] and not rows[-1]["fault"] and not rows[-1]["oe"],
            f"{case.name}: unsuccessful halt (fault {rows[-1]['fault']})")
    require(sum(r["tx_pop"] for r in rows) == len(case.tx), "unexpected TX FIFO consumption")
    try:
        result = case.judge(Pins(rows))
    except ProtocolError as error:
        if case.reject and str(error).startswith(case.reject):
            return {"rejected": str(error)}
        raise ProtocolError(f"{case.name}: {error}") from error
    require(not case.reject, f"{case.name}: accepted intentional defect")
    return result


def rtl_samples(case, words, drives, l1, args):
    def hexfile(kind, values, width):
        path = args.build_dir / f"{case.name}-{int(l1)}-{kind}.hex"
        path.write_text("".join(f"{word:0{width}x}\n" for word in values))
        return path.resolve()

    program = hexfile("program", words+[0]*(256-len(words)), 8)
    tx = hexfile("tx", list(case.tx)+[0]*(8-len(case.tx)), 2)
    stimulus = (args.build_dir / f"{case.name}-{int(l1)}-peer.txt").resolve()
    with stimulus.open("w") as handle:
        previous = 0
        for cycle, drive in enumerate(drives):
            if drive != previous:
                handle.write(f"{cycle} {drive:04x}\n")
                previous = drive
    trace = (args.build_dir / f"{case.name}-{int(l1)}.csv").resolve()
    argv = [args.vvp, str(args.rtl.resolve()), f"+PROGRAM={program}", f"+TX={tx}",
            f"+PEER={stimulus}", f"+TRACE={trace}", f"+LIMIT={len(drives)}",
            f"+OWNER={case.owner}", f"+OD={case.open_drain}", f"+BIAS={case.bias}",
            f"+TX_COUNT={len(case.tx)}", f"+L1={int(l1)}", f"+PHASE_NS={case.phase_ns}"]
    idle_tail_ns = getattr(args, "idle_tail_ns", 0)
    if idle_tail_ns:
        argv.append(f"+IDLE_TAIL_NS={idle_tail_ns}")
    run = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=30)
    if run.returncode or "PASS tb_named_protocols" not in run.stdout:
        raise RuntimeError(f"{case.name}: {run.stdout}{run.stderr}")
    with trace.open() as handle:
        return [{key: int(val) for key, val in row.items()} for row in csv.DictReader(handle)]


def cases():
    yield from can_cases()
    yield from swd_cases()
    yield from jtag_cases()
    yield from ps2_cases()
    yield from ps2_command_cases()
    yield from spi_cases()
    yield from extra_cases(Run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build" / "named-protocols")
    rtl = parser.add_mutually_exclusive_group()
    rtl.add_argument("--rtl", type=Path, help="use an already compiled tb_named_protocols")
    rtl.add_argument("--run-rtl", action="store_true", help="compile and run RTL with Icarus")
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--case", help="case name prefix")
    args = parser.parse_args()
    args.build_dir.mkdir(parents=True, exist_ok=True)
    compile_command = None
    if args.run_rtl:
        if not shutil.which(args.iverilog) or not shutil.which(args.vvp):
            parser.error("--run-rtl needs iverilog and vvp on PATH or explicit tool paths")
        args.rtl = (args.build_dir / "named-protocols.vvp").resolve()
        compile_command = [args.iverilog, "-g2012", "-Wall", "-s", "tb_named_protocols",
                           "-o", str(args.rtl), "src/pl_engine.v", "verification/tb_named_protocols.sv"]
        subprocess.run(compile_command, cwd=ROOT, check=True, timeout=60)
    report = {"level": "engine RTL and model" if args.rtl else "ISA model",
              "clock_hz": 40_000_000, "shifter": False, "python": sys.version.split()[0], "cases": []}
    if compile_command:
        report["iverilog_command"] = compile_command
        version = subprocess.run([args.iverilog, "-V"], capture_output=True, text=True, check=True)
        report["iverilog"] = (version.stdout or version.stderr).splitlines()[0]
    if args.rtl:
        report["rtl_binary_sha256"] = sha256(args.rtl.read_bytes()).hexdigest()
        version = subprocess.run([args.vvp, "-V"], capture_output=True, text=True, check=True)
        report["vvp"] = (version.stdout or version.stderr).splitlines()[0]
    paths = [Path(__file__), *Path(__file__).parent.glob("named_*.py"),
             ROOT / "verification/tb_named_protocols.sv", ROOT / "verification/firmware_protocols.py",
             ROOT / "tools/named_programs.py", ROOT / "tools/extra_programs.py",
             ROOT / "verification/extra_cases.py", ROOT / "tools/plmodel.py",
             ROOT / "tools/plasm.py", ROOT / "src/pl_engine.v", ROOT / "docs/architecture.md"]
    report["sources_sha256"] = {str(path.resolve().relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
                                for path in paths}
    for case in cases():
        if args.case and not case.name.startswith(args.case):
            continue
        words = assemble(case.source)[0]
        if case.match_artifacts:
            base = ROOT / "programs" / case.program
            require(base.with_suffix(".plasm").read_text().strip() == case.source.strip(),
                    "stale assembly")
            require([int(line, 16) for line in base.with_suffix(".hex").read_text().splitlines()]
                    == words + [0]*(256-len(words)), "stale hex")
            require(json.loads(base.with_suffix(".json").read_text())["words"] == len(words), "stale metadata")
        for l1 in (False, True):
            rows, drives = model_samples(case, words, l1)
            result = check(case, rows)
            if args.rtl:
                actual = rtl_samples(case, words, drives, l1, args)
                check(case, actual)
                differences = compare_rows(actual, rows)
                require(not differences, f"{case.name} L1={l1}: RTL/model differences {differences}")
            report["cases"].append({"case": case.name, "program": case.program,
                                    "l1": l1, "words": len(words), "tx_fifo": list(case.tx),
                                    "owner": case.owner, "open_drain": case.open_drain,
                                    "bias": case.bias, "peer_phase_ns": case.phase_ns,
                                    "word_sha256": sha256(b"".join(w.to_bytes(4, "big") for w in words)).hexdigest(),
                                    "cycles": len(drives), "result": result})
            print(f"PASS {case.name} L1={int(l1)}: {result}", flush=True)
    if not report["cases"]:
        parser.error("no matching cases")
    (args.build_dir / "report.json").write_text(json.dumps(report, indent=2)+"\n")
    if args.rtl:
        print("PASS tb_named_protocols")


if __name__ == "__main__":
    main()

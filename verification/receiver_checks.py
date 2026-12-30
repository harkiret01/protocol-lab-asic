#!/usr/bin/env python3
"""Receiver model checks and repeatable finite pin timing sweeps."""
import argparse
from collections import deque
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import subprocess
import sys
import types
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from plasm import AssemblyError, assemble, decode
from plmodel import Machine
from receiver_judge import ieee8023, ipv4_echo_request, private_nrz, usb_low_speed
from receiver_wire import (ETH_CELL_NS, INVENTED_CELL_NS, USB_CELL_NS, bits_lsb,
                           edges, ethernet, ethernet_frame, invented, invented_payload,
                           usb, usb_body)


@lru_cache(maxsize=None)
def program(name):
    return assemble((ROOT / "programs" / (name + ".plasm")).read_text())


def capture_header(words, start=0):
    """Find RXIN, stepping over the literal word after RXPOLY, RXINIT and RXRES."""
    i = start
    while words[i] >> 24 != 0xff:
        i += 2 if words[i] >> 24 in (0xfb, 0xfc, 0xfd) else 1
    return i


def simulate(words, trace, *, entry=0, l1=False, shifter=False, receiver=True,
             duty=0.5, cycles=None, cancel=None):
    m = Machine(words, l1=l1, shifter=shifter, receiver=receiver)
    idle = trace[0][1]
    pending = deque([(idle, idle)] * 2)
    index, value = 1, idle
    if cycles is None:
        cycles = int(trace[-1][0] / 25) + 32500
    for cycle in range(cycles):
        rise_time = 25 * cycle
        fall_time = rise_time + 25 * duty
        while index < len(trace) and trace[index][0] <= rise_time:
            value = trace[index][1]
            index += 1
        rising = value
        while index < len(trace) and trace[index][0] <= fall_time:
            value = trace[index][1]
            index += 1
        pending.append((rising, value))
        r, f = pending.popleft()
        stop, reset = False, False
        if cancel and m.capture.live and m.capture.write:
            stop, reset = cancel == "stop", cancel == "reset"
        m.step(r, half_pins=f, start=cycle == 0, start_pc=entry, stop=stop, reset=reset)
        if not m.running:
            return m
    raise AssertionError("model exceeded finite test bound")


def packed(bits, msb=False):
    return [sum(bit << (31 - j if msb else j) for j, bit in enumerate(bits[offset:offset + 32]))
            for offset in range(0, len(bits), 32)]


def receive(name, waveform, entry="", **kwargs):
    words, info = program(name)
    pc = info["symbols"][entry] if entry else 0
    return simulate(words, waveform, entry=pc, **kwargs)



def check_frame(m, bits, *, msb=False, crc=True):
    expected_status = (1 if crc else 0) | (32 if len(bits) % 8 else 0)
    assert m.done and m.fault == 0
    assert [value for _, value in m.rx] == [expected_status], (m.rx, m.x, m.y)
    assert m.x | (m.y << 8) == len(bits)
    expected = packed(bits, msb)
    first = m.capture.address - len(expected)
    assert m.words[first:m.capture.address] == expected
    assert set(range(first, m.capture.address)) <= m.valid


def reject(judge, waveform):
    try:
        judge(waveform)
    except ValueError:
        return
    raise AssertionError("wire judge accepted a deliberate defect")


def disabled_model_bound():
    """Compare 32,768 cycles with the base interpreter on the same instructions."""
    source = subprocess.check_output(
        ["git", "show", "3c1e9a1:tools/plmodel.py"], cwd=ROOT, text=True)
    base = types.ModuleType("base_receiver_model")
    sys.modules[base.__name__] = base
    exec(compile(source, "base:tools/plmodel.py", "exec"), base.__dict__)
    rng = random.Random(23190)
    instructions, _ = assemble("""PINS 0xff, 0x80, 0x81
LDI Y, 3
WAIT HIGH, 2, 8
IN LSB, 2
JMP YLOOP, 2
PUSH
PULL 7
MARK
STAGE 0xf0, 0x20, 0xf0
COMMIT_AT 7
HALT
""")
    for case in range(256):
        # Exercise paths with and without a blocked or removed successor.
        options = dict(l1=bool(case & 1), shifter=bool(case & 2))
        words = list(instructions)
        if case & 4:
            words[case % len(words)] = ((0xf9 + case % 7) << 24) | rng.getrandbits(24)
        valid = set(range(len(words))) - ({case % len(words)} if case & 8 else set())
        before = base.Machine(words, valid=valid, **options)
        after = Machine(words, valid=valid, receiver=False, **options)
        for cycle in range(128):
            pins = rng.randrange(256)
            ctl = dict(start=cycle in (0, 50, 97), stop=cycle == 35 and bool(case & 16),
                       reset=cycle == 80 and bool(case & 32), rx_full=bool(case & 64),
                       start_pc=case % len(words) if case & 128 else 0)
            a = before.step(pins, **ctl)
            b = after.step(pins, half_pins=rng.randrange(256), **ctl)
            assert (None if a is None else vars(a)) == (None if b is None else vars(b))
            for reg in ("pc", "running", "done", "fault", "pins", "oe", "isr", "osr",
                        "x", "y", "rx", "tx", "next_exec", "read_result"):
                assert getattr(before, reg) == getattr(after, reg), (case, cycle, reg)
    print("Disabled model comparison: 256 cases x 128 cycles", flush=True)


def window_model_bound():
    """Check every 8-bit RXIN PC and reservation field against the model."""
    m = Machine([0] * 256, receiver=True)
    m.receiver = True
    config, _ = assemble("RXLINE 0, 0, 0, 0, 410, 0\nRXSYNC 1, 1, 1\nRXFRAME 0, 0, 0, 0, 1")
    for word in config:
        m.capture.configure(decode(word, receiver=True))
    assert m.capture.ready()
    for pc in range(256):
        for window in range(256):
            m.pc, m.fault, m.running = pc, 0, True
            m.capture.live = False
            m.words[pc] = 0xff000100 | window
            m.execute(0, False)
            assert m.capture.live == (pc + 1 + window < 256), (pc, window)
            if m.capture.live:
                assert (m.capture.address, m.capture.limit) == (pc + 1, pc + 1 + window)
            else:
                assert m.fault == 2
    print("Model window acceptance: all 65,536 PC/window combinations", flush=True)


def scenarios():
    for ping in (False, True):
        frame = ethernet_frame(ping)
        wire = ethernet(frame)
        assert ieee8023(wire) == frame
        if ping:
            assert len(ipv4_echo_request(ieee8023(wire))) == 52
        for l1 in (False, True):
            for shifter in (False, True):
                check_frame(receive("eth10_rx", wire, l1=l1, shifter=shifter), bits_lsb(frame))
    prelude, _ = assemble("""SYMCFG 0, 4, 4, 4
SYMDIV 1
SYMOUT 1
.word 0
""")
    words, _ = program("eth10_rx")
    frame = ethernet_frame()
    m = simulate(prelude + words, ethernet(frame), l1=True, shifter=True)
    check_frame(m, bits_lsb(frame))
    assert any(event.oe & 4 and event.pins & 4 for event in m.events)
    for kind in ("token", "data", "ack"):
        wire = usb(kind)
        pid, body = usb_body(kind)
        assert usb_low_speed(wire) == (pid, body)
        check_frame(receive("usb_ls_packet_rx", wire, kind), body, crc=bool(body))
    for seed in range(8):
        wire = invented(seed=seed)
        assert private_nrz(wire) == invented_payload(seed)
        check_frame(receive("invented_rx", wire), invented_payload(seed), msb=True)

    # The opposite Manchester polarity and swapped differential pair are
    # accepted when firmware explicitly selects those polarities.
    frame = ethernet_frame()
    words, _ = program("eth10_rx")
    wire = [(t, p ^ 1) for t, p in ethernet(frame)]
    check_frame(simulate([words[0] | 4, *words[1:]], wire), bits_lsb(frame))
    words, info = program("usb_ls_packet_rx")
    token = info["symbols"]["token"]
    words = list(words)
    words[token] ^= (1 << 3) | (1 << 6)
    check_frame(simulate(words, usb("token", defect="polarity"), entry=token), usb_body("token")[1])

    # Each defective waveform is independently rejected before testing firmware.
    for defect in ("bad_crc", "cut", "polarity"):
        wire = ethernet(ethernet_frame(), defect=defect)
        reject(ieee8023, wire)
        m = receive("eth10_rx", wire)
        assert m.done and not m.fault and not m.rx[0][1] & 1
    for defect in ("bad_crc", "cut", "missing_end", "stuff", "overlong", "polarity"):
        wire = usb("data", defect=defect)
        reject(usb_low_speed, wire)
        m = receive("usb_ls_packet_rx", wire, "data")
        status = m.rx[0][1]
        assert m.done and not m.fault and not status & 1, (defect, status, m.x)
        flag = {"missing_end": 16, "stuff": 4, "overlong": 2, "polarity": 16}.get(defect, 0)
        assert (status & flag) == flag, (defect, status, flag)
    for defect in ("bad_crc", "cut", "polarity"):
        wire = invented(defect=defect)
        reject(private_nrz, wire)
        m = receive("invented_rx", wire)
        assert m.done and not m.fault and not m.rx[0][1] & 1

    # Both characters and limit are independently observable. Illegal Receiver
    # opcodes stay illegal even with L1 and Shifter enabled.
    for opcode in range(0xf9, 0x100):
        for l1 in (False, True):
            for shifter in (False, True):
                m = simulate([opcode << 24, 0], [(0, 0)], receiver=False, l1=l1, shifter=shifter)
                assert m.fault == 1 and m.pc == 0 and not m.rx
    illegal = [0xf9000000, 0xf9080003, 0xfa000000, 0xfa110000,
               0xfb000021, 0xfc000001, 0xfd800000, 0xfe000000, 0xff0000ff]
    for word in illegal:
        try:
            decode(word, receiver=True)
        except AssemblyError:
            continue
        raise AssertionError(f"decoded illegal word {word:08x}")
    for addr in (254, 255):
        instructions = [0] * addr + [0xfb000020] + [0] * (255 - addr)
        assert simulate(instructions, [(0, 0)], entry=addr).fault == 2
    m = simulate([0xff0001ff, 0], [(0, 0)])
    assert m.fault == 2 and m.words == [0xff0001ff, 0]
    m = simulate([0xfb000020, 0], [(0, 0)], entry=0)
    assert m.pc == 2 and m.fault == 2  # Missing successor after a valid literal.

    words, info = program("eth10_rx")
    header = capture_header(words)
    without_image = list(words)
    without_image[header + 1:header + 26] = [0xbadcafe] * 25
    for cancel in ("reset", "stop"):
        m = simulate(without_image, ethernet(ethernet_frame()), cancel=cancel)
        assert m.words == without_image and not m.running and not m.rx

    # Receive at the top of the address space into an invalid SRAM location.
    # Mode SAT covers arbitrary window inputs separately.
    words, _ = program("invented_rx")
    header = capture_header(words)
    boundary = [0] * (252 - header) + words[:header + 1] + [0, 0, 0]
    m = Machine(boundary, receiver=True)
    m.valid.difference_update((253, 254))
    trace = invented()
    for cycle in range(600):
        r = max((edge for edge in trace if edge[0] <= cycle * 25), key=lambda edge: edge[0])[1]
        f = max((edge for edge in trace if edge[0] <= cycle * 25 + 12.5), key=lambda edge: edge[0])[1]
        m.step(r, half_pins=f, start=cycle == 0, start_pc=252 - header)
        if m.done:
            break
    assert m.done and m.pc == 255 and {253, 254} <= m.valid
    assert m.words[253:255] == packed(invented_payload(), msb=True)

    # Stuff-after-equal begins with the declared history; discarded bits do
    # not enter the stored word. A deliberately equal stuff bit terminates.
    source = """RXLINE 1, 0, 0, 1, 410, 0
RXSYNC 0x5a, 8, 1
RXFRAME 0, 2, 5, 0, 8
RXIN 1, 100
.word 0
PUSH
HALT
"""
    words, _ = assemble(source)
    payload = [1] * 5 + [0] * 3
    for inserted in (0, 1):
        level = 0
        cells = []
        for bit in [0, 1, 0, 1, 1, 0, 1, 0] + payload[:5] + [inserted] + payload[5:]:
            level ^= int(not bit)
            cells.append(level)
        m = simulate(words, edges(cells, 125, 0, 1000))
        if inserted:
            assert m.rx[0][1] == 36 and m.x == 5
        else:
            check_frame(m, payload, crc=False)
    disabled_model_bound()
    window_model_bound()
    print("Receiver model scenarios passed")


def sweep(kind, duty, seed_base):
    started = monotonic()
    if kind == "eth":
        entries = ("min", "ping")
        errors = (-200, 0, 200)
        jitters = (0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24)
        nominal = ETH_CELL_NS
    elif kind == "usb":
        entries = ("token", "data", "ack")
        errors = (-15000, 0, 15000)
        jitters = (0, 25, 50, 75, 100, 125, 150)
        nominal = USB_CELL_NS
    else:
        entries = ("nrz",)
        errors = (-20000, 0, 20000)
        jitters = (0, 10, 20, 30, 40, 50, 60)
        nominal = INVENTED_CELL_NS
    print(f"{kind} duty={duty:.0%}, seed base {seed_base}: failures/total per clock error and jitter",
          flush=True)
    failed = {}
    for jitter in jitters:
        for ppm in errors:
            total = len(entries) * 16
            counterexamples = []
            for ei, entry in enumerate(entries):
                for phase in range(16):
                    seed = seed_base + 53 * phase + 1291 * ei
                    params = dict(seed=seed, origin=1100.125 + phase * 25 / 16,
                                  period=nominal * (1 + ppm / 1e6), jitter=jitter)
                    if kind == "eth":
                        frame = ethernet_frame(entry == "ping", seed)
                        m = receive("eth10_rx", ethernet(frame, **params), duty=duty)
                        expected = bits_lsb(frame)
                    elif kind == "usb":
                        m = receive("usb_ls_packet_rx", usb(entry, **params), entry, duty=duty)
                        _, expected = usb_body(entry, seed)
                    else:
                        m = receive("invented_rx", invented(**params), duty=duty)
                        expected = invented_payload(seed)
                    try:
                        check_frame(m, expected, msb=kind == "nrz",
                                    crc=bool(expected))
                    except AssertionError:
                        counterexamples.append((entry, phase, seed, m.x | (m.y << 8),
                                                 m.rx[0][1] if m.rx else None))
            failed[jitter, ppm] = len(counterexamples)
            print(f"{jitter:3} ns {ppm:+6} ppm: {len(counterexamples):2}/{total}",
                  f"first failure {counterexamples[0]}" if counterexamples else "", flush=True)
    clean = None
    for jitter in jitters:
        if any(failed[jitter, ppm] for ppm in errors):
            break
        clean = jitter
    print(f"Clean prefix through {clean} ns. Elapsed {monotonic() - started:.2f} s.", flush=True)


def provenance():
    files = [
        Path(__file__).resolve(), ROOT / "verification/receiver_wire.py",
        ROOT / "verification/receiver_judge.py", ROOT / "src/pl_receiver.v",
        ROOT / "src/pl_engine.v", ROOT / "src/project.v", ROOT / "src/config.json",
        ROOT / "src/pl_store.v", ROOT / "src/pl_ihp_sram.v",
        ROOT / "tools/plreceiver.py", ROOT / "tools/plasm.py", ROOT / "tools/plmodel.py",
        *(ROOT / "programs" / (name + ".plasm")
          for name in ("eth10_rx", "usb_ls_packet_rx", "invented_rx")),
    ]
    print(json.dumps({"python": platform.python_version(), "clock_ns": 25,
                      "sha256": {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
                                 for p in files}}, sort_keys=True), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sweep", choices=("eth", "usb", "nrz"))
    parser.add_argument("--duty", type=float, choices=(0.4, 0.5, 0.6), default=0.5)
    parser.add_argument("--seed-base", type=int, default=230000)
    args = parser.parse_args()
    provenance()
    if args.sweep:
        sweep(args.sweep, args.duty, args.seed_base)
    else:
        scenarios()

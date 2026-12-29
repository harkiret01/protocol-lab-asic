#!/usr/bin/env python3
"""Decode protocol pins and compare cycle-tagged RTL/model observations."""

from __future__ import annotations
import argparse
from bisect import bisect_right
import csv
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from differential import compare_rows
from plasm import assemble, read_hex
from plmodel import Machine

TICK_NS = 25
FIELDS = ("bus", "pins", "oe", "pins_in", "peer_low", "tx_pop", "rx_push",
          "rx_data", "fault", "running", "done")


class ProtocolError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ProtocolError(message)


def between(name, value, lower, upper):
    require(lower <= value <= upper, f"{name}: {value:g} ns outside [{lower:g}, {upper:g}] ns")


@dataclass(frozen=True)
class Case:
    name: str
    program: str
    tx: tuple[int, ...]
    owner: int
    limit: int
    bias: int = 0xFA
    presence: tuple[int, int] = (0, 0)  # ns from reset release, ns low
    slave_byte: int = 0
    mutation: tuple[str, str] | None = None
    reject: str | None = None
    read_zero_ns: int = 15_000  # From the master falling edge.

    @property
    def open_drain(self):
        return int(self.program == "onewire_read_byte")


class OneWirePeer:
    """Digital slave tracking DQ. Times are quantized to core clock edges."""

    def __init__(self, wait_ns, width_ns, byte, read_zero_ns):
        self.wait = wait_ns // TICK_NS
        self.width = width_ns // TICK_NS
        self.byte = byte
        self.read_zero = read_zero_ns // TICK_NS
        self.low = False
        self.change = None
        self.phase = "reset_fall"
        self.write_count = 0
        self.command = 0
        self.sample = None
        self.read_count = 0

    def advance(self, cycle, before, master_dq):
        # Before includes the slave's preceding drive. Releasing its own
        # presence/data pulse must not be interpreted as a new master slot.
        falling = before and not master_dq and not self.low
        rising = not before and master_dq and not self.low
        if self.phase == "reset_fall" and falling:
            self.phase = "reset_release"
        elif self.phase == "reset_release" and rising:
            self.change = cycle + self.wait
            self.phase = "presence"
        elif self.phase == "write":
            if falling:
                self.sample = cycle + 30_000 // TICK_NS
            if cycle == self.sample:
                self.command |= master_dq << self.write_count
                self.write_count += 1
                if self.write_count == 8:
                    self.phase = "read" if self.command == 0x33 else "done"
        elif self.phase == "read" and falling:
            if not (self.byte >> self.read_count & 1):
                self.low = True  # Overlap the master low so DQ never rises mid-slot.
                self.change = cycle + self.read_zero
            self.read_count += 1
            if self.read_count == 8:
                self.phase = "done"
        if cycle == self.change:
            self.low = not self.low
            if self.low:
                self.change = cycle + self.width
            else:
                self.change = None
                if self.phase == "presence":
                    self.phase = "write"


def model_samples(case, words, *, l1=False):
    machine = Machine(words, owner=case.owner, open_drain=case.open_drain, l1=l1)
    machine.tx.extend(case.tx)
    peer = (OneWirePeer(*case.presence, case.slave_byte, case.read_zero_ns)
            if case.presence[0] else None)
    bus = sync1 = sync2 = case.bias
    previous = None
    rows = []
    for cycle in range(case.limit):
        observed = sync2
        sync1, sync2 = bus, sync1
        event = machine.step(observed, start=(cycle == 0))
        master_bus = (machine.pins & machine.oe) | (case.bias & ~machine.oe)
        if peer is not None:
            peer.advance(cycle, bus & 1, master_bus & 1)
        peer_low = int(peer is not None and peer.low)
        bus = master_bus & ~peer_low
        push = event is not None and event.kind == 3
        sample = (bus, machine.pins, machine.oe, observed, peer_low,
                  int(event is not None and event.kind == 4), int(push),
                  event.data if push else 0, machine.fault, int(machine.running), int(machine.done))
        if sample != previous:
            rows.append(dict(zip(FIELDS, sample), cycle=cycle))
            previous = sample
        if not machine.running:
            return rows
    raise RuntimeError(f"model watchdog for {case.name} after {case.limit} clocks")


class Pins:
    def __init__(self, rows):
        self.rows = rows
        self.times = [r["cycle"] * TICK_NS for r in rows]
        self.end = self.times[-1]

    def edges(self, pin, field="bus"):
        before = self.rows[0][field] >> pin & 1
        edges = []
        for time, row in zip(self.times, self.rows):
            level = row[field] >> pin & 1
            if level != before:
                edges.append((time, level))
                before = level
        return edges

    def level(self, pin, time):
        return self.rows[bisect_right(self.times, time) - 1]["bus"] >> pin & 1

    def rx(self):
        return [r["rx_data"] for r in self.rows if r["rx_push"]]


def pulses(edges, name):
    require(edges and len(edges) % 2 == 0 and edges[0][1] == 1, f"{name}: unpaired pulses")
    return [(edges[i][0], edges[i+1][0]) for i in range(0, len(edges), 2)]


def onewire(case, pins):
    master = pulses(pins.edges(0, "oe"), "1-Wire master")
    require(all(not (r["oe"] & r["pins"] & 1) for r in pins.rows), "1-Wire actively drove high")
    reset_start, reset_end = master[0]
    between("1-Wire reset low", reset_end-reset_start, 480_000, 960_000)
    dq_low = pulses([(t, 1-level) for t, level in pins.edges(0)], "1-Wire DQ")
    require(len(dq_low) >= 2, "1-Wire presence missing")
    presence_start, presence_end = dq_low[1]
    between("1-Wire presence wait", presence_start-reset_end, 15_000, 60_000)
    between("1-Wire presence low", presence_end-presence_start, 60_000, 240_000)
    require(len(master) == 17, "1-Wire expected reset and 16 slots")
    between("1-Wire reset recovery", master[1][0]-reset_end, 480_000, float("inf"))
    require(dq_low[0] == master[0], "1-Wire reset disagrees with DQ")
    starts = [begin for begin, _ in master]
    slot_pulses = [[] for _ in range(16)]
    for begin, end in dq_low[2:]:
        slot = bisect_right(starts, begin) - 2
        require(slot >= 0, "1-Wire unexpected DQ pulse before the first slot")
        slot_pulses[slot].append((begin, end))
    written = []
    read = []
    for slot, (begin, release) in enumerate(master[1:]):
        next_begin = starts[slot+2] if slot < 15 else pins.end
        between("1-Wire slot with recovery", next_begin-begin, 61_000, 121_000)
        observed = slot_pulses[slot]
        require(observed and observed[0][0] == begin, f"1-Wire slot {slot} missing DQ falling edge")
        require(observed[-1][1] <= next_begin-1_000, "1-Wire recovery shorter than 1 us")
        width = release-begin
        if slot < 8:
            require(observed == [(begin, release)], "1-Wire unexpected peer drive during write")
            bit = pins.level(0, begin+30_000)
            lower, upper = (1_000, 15_000) if bit else (60_000, 120_000)
            between(f"1-Wire write-{bit} low", width, lower, upper)
            written.append(bit)
        else:
            between("1-Wire read initiation low", width, 1_000, 15_000)
            require(len(observed) <= 2 and observed[-1][1] <= begin+120_000,
                    "1-Wire extra or overlong read pulse")
            read.append(pins.level(0, begin+14_000))
    written_byte = pack(written, lsb=True)
    read_byte = pack(read, lsb=True)
    require(written_byte == case.tx[0], f"1-Wire written byte {written_byte:#04x}")
    require(read_byte == case.slave_byte, f"1-Wire data on DQ {read_byte:#04x}")
    require(pins.rx() == [read_byte, 0], "1-Wire RX FIFO disagrees with DQ")
    return {"written": written_byte, "read": read_byte, "reset_low_ns": reset_end-reset_start,
            "reset_recovery_ns": master[1][0]-reset_end,
            "slot_intervals_ns": sorted({b[0]-a[0] for a, b in zip(master[1:], master[2:])}),
            "write_low_ns": sorted({end-begin for begin, end in master[1:9]}),
            "read_low_ns": sorted({end-begin for begin, end in master[9:]}),
            "presence_wait_ns": presence_start-reset_end, "presence_low_ns": presence_end-presence_start}


def pack(bits, *, lsb=False):
    ordered = bits if lsb else reversed(bits)
    return sum(bit << index for index, bit in enumerate(ordered))


def ws2812(case, pins):
    cells = pulses(pins.edges(0), "WS2812B DIN")
    require(len(cells) == 24*2, "WS2812B expected two complete GRB pixels")
    require(cells[0][0] > 50_000 and pins.end-cells[-1][1] > 50_000, "WS2812B latch low too short")
    bits = []
    highs, lows, periods = set(), set(), set()
    for i, (rise, fall) in enumerate(cells):
        high = fall-rise
        if 250 <= high <= 550:
            bit = 0
        elif 650 <= high <= 950:
            bit = 1
        else:
            raise ProtocolError(f"WS2812B high pulse: {high} ns for cell {i}")
        highs.add((bit, high))
        bits.append(bit)
        if i+1 < len(cells):
            next_rise = cells[i+1][0]
            nominal_low = 450 if bit else 850
            between("WS2812B low pulse", next_rise-fall, nominal_low-150, nominal_low+150)
            between("WS2812B cell", next_rise-rise, 1100, 1400)
            lows.add((bit, next_rise-fall))
            periods.add(next_rise-rise)
    decoded = [pack(bits[i:i+8]) for i in range(0, len(bits), 8)]
    require(decoded == list(case.tx), f"WS2812B decoded GRB bytes {decoded}")
    return {"decoded": decoded, "high_ns_by_bit": sorted(highs), "low_ns_by_bit": sorted(lows),
            "period_ns": sorted(periods), "latch_ns": pins.end-cells[-1][1]}


def nec(case, pins):
    marks = pulses(pins.edges(0), "NEC envelope")
    carrier = pulses(pins.edges(2), "NEC carrier")
    require(len(marks) == 34, "NEC expected leader, 32 bits and stop mark")

    def nominal(label, value, center):
        # AN-CM-418 gives nominal times. Use +/-5% acceptance for this bench.
        between(label, value, center*0.95, center*1.05)

    nominal("NEC leader mark", marks[0][1]-marks[0][0], 9_000_000)
    nominal("NEC leader space", marks[1][0]-marks[0][1], 4_500_000)
    bits, spaces, mark_widths = [], set(), set()
    carrier_index = 0
    carrier_periods, carrier_highs = set(), set()
    for i, (begin, end) in enumerate(marks):
        if i:
            nominal("NEC data/stop mark", end-begin, 562_500)
            mark_widths.add(end-begin)
        if 1 <= i <= 32:
            space = marks[i+1][0]-end
            bit = int(space > 1_125_000)
            nominal(f"NEC bit-{bit} space", space, 1_687_500 if bit else 562_500)
            spaces.add((bit, space))
            bits.append(bit)
        burst = []
        while carrier_index < len(carrier) and carrier[carrier_index][0] < end:
            rise, fall = carrier[carrier_index]
            require(begin <= rise < fall <= end, "NEC carrier outside mark")
            nominal("NEC carrier high", fall-rise, 1e9/38_000/3)
            carrier_highs.add(fall-rise)
            burst.append((rise, fall))
            carrier_index += 1
        require(burst and burst[0][0] == begin and end-burst[-1][1] < 1e9/38_000,
                "NEC carrier does not span mark")
        for a, b in zip(burst, burst[1:]):
            nominal("NEC carrier period", b[0]-a[0], 1e9/38_000)
            carrier_periods.add(b[0]-a[0])
    require(carrier_index == len(carrier), "NEC carrier after stop mark")
    address, inverse_address, command, inverse_command = (
        pack(bits[i:i+8], lsb=True) for i in range(0, 32, 8))
    require(address ^ inverse_address == command ^ inverse_command == 255, "NEC inverse byte mismatch")
    require((address, command) == case.tx, f"NEC decoded address/command {address:#04x}/{command:#04x}")
    return {"address": address, "command": command, "leader_mark_ns": marks[0][1]-marks[0][0],
            "leader_space_ns": marks[1][0]-marks[0][1], "mark_ns": sorted(mark_widths),
            "space_ns_by_bit": sorted(spaces), "carrier_period_ns": sorted(carrier_periods),
            "carrier_high_ns": sorted(carrier_highs), "carrier_pulses": len(carrier)}


def manchester(case, pins):
    edges = pins.edges(0)
    require(edges and edges[0][1], "Manchester missing rising edge at start")
    start = edges[0][0]
    half = 500  # demo rate: 1 Mbit/s, with zero full-clock skew allowed
    end = start + 18*half
    require(pins.end >= end+1000, "Manchester missing driven idle after frame")
    for time, _ in edges:
        require((time-start) % half == 0 and time <= end,
                f"Manchester off-grid transition: {time-start} ns after frame start")
    bits = []
    for i in range(9):
        begin = start + i*2*half
        first = pins.level(0, begin+half//2)
        second = pins.level(0, begin+half+half//2)
        require(first != second, f"Manchester missing midpoint transition in cell {i}")
        bits.append(second)
    require(bits[0] == 0 and pins.level(0, end) == 0, "Manchester frame delimiter or idle polarity")
    value = pack(bits[1:])
    require(value == case.tx[0], f"Manchester decoded byte {value:#04x}")
    return {"decoded": value, "half_cell_ns": half, "frame_ns": end-start}


MONITORS = {"onewire_read_byte": onewire, "ws2812b_tx": ws2812, "nec_tx": nec,
            "manchester_tx": manchester}


def cases():
    wire = Case("onewire", "onewire_read_byte", (0x33,), 3, 90_000, 255,
                (30_000, 120_000), 0x28)
    ws = Case("ws2812b", "ws2812b_tx", (0x96, 0x69, 0, 0xff, 0x81, 0x42), 3, 30_000)
    ir = Case("nec", "nec_tx", (0x27, 0x92), 7, 2_800_000)
    man = Case("manchester", "manchester_tx", (0x96,), 3, 1000)
    yield wire
    yield replace(wire, name="onewire_max_read_zero", read_zero_ns=60_000)
    yield replace(wire, name="onewire_min_presence", presence=(15_000, 60_000), slave_byte=0xa5)
    yield replace(wire, name="onewire_max_presence", presence=(60_000, 240_000), slave_byte=0x5a)
    yield replace(wire, name="onewire_no_presence", presence=(0, 0), reject="1-Wire presence missing")
    yield replace(wire, name="onewire_late_read", mutation=("WAIT_AT 480", "WAIT_AT 640"),
                  reject="1-Wire RX FIFO disagrees with DQ")
    yield ws
    yield replace(ws, name="ws2812b_bad_high", mutation=("DELAY 10", "DELAY 18"),
                  reject="WS2812B high pulse")
    yield ir
    yield replace(ir, name="nec_bad_leader_space", mutation=("DELAY 179988", "DELAY 159988"),
                  reject="NEC leader space")
    yield man
    yield replace(man, name="manchester_inverse", tx=(0x69,))
    yield replace(man, name="manchester_bad_midpoint", mutation=("WAIT_AT 22", "WAIT_AT 26"),
                  reject="Manchester off-grid transition")


def program_words(case):
    source = ROOT / "programs" / f"{case.program}.plasm"
    text = source.read_text()
    words = assemble(text)[0]
    hex_words = read_hex(source.with_suffix(".hex"))
    meta = json.loads(source.with_suffix(".json").read_text())
    if words + [0]*(256-len(words)) != hex_words or meta["words"] != len(words):
        raise RuntimeError(f"stale generated artifacts for {case.program}")
    if case.mutation:
        old, new = case.mutation
        if old not in text:
            raise RuntimeError(f"missing mutation target: {old}")
        words = assemble(text.replace(old, new, 1))[0]
    return words


def check(case, rows):
    pins = Pins(rows)
    require(rows[-1]["done"] and not rows[-1]["fault"] and not rows[-1]["oe"],
            "engine failed to halt normally and release outputs")
    require(sum(r["tx_pop"] for r in rows) == len(case.tx), "unexpected TX FIFO consumption")
    try:
        measurements = MONITORS[case.program](case, pins)
    except ProtocolError as exc:
        if not case.reject or not str(exc).startswith(case.reject):
            raise
        if case.reject == "1-Wire presence missing":
            require(pins.rx() == [1], "1-Wire missing presence did not return status 1")
        return {"rejected": str(exc)}
    require(case.reject is None, f"checker accepted intentional defect {case.name}")
    return measurements


def rtl_samples(case, words, output, vvp, executable):
    program = output / f"{case.name}.hex"
    tx = output / f"{case.name}-tx.hex"
    trace = output / f"{case.name}.csv"
    program.write_text("".join(f"{w:08x}\n" for w in words+[0]*(256-len(words))))
    tx.write_text("".join(f"{byte:02x}\n" for byte in (*case.tx, *([0]*(8-len(case.tx))))))
    argv = [vvp, str(executable), f"+PROGRAM={program}", f"+TX={tx}", f"+TRACE={trace}",
            f"+LIMIT={case.limit}", f"+OWNER={case.owner}", f"+OD={case.open_drain}",
            f"+BIAS={case.bias}", f"+TX_COUNT={len(case.tx)}",
            f"+PRESENCE_WAIT={case.presence[0]}", f"+PRESENCE_WIDTH={case.presence[1]}",
            f"+SLAVE_BYTE={case.slave_byte}", f"+READ_ZERO_NS={case.read_zero_ns}"]
    run = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=100)
    if run.returncode or "PASS tb_firmware_protocols" not in run.stdout:
        raise RuntimeError(f"{case.name}: {run.stdout}{run.stderr}")
    with trace.open() as handle:
        return [{k: int(v) for k, v in row.items()} for row in csv.DictReader(handle)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build" / "firmware-protocols")
    parser.add_argument("--rtl", type=Path, help="compiled tb_firmware_protocols, otherwise model only")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--case")
    args = parser.parse_args()
    args.build_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for case in cases():
        if args.case and case.name != args.case:
            continue
        words = program_words(case)
        expected = model_samples(case, words)
        result = {"case": case.name, "program": case.program, "words": len(words),
                  "word_sha256": sha256(b"".join(w.to_bytes(4, "big") for w in words)).hexdigest(),
                  "model": check(case, expected), "model_cycles": expected[-1]["cycle"]+1}
        if args.rtl:
            actual = rtl_samples(case, words, args.build_dir, args.vvp, args.rtl)
            result["rtl"] = check(case, actual)
            mismatches = compare_rows(actual, expected)
            if mismatches:
                raise ProtocolError(f"{case.name} RTL/model differences: {mismatches}")
            result["cycles_compared"] = actual[-1]["cycle"]+1
        results.append(result)
        print(f"PASS {case.name}: {result.get('rtl', result['model'])}", flush=True)
    if not results:
        parser.error("no matching protocol case")
    sources = ["verification/firmware_protocols.py", "verification/tb_firmware_protocols.sv",
               "tools/differential.py", "tools/plasm.py", "tools/plmodel.py", "src/pl_engine.v"]
    report = {"cases": results, "python": sys.version.split()[0],
              "sources_sha256": {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in sources},
              "evidence": "40 MHz digital RTL and cycle-by-cycle model comparison" if args.rtl else
                          "40 MHz digital ISA model"}
    (args.build_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    if args.rtl:
        print("PASS tb_firmware_protocols")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

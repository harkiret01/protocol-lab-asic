#!/usr/bin/env python3
"""Check the I2C device program on a shared open-drain bus in the cycle model.

An engine runs programs/i2c_device.plasm. The controller is either the
existing i2c_write/i2c_read firmware on the other engine or a randomized
external controller. A monitor that knows neither decodes the wires and checks
fast-mode timing. This is model evidence, not RTL, pad or electrical evidence.
"""
import argparse
from collections import Counter, deque
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from plasm import assemble
from plmodel import Machine

DEVICE = (ROOT / "programs/i2c_device.plasm").read_text()
# NXP UM10204 fast-mode limits in 25 ns clocks. Minimums round up, maximums down.
LOW, HIGH, SETUP, VALID, START_HOLD, START_SETUP, STOP_SETUP, FREE = 52, 24, 4, 36, 24, 24, 24, 52


class Failure(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Failure(message)


class Monitor:
    """Decode START, STOP and nine-bit frames from wire levels alone."""

    def __init__(self):
        self.scl = self.sda = 1
        self.fall = self.rise = self.sda_at = self.start_at = self.stop_at = -10**9
        self.bits, self.frames, self.active, self.worst_valid = [], [], False, 0

    def step(self, t, scl, sda, device_low):
        scl_edge, sda_edge = scl != self.scl, sda != self.sda
        if sda_edge and self.scl and scl:
            if sda:
                require(self.active, "STOP without START")
                require(t - self.rise >= STOP_SETUP, "STOP setup")
                require(len(self.bits) <= 1, "STOP inside a byte")
                self.frames.append("P")
                self.active, self.stop_at = False, t
            else:
                require(self.active or t - self.stop_at >= FREE, "bus free time")
                require(not self.active or t - self.rise >= START_SETUP, "repeated START setup")
                require(len(self.bits) <= 1, "START inside a byte")
                self.frames.append("S")
                self.active, self.start_at = True, t
            self.bits = []
        if scl_edge and scl:
            require(t - self.fall >= LOW, "SCL low time")
            require(t - self.sda_at >= SETUP and not sda_edge, "SDA setup")
            self.rise = t
            self.bits.append((sda, device_low))
            if len(self.bits) == 9:
                value = sum(bit << (7 - i) for i, (bit, _) in enumerate(self.bits[:8]))
                self.frames.append((value, "A" if not sda else "N"))
                self.bits = []
        elif scl_edge:
            require(t - self.rise >= HIGH or not self.active, "SCL high time")
            require(t - self.start_at >= START_HOLD, "START hold")
            self.fall = t
        if sda_edge:
            self.sda_at = t
        self.scl, self.sda = scl, sda


class Firmware:
    """Run an unchanged controller program on the other engine."""

    def __init__(self, name, tx, delay, *, l1=False, source=None):
        meta = json.loads((ROOT / f"programs/{name}.json").read_text())
        if source is None:
            source = (ROOT / f"programs/{name}.plasm").read_text()
        words, _ = assemble(source, aw=8)
        self.machine = Machine(words, owner=meta["owner"], open_drain=meta["open_drain"], l1=l1)
        self.machine.tx.extend(tx)
        self.delay, self.done = delay, False

    def step(self, t, scl, sda):
        self.machine.step(0xF8 | scl | sda << 1 | sda << 2, start=t == self.delay)
        require(not self.machine.pins & 3, "controller drove a line high")
        self.done = t > self.delay and not self.machine.running
        return self.machine.oe & 1, self.machine.oe >> 1 & 1

    @property
    def result(self):
        require(not self.machine.fault, f"controller fault {self.machine.fault}")
        return [value for _, value in self.machine.rx]


class External:
    """Drive random legal timing from a list of (operation, argument)."""

    def __init__(self, script, rng):
        self.rng, self.result, self.done = rng, [], False
        self.low = [0, 0]
        self.run = self.play(script)
        self.wait = 60

    def step(self, t, scl, sda):
        self.scl, self.sda = scl, sda
        self.wait -= 1
        if self.wait <= 0 and not self.done:
            try:
                self.wait = next(self.run)
            except StopIteration:
                self.done = True
        return tuple(self.low)

    def rise(self):
        self.low[0] = 0
        while not self.scl:
            yield 1

    def bit(self, value):
        # SCL is low here. Hold time may be zero, so SDA can move with SCL.
        hold = self.rng.choice((0, 0, 1, 2, 12))
        if hold:
            yield hold
        self.low[1] = 1 - value
        yield LOW + 14 + self.rng.choice((0, 1, 2, 3, 40, 300))
        yield from self.rise()
        yield HIGH + self.rng.choice((0, 1, 2, 3, 50, 400))
        self.sample = self.sda
        self.low[0] = 1

    def play(self, script):
        for op, arg in script:
            if op == "start":
                if self.low[0]:
                    yield from self.release_high()
                yield START_SETUP + 14
                self.low[1] = 1
                yield START_HOLD + self.rng.randrange(20)
                self.low[0] = 1
            elif op == "stop":
                self.low[1] = 1
                yield LOW + 14
                yield from self.rise()
                yield STOP_SETUP + self.rng.randrange(20)
                self.low[1] = 0
                yield FREE + 14 + self.rng.choice((0, 1, 2, 3, 900))
            elif op == "send":
                for shift in range(7, -1, -1):
                    yield from self.bit(arg >> shift & 1)
                yield from self.bit(1)
                self.result.append("N" if self.sample else "A")
            elif op == "bits":
                for value in arg:
                    yield from self.bit(value)
            elif op == "read":
                value = 0
                for _ in range(8):
                    yield from self.bit(1)
                    value = value << 1 | self.sample
                yield from self.bit(arg)
                self.result.append(value)
        yield 80

    def release_high(self):
        self.low[1] = 0
        yield LOW + 14
        yield from self.rise()


class Bus:
    """Two-flop synchronizers, optional pin skew, and slow open-drain rises."""

    def __init__(self, source=DEVICE, *, rise=0, skew=None, l1=False):
        words, _ = assemble(source, aw=8)
        self.device = Machine(words, owner=4, open_drain=4, l1=l1)
        self.monitor, self.t = Monitor(), 0
        self.rise, self.skew = rise, skew
        self.released = [-100, -100]
        self.history = deque([(1, 1)] * 5, maxlen=5)
        self.low = [0, 0, 0]
        self.latency = 0

    def run(self, controller, limit=400_000):
        begin = self.t
        while not controller.done:
            require(self.t - begin < limit, "transaction did not finish")
            # A pad level reaches the engine three edges after the output edge.
            seen = self.history[-3]
            device_seen = list(seen)
            if self.skew:
                device_seen = [self.history[-3 - self.skew.randrange(2)][i] for i in (0, 1)]
            c_scl, c_sda = controller.step(self.t - begin, *seen)
            self.device.step(0xF8 | device_seen[0] | device_seen[1] << 1 | device_seen[1] << 2,
                             start=self.t == 0)
            require(not self.device.fault and (self.t == 0 or self.device.running), "device stopped")
            require(not self.device.pins, "device drove SDA high")
            d_sda = self.device.oe >> 2 & 1
            wires = []
            for i, low in enumerate((c_scl, c_sda or d_sda)):
                if low:
                    self.released[i] = self.t
                wires.append(int(self.t - self.released[i] > self.rise))
            if d_sda != self.low[2]:
                self.latency = max(self.latency, self.t - self.monitor.fall)
                require(self.t - self.monitor.fall + self.rise <= VALID, "device data valid time")
            self.low[2] = d_sda
            self.monitor.step(self.t, *wires, d_sda)
            self.history.append(tuple(wires))
            self.t += 1
        return controller.result


def firmware_write(bus, value, delay=80, *, l1=False):
    return bus.run(Firmware("i2c_write_400k", [0xA0, 0x10, value], delay, l1=l1))


def firmware_read(bus, delay=80, *, l1=False):
    return bus.run(Firmware("i2c_read_400k", [0xA0, 0x10, 0xA1], delay, l1=l1))


def expect(actual, wanted, message):
    require(actual == wanted, f"{message}: expected {wanted}, got {actual}")


def check_firmware(source=DEVICE, values=(0x00, 0xFF, 0x3C, 0xA5, 0x01, 0x80), *, device_l1=False, controller_l1=False):
    latency = 0
    for index, value in enumerate(values):
        bus = Bus(source, rise=(0, 4, 11)[index % 3], l1=device_l1)
        expect(firmware_read(bus, 80 + index, l1=controller_l1), [0, 0], "power-on read")
        expect(firmware_write(bus, value, l1=controller_l1), [0], "write status")
        for _ in range(2):
            expect(firmware_read(bus, l1=controller_l1), [value, 0], "readback")
        frame = [(0xA0, "A"), (0x10, "A")]
        expect(bus.monitor.frames[-14:],
               2 * ["S", *frame, "S", (0xA1, "A"), (value, "N"), "P"], "wire frames")
        latency = max(latency, bus.latency)
    return latency


def check_external(source=DEVICE, seeds=range(12), *, l1=False):
    for seed in seeds:
        rng = random.Random(seed)
        bus = Bus(source, rise=rng.choice((0, 5, 11)), skew=rng if seed % 2 else None, l1=l1)

        def go(*script):
            return bus.run(External(script, rng))

        value, other = rng.randrange(256), rng.randrange(256)
        begin, end = ("start", 0), ("stop", 0)
        pointer = (begin, ("send", 0xA0), ("send", 0x10))
        expect(go(*pointer, ("send", value), end), ["A"] * 3, "write")
        expect(go(begin, ("send", 0xA1), ("read", 0), ("read", 0), ("read", 1), end),
               ["A", value, value, value], "repeated read")
        wrong = rng.choice([a for a in range(256) if a >> 1 != 0x50])
        expect(go(begin, ("send", wrong), ("send", 0x10), ("send", other), end), ["N"] * 3, "other address")
        expect(go(begin, ("send", 0xA0), ("send", 0x11), ("send", other), end), ["A", "N", "N"], "other register")
        expect(go(*pointer, end), ["A", "A"], "pointer only")
        expect(go(*pointer, begin, ("send", 0xA1), ("read", 1), end), ["A", "A", "A", value], "values kept")


def check_aborts(source=DEVICE, seeds=range(2), *, l1=False):
    """Cut a write short after every bit, then require the old value."""
    for seed in seeds:
        rng = random.Random(1000 + seed)
        for count in range(8):
            for ending in ("stop", "start"):
                bus = Bus(source, rise=rng.choice((0, 11)), l1=l1)
                # Cut transfers are illegal framing for a normal controller.
                bus.monitor.step = lambda t, scl, sda, low, m=bus.monitor: track_fall(m, t, scl)
                bits = [rng.randrange(2) for _ in range(count)]
                script = [("start", 0), ("send", 0xA0), ("send", 0x10), ("send", 0x5A), ("stop", 0),
                          ("start", 0), ("send", 0xA0), ("send", 0x10), ("bits", bits)]
                script += [("stop", 0), ("start", 0)] if ending == "stop" else [("start", 0)]
                script += [("send", 0xA1), ("read", 1), ("stop", 0)]
                expect(bus.run(External(script, rng)), ["A"] * 6 + [0x5A],
                       f"abort by {ending} after {count} bits")


def track_fall(monitor, t, scl):
    if monitor.scl and not scl:
        monitor.fall = t
    monitor.scl = scl


def replace(old, new, nth=0):
    parts = DEVICE.split(old)
    if len(parts) < nth + 2:
        raise SystemExit(f"mutation text not found: {old!r}")
    return old.join(parts[:nth + 1]) + new + old.join(parts[nth + 1:])


MUTANTS = {
    "no_restore_after_read": lambda: replace("MOV OSR, ISR\n", "", 1),
    "write_not_stored": lambda: replace("MOV OSR, ISR\n", "", 0),
    "answers_wrong_address": lambda: replace("XOR ISR, 0xa0", "XOR ISR, 0xa2"),
    "accepts_any_register": lambda: replace("JMP NONZERO, idle\n", ""),
    "holds_sda_after_ack": lambda: replace("PINS 4, 4, 4\n", "", 0),
    "sda_released_early": lambda: replace("JMP PINHIGH, SCL, write_ack_low\n", ""),
    "sends_lsb_first": lambda: replace("OUT MSB", "OUT LSB"),
    "ignores_stop_in_data": lambda: replace("JMP PINLOW, SCL, data_next\nJMP idle", "JMP PINLOW, SCL, data_next\nJMP data_next"),
    "ignores_start_in_data": lambda: replace("JMP PINLOW, SCL, data_next\nJMP start", "JMP PINLOW, SCL, data_next\nJMP data_next"),
    "ignores_reply_ack": lambda: replace("JMP PINHIGH, SDA, idle", "JMP idle"),
    "late_ack": lambda: replace("PINS 4, 0, 4\n", "DELAY 40\nPINS 4, 0, 4\n", 0),
}


def killed(source):
    for check in (check_firmware, check_external, check_aborts):
        try:
            check(source)
        except Failure as failure:
            return f"{check.__name__}: {failure}"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    latency = check_firmware()
    print("PASS existing I2C controller programs against the device")
    check_external()
    print("PASS randomized external controller, wrong address, wrong register, repeated reads")
    check_aborts()
    print("PASS writes cut short by STOP or START after every bit")
    kills = {name: killed(make()) for name, make in MUTANTS.items()}
    for name, reason in kills.items():
        print(f"{'KILLED' if reason else 'SURVIVED'} {name}: {reason}")
    ok = all(kills.values())
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"evidence_level": "Python cycle model", "status": "PASS" if ok else "FAIL",
            "max_device_sda_latency_clocks": latency, "mutants": kills}, indent=2) + "\n")
    print(f"Device drives SDA at most {latency} clocks after SCL falls with firmware controllers (limit {VALID})")
    print("PASS i2c_device" if ok else "FAIL i2c_device")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

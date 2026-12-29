#!/usr/bin/env python3
"""Run the proposal-only model and pin-level falsification tests."""
from bisect import bisect_right
from dataclasses import astuple
from pathlib import Path
import sys
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
sys.path.extend(str(ROOT / path) for path in ("tools", "verification"))

import firmware_protocols as firmware
import plasm
import test_toolchain
from pin_checks import Rejected, ethernet, require, usb, usb_handshake
from plasm_next import AssemblyError, assemble, decode, disassemble
from plmodel import Machine as Baseline
from plmodel_next import Machine
from receive import MiiReceiver, UsbTokenReceiver
from tx_programs import ethernet_program, host_in_token, mii_frame, usb_nak_program, usb_program


def waveform(program, *, usb_bias=0, limit=1_400_000):
    words = assemble(program)[0]
    model = Machine(words, owner=3, extensions=True)
    model.step(start=True)
    edges = [(0, usb_bias, 0)]
    while model.running and model.cycle < limit:
        at = model.cycle
        model.step()
        oe = model.oe
        bus = (model.pins & oe) | (usb_bias & ~oe)
        if (bus, oe) != edges[-1][1:]:
            edges.append((at * 25, bus, oe))
    require(model.done and not model.fault, f"model did not HALT cleanly: {model.fault}")
    return len(words), edges


def must_reject(name, check, trace, expected):
    try:
        check(trace)
    except Rejected as error:
        require(str(error) == expected, f"{name}: wrong rejection: {error}")
        print(f"REJECT {name} | {error}")
    else:
        raise AssertionError(f"{name}: defective waveform passed")


def check_symbols():
    code = "SYMCFG 1, 3, 1, 3\nSYMDIV 1\nSYMOUT 17\n.word 0x55555555\n.word 0x00000001\nHALT"
    words = assemble(code)[0]
    for word in words[:3]:
        require(assemble(disassemble(word))[0] == [word], "new opcode round trip")
    for word in (0xf3010201, 0xf7000000, 0xf7010001, 0xf8000000, 0xf8001001, 0xf9000000):
        try:
            decode(word)
        except AssemblyError:
            continue
        raise AssertionError(f"invalid new encoding accepted: {word:08x}")
    machine = Machine(words, owner=3, extensions=True)
    machine.run()
    drive = [event for event in machine.events if event.kind == 1]
    require([event.cycle for event in drive] == list(range(8, 25)), "word refill slipped")
    require(all(event.pins == 1 and event.oe == 3 for event in drive), "symbol unpacking")
    require(machine.done and machine.cycle == 28, "bad resume PC or cadence")
    wrapping = Machine(words, owner=3, extensions=True, time_base=(1 << 24) - 10)
    wrapping.run()
    require([(e.cycle, e.pins, e.oe) for e in wrapping.events] ==
            [(e.cycle, e.pins, e.oe) for e in machine.events], "time wrap changed output")

    for fault, kwargs in ((2, {"valid": {0, 1, 2, 3, 5}}), (3, {"owner": 1})):
        machine = Machine(words, extensions=True, **kwargs)
        machine.run()
        require(machine.fault == fault and machine.oe == 0, "bad fault or failure to release")
    for control in ("start", "stop", "reset"):
        machine = Machine(words, extensions=True)
        machine.step(start=True)
        while not machine.oe:
            machine.step()
        machine.step(**{control: True})
        require(not machine.running and machine.oe == 0 and machine.stream is None, "abort left drive active")
    print("PASS symbol ISA encoding, one-clock output/refill, wrap, faults and aborts")


def check_usb_ack():
    words = assemble(Path(__file__).with_name("usb_ack_rx.plasm").read_text())[0]

    def receive(period, phase, defect=None):
        # Generate host NRZI from the handshake fields rather than the
        # accepting firmware's branch sequence. Resolve J during idle.
        state = 2
        host = []
        for byte in (0x80, 0xda if defect == "PID" else 0xd2):
            for bit in range(8):
                if not byte & (1 << bit):
                    state ^= 3
                host.append(state)
        host += [0] if defect == "EOP" else [0, 0]
        sync = [2, 2]

        def pins(model):
            index = (model.cycle * 25 - 1000 - phase) // period
            sync.append(host[index] if 0 <= index < len(host) else 2)
            return sync.pop(0)

        model = Machine(words, owner=0)
        model.run(pins=pins, max_cycles=1000)
        require(model.done and not model.fault and not model.oe and len(model.rx) == 1,
                "USB ACK recognizer did not report a result")
        return model.rx[0][1]

    count = 0
    for period in (665, 667, 668):
        for phase in range(25):
            require(receive(period, phase) == 0, "USB ACK recognizer rejected nominal host")
            count += 1
    print(f"PASS USB ACK RX fixture | {len(words)} legacy words | {count} phase/rate cases")
    for defect in ("PID", "EOP"):
        require(receive(667, 12, defect) == 1, f"USB ACK recognizer accepted bad {defect}")
        print(f"REJECT USB ACK RX {defect} | firmware status 1")


def receive_uart(model, data, pin=0):
    cell = (model.cycle - 50) // 347
    frame, bit = divmod(cell, 10)
    value = 1 if not 0 <= frame < len(data) or bit == 9 else (
        0 if bit == 0 else (data[frame] >> (bit-1)) & 1)
    return 255 ^ ((1 ^ value) << pin)


def heldout_peer(model, value):
    bit, tick = divmod(model.cycle - 50, 128)
    if 0 <= bit < 8 and tick < (80 if value & (128 >> bit) else 40):
        return 255
    return 254


class ClockedPeer:
    """Minimal SPI MISO or open-drain I2C ACK/data fixture for compatibility."""
    def __init__(self, mode=None, read=False):
        self.mode = mode
        self.read = read
        self.previous_clock = 1
        self.index = 0
        self.sync = [255, 255]

    def __call__(self, model):
        bus = (model.pins & model.oe) | (255 & ~model.oe)
        clock = bus & 1
        if self.mode is None:
            if clock and not self.previous_clock:
                self.index += 1
            slot = self.index - int(bool(clock))
            if slot in (8, 17, 27) and self.read or slot in (8, 17, 26) and not self.read:
                bus &= ~2
            if self.read and 28 <= slot <= 35 and not (0x5a & (128 >> (slot - 28))):
                bus &= ~2
        else:
            if bus & 8:
                self.index = -(self.mode & 1)
            elif clock == (self.mode >> 1) ^ (self.mode & 1) and clock != self.previous_clock:
                self.index += 1
            if not 0x3c & (128 >> max(0, min(7, self.index))):
                bus &= ~4
        self.previous_clock = clock
        self.sync.append(bus)
        return self.sync.pop(0)


def recording(model_class, executions):
    class Model(model_class):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.trace = []
            executions.append(self)

        def step(self, *args, **kwargs):
            result = super().step(*args, **kwargs)
            sample = (self.pins, self.oe, tuple(self.tx), tuple(self.rx),
                      self.running, self.done, self.fault,
                      astuple(result) if result is not None else None)
            if not self.trace or self.trace[-1][1] != sample:
                self.trace.append((self.cycle, sample))
            return result

    return Model


def legacy():
    old_runs, new_runs = [], []
    old_recorded = recording(Baseline, old_runs)
    new_recorded = recording(Machine, new_runs)
    for model_class in (old_recorded, new_recorded):
        test_toolchain.Machine = model_class
        result = unittest.TestResult()
        try:
            unittest.defaultTestLoader.loadTestsFromModule(test_toolchain).run(result)
        finally:
            test_toolchain.Machine = Baseline
        if not result.wasSuccessful():
            raise AssertionError(result.failures + result.errors)
    print(f"PASS toolchain suite on both models | {result.testsRun} tests each")

    cases = list(firmware.cases())
    extension_programs = {case.program for case in cases}
    for case in cases:
        words = firmware.program_words(case)
        firmware.Machine = old_recorded
        original = firmware.model_samples(case, words)
        firmware.Machine = new_recorded
        try:
            candidate = firmware.model_samples(case, words)
        finally:
            firmware.Machine = Baseline
        require(original == candidate, f"{case.name}: old and new traces differ")
        firmware.check(case, candidate)
    print(f"PASS firmware pin monitors and exact legacy trace comparison | {len(cases)} cases")

    sources = sorted((ROOT / "programs").rglob("*.plasm"))
    names = []
    for source in sources:
        name = source.stem
        words = assemble(source.read_text())[0]
        require(words == plasm.assemble(source.read_text())[0], f"{name}: encoding changed")
        if name in extension_programs:
            names.append(name)
            continue
        if any(0xf3 <= word >> 24 <= 0xf8 for word in words):
            # Core D programs need the opt-in shifter; this sweep runs the legacy model.
            print(f"SKIP {name}: uses Core D symbol opcodes, checked against RTL by verification/symbol_pin_checks.py")
            continue
        is_spi = name.startswith("spi_")
        is_i2c = name.startswith("i2c_")
        tx = [0xa6] if is_spi else [0xa0, 0x10, 0xa1 if "read" in name else 0xa5] if is_i2c else []
        if name == "uart_tx":
            tx = [0x96]

        def run(model_class):
            owner = 11 if is_spi else 3 if is_i2c else 1 if name == "uart_tx" else 2
            model = model_class(words, owner=owner, open_drain=3 if is_i2c else 0)
            pins, expected, service = None, [], name == "uart_echo_service"
            if is_spi:
                pins, expected = ClockedPeer(mode=int(name[-1])), [0x3c]
            elif is_i2c:
                pins = ClockedPeer(read="read" in name)
                expected = [0x5a, 0] if "read" in name else [0]
            elif name == "pulse_uart_heldout":
                pins, expected = lambda machine: heldout_peer(machine, 0x96), []
            elif name != "uart_tx":
                data = [0x42, 0x96] if name == "uart_addressed" else [0x96]
                pins = lambda machine: receive_uart(machine, data)
                expected = [] if service else [0x96 ^ (0xa5 if name in ("uart_transform", "uart_addressed") else 0), 0]
            if service:
                model.step(start=True)
                while model.cycle < 9000 and model.running:
                    model.step(pins(model))
                require(model.running, "continuous UART stopped before host STOP")
                model.step(stop=True)
            else:
                model.run(tx=tx, pins=pins, max_cycles=500_000)
                require(model.done, f"{name}: expected HALT, fault {model.fault}")
            require(not model.fault and not model.oe and not model.tx, f"{name}: bad completion/FIFO")
            actual = [byte for _, byte in model.rx]
            require(actual == expected, f"{name}: got {actual}, expected {expected}")
            if service or name == "pulse_uart_heldout":
                require(any(event.kind == 1 and event.oe & 2 for event in model.events),
                        f"{name}: no reply observed on pin")
            return list(map(astuple, model.events)), model.rx, model.cycle

        require(run(old_recorded) == run(new_recorded), f"{name}: legacy execution changed")
        names.append(name)
    print(f"PASS all {len(names)} current assembly sources | " + ", ".join(names))
    require(len(old_runs) == len(new_runs), "legacy model run count differed")
    for index, (old, new) in enumerate(zip(old_runs, new_runs)):
        require(old.cycle == new.cycle and old.trace == new.trace,
                f"legacy execution {index} differed")
    print(f"PASS legacy equivalence | {len(old_runs)} executions | "
          f"{sum(m.cycle for m in old_runs):,} compared cycles | 0 pin/OE/FIFO/trace differences")


def check_lookahead():
    code = "PINS 1, 1, 1\nPINS 1, 0, 1\n" * 16 + "HALT"
    loop = "LDI X, 16\nloop: PINS 1, 1, 1\nPINS 1, 0, 1\nJMP LOOP, loop\nHALT"

    def exercise(program, level):
        machine = Machine(assemble(program)[0], owner=1, lookahead=level)
        machine.run()
        require(machine.done and not machine.fault, "accelerated program failed")
        return machine.cycle, [(e.pins, e.oe) for e in machine.events]

    for name, program, levels, expected in (
        ("straight line", code, (0, 1), (67, 35)),
        ("tight loop", loop, (0, 1, 3), (101, 67, 52)),
    ):
        runs = [exercise(program, level) for level in levels]
        require(tuple(cycles for cycles, _ in runs) == expected, f"{name}: bad cadence {runs}")
        require(all(effects == runs[0][1] for _, effects in runs), f"{name}: pin sequence differed")
        counts = ", ".join(f"L{level} {cycles}" for level, (cycles, _) in zip(levels, runs))
        print(f"PASS {name} throughput | clocks including START and HALT | {counts}")

    words = assemble("WAIT RISE, 0, 60\nPINS 1, 1, 1\nHALT")[0]
    for phase, expected in ((1, (124, 99)), (24, (101, 76))):
        edge = 500 + phase
        latency = []
        for level in (0, 2):
            pipe = [0, 0]
            machine = Machine(words, owner=1, lookahead=level)
            machine.step(0, start=True)
            while machine.running:
                pipe.append(int(machine.cycle * 25 >= edge))
                machine.step(pipe.pop(0))
            output = next(event.cycle for event in machine.events if event.kind == 1)
            latency.append(output * 25 - edge)
        require(tuple(latency) == expected, f"bad WAIT response: {latency}")
        print(f"PASS WAIT phase +{phase} ns | pad edge to pin/OE | L0 {latency[0]} ns, L2 {latency[1]} ns")

    effects = "PINS 1, 1, 1\nHALT"
    for level in (1, 2, 3):
        for prefix, fault, stop_at in (
            ("JMP done\n", 0, None), ("WAIT RISE, 0, 3\n", 4, None),
            (".word 1\n", 1, None), ("HALT\n", 0, None),
            ("NOP\n", 0, 3), ("WAIT RISE, 0, 10\n", 0, 4),
        ):
            model = Machine(assemble(prefix + effects + "\ndone: HALT")[0], lookahead=level)
            model.step(0, start=True)
            while model.running:
                model.step(0, stop=model.cycle == stop_at)
            require(model.fault == fault and not model.oe and
                    all(e.kind != 1 for e in model.events), "cancel leaked a speculative effect")
        for code, expected in (("DELAY 3\n" + effects, 7), ("PULL 3\n" + effects, None)):
            model = Machine(assemble(code)[0], lookahead=level)
            model.run()
            first = next((e.cycle for e in model.events if e.kind == 1), None)
            require(first == expected, "blocking instruction leaked or delayed an effect")
        words = assemble(effects)[0] + [0] * 61 + [0x10010101]
        model = Machine(words, aw=6, lookahead=level)
        model.step(start=True, start_pc=63)
        model.step()
        model.step()
        require(model.fault == 2 and not model.oe, "final PC wrapped or committed")
    model = Machine(assemble("NOP\n" + effects)[0], lookahead=3)
    model.step(start=True)
    while model.cycle < 3:
        model.step()
    model.step(stop=True)
    # Model a host update only after the lane has released the port.
    model.words[1] = assemble("HALT")[0][0]
    model.run()
    require(model.done and all(e.kind != 1 for e in model.events), "host reload replayed old response")
    print("PASS lookahead redirect, timeout, stop/reload, stall, invalid-word and final-PC checks")


def check_usb_device():
    def exchange(address=127, phase=0, period=667, *, bad_crc=False, late=False, extra_stuff=False):
        host = host_in_token(address, offset_ns=1000 + phase, period_ns=period, bad_crc=bad_crc)
        words = assemble(usb_nak_program(late=late, extra_stuff=extra_stuff))[0]
        model = Machine(words, owner=3, extensions=True, lookahead=1)
        receiver = UsbTokenReceiver()
        delays = [2, 2]
        trace = [(0, 2, 0)]
        times = [time for time, _ in host]
        model.step(start=True)
        while model.running and model.cycle < 1800:
            cycle = model.cycle
            ns = cycle * 25
            delays.append(host[bisect_right(times, ns) - 1][1])
            observed = delays.pop(0)
            # Engine consumes the previous edge's registered decoder status.
            model.step(receiver.status)
            receiver.step(cycle, observed)
            oe = model.oe
            bus = (model.pins & oe) | (2 & ~oe)
            if (bus, oe) != trace[-1][1:]:
                trace.append((ns, bus, oe))
        return host[-1][0], trace, receiver

    gaps = []
    for period in (658, 667, 676):
        for phase in range(25):
            eop, trace, receiver = exchange(phase=phase, period=period)
            require(receiver.status == 255 and receiver.error is None, "valid USB token rejected")
            pid, gap, rate = usb_handshake(trace, eop)
            require(pid == 0x5a, "empty endpoint did not NAK the IN token")
            gaps.append(gap)
    print(f"PASS USB LS IN → NAK | {len(gaps)} phase/rate cases | {min(gaps)}–{max(gaps)} ns "
          f"from SE0-to-J | detachable window {2 * rate:g}–{6.5 * rate:g} ns")
    for label, kwargs, error in (
        ("bad CRC5", {"bad_crc": True}, "CRC5"),
        ("wrong address", {"address": 126}, None),
    ):
        _, trace, receiver = exchange(**kwargs)
        require(receiver.error == error and not any(row[2] for row in trace), f"{label} drove USB")
        require(receiver.status == (0 if error else 0xfe), f"{label} status mismatch")
        print(f"REJECT USB {label} | no response")
    for label, kwargs, reason in (
        ("late response", {"late": True}, "USB handshake turnaround"),
        ("response stuffing", {"extra_stuff": True}, "USB handshake unexpected bit after PID"),
    ):
        eop, trace, _ = exchange(**kwargs)
        must_reject("USB " + label, lambda rows: usb_handshake(rows, eop), trace, reason)


def check_mii():
    for kwargs, expected in (({}, "published"), ({"corrupt": True}, "FCS"),
                             ({"truncate": True}, "truncated")):
        receiver = MiiReceiver()
        pipe = [(0, 0, 0)] * 2
        for pins in mii_frame(**kwargs):
            pipe.append(pins)
            receiver.step(*pipe.pop(0))
        require(receiver.status == expected, f"MII expected {expected}, got {receiver.status}")
        if expected == "published":
            require(receiver.packet is not None and len(receiver.packet) == 64 and
                    receiver.packet[14:-4] == bytes(range(46)), "MII packet capture mismatch")
            print(f"PASS MII RX | {len(receiver.packet)} bytes published from SRAM model | good FCS")
        else:
            require(receiver.packet is None, "MII invalid frame published")
            print(f"REJECT MII {expected} | no packet published")


def main():
    print(f"Python {sys.version.split()[0]} | digital model | 40 MHz nominal")
    check_symbols()
    words, edges = waveform(usb_program(), usb_bias=2)
    payload, period, stuffed, eop = usb(edges)
    require(payload == bytes.fromhex("ff 7e") and stuffed, "unexpected USB fixture payload")
    print(f"PASS USB DATA0 | {words} words | payload {payload.hex(' ')} | "
          f"{period:g} ns/bit | {stuffed} stuff bits | {eop} ns SE0")
    for mutation, reason in (("stuff", "USB missing stuffed zero"),
                             ("crc", "USB bad CRC16 residue"),
                             ("eop", "USB SE0 outside source width")):
        must_reject(f"USB {mutation}", usb, waveform(usb_program(mutation), usb_bias=2)[1], reason)
    check_usb_ack()

    words, edges = waveform(ethernet_program(link_pulses=True))
    frame, tp_idl = ethernet(edges, link_pulses=True)
    require(frame[:6] == bytes([255]) * 6 and frame[14:59] == bytes(range(45)), "unexpected frame")
    print(f"PASS Ethernet | {words} words | {len(frame)}-byte frame | "
          f"{tp_idl} ns TP_IDL | 2 normal link pulses")
    _, short_edges = waveform(ethernet_program(last_zero=True))
    alternate, alternate_tail = ethernet(short_edges)
    require(not (alternate[-1] & 128), "alternate FCS must end in zero")
    print(f"PASS Ethernet alternate final bit | {alternate_tail} ns TP_IDL")
    for mutation, reason in (("midpoint", "Ethernet missing Manchester midpoint"),
                             ("crc", "Ethernet bad FCS residue"),
                             ("idle", "Ethernet TP_IDL positive-hold width")):
        must_reject(f"Ethernet {mutation}", ethernet, waveform(ethernet_program(mutation))[1], reason)
    legacy()
    check_lookahead()
    check_usb_device()
    check_mii()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Run the proposal-only model and pin-level falsification tests."""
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
from pin_checks import Rejected, ethernet, require, usb
from plasm_next import AssemblyError, assemble, decode, disassemble
from plmodel import Machine as Baseline
from plmodel_next import Machine
from tx_programs import ethernet_program, usb_program


def waveform(program, *, usb_bias=0, limit=1_400_000):
    words = assemble(program)[0]
    model = Machine(words, owner=3)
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
    machine = Machine(words, owner=3)
    machine.run()
    drive = [event for event in machine.events if event.kind == 1]
    require([event.cycle for event in drive] == list(range(8, 25)), "word refill slipped")
    require(all(event.pins == 1 and event.oe == 3 for event in drive), "symbol unpacking")
    require(machine.done and machine.cycle == 28, "bad resume PC or cadence")
    wrapping = Machine(words, owner=3, time_base=(1 << 24) - 10)
    wrapping.run()
    require([(e.cycle, e.pins, e.oe) for e in wrapping.events] ==
            [(e.cycle, e.pins, e.oe) for e in machine.events], "time wrap changed output")

    for fault, kwargs in ((2, {"valid": {0, 1, 2, 3, 5}}), (3, {"owner": 1})):
        machine = Machine(words, **kwargs)
        machine.run()
        require(machine.fault == fault and machine.oe == 0, "bad fault or failure to release")
    for control in ("start", "stop", "reset"):
        machine = Machine(words)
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


def legacy():
    # The released harness stays untouched. Run its model-based unit cases with
    # the candidate class injected into this process only.
    test_toolchain.Machine = Machine
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromModule(test_toolchain).run(result)
    if not result.wasSuccessful():
        raise AssertionError(result.failures + result.errors)
    print(f"PASS toolchain suite against prototype model | {result.testsRun} tests")

    cases = list(firmware.cases())
    extension_programs = {case.program for case in cases}
    for case in cases:
        words = firmware.program_words(case)
        original = firmware.model_samples(case, words)
        firmware.Machine = Machine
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

        require(run(Baseline) == run(Machine), f"{name}: legacy execution changed")
        names.append(name)
    print(f"PASS all {len(names)} current assembly sources | " + ", ".join(names))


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


if __name__ == "__main__":
    main()

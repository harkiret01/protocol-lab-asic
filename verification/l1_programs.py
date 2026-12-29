#!/usr/bin/env python3
"""Exercise checked-in example images with L1 (early fetch) in the cycle model."""
from __future__ import annotations

import argparse
import json
from functools import lru_cache
from itertools import chain, repeat
from pathlib import Path
import platform
import subprocess

import candidate_heldout as heldout
import firmware_protocols as firmware
import i2c_device as i2c
import symbol_pin_checks as symbols
from plmodel import Machine

ROOT = firmware.ROOT
PROGRAMS = ROOT / "programs"
UART_TICKS = 347
PATTERNS = (0, 255, 1, 128, 0xA6, 0x5A, 0x55, 0xAA)


@lru_cache(maxsize=None)
def image(name):
    metadata = json.loads((PROGRAMS / f"{name}.json").read_text())
    words = [int(word, 16) for word in (PROGRAMS / f"{name}.hex").read_text().split()]
    size = metadata["words"]
    assembled, _ = firmware.assemble((PROGRAMS / f"{name}.plasm").read_text())
    i2c.expect(words[:size], assembled, f"{name} checked-in image disagrees with assembly")
    return words[:size], metadata


def machine(name, *, l1=True, words=None):
    original, meta = image(name)
    return Machine(original if words is None else words, owner=meta["owner"],
                   open_drain=meta["open_drain"], l1=l1, shifter=bool(meta.get("mode", 0) & 2))


def payload(model):
    return [value for _, value in model.rx]


def resolve(model, bias):
    return (model.pins & model.oe) | (bias & ~model.oe)


def uart_bits(byte, stop=1):
    return [0, *(byte >> bit & 1 for bit in range(8)), stop]


def uart_wire(edges, expected):
    if expected is None:
        i2c.expect(edges, [], "unsolicited UART response")
        return
    i2c.require(bool(edges), "missing UART response")
    wanted = heldout.locked.expected_edges(expected, edges[0][0])
    # The independent edge oracle uses 80 clocks for the held-out firmware.
    # These programs use 347 clocks, so map the oracle's bit indices to that grid.
    start = edges[0][0]
    wanted = [(start + int((time - start) / heldout.locked.BIT_NS) * UART_TICKS, level)
              for time, level in wanted]
    i2c.expect(edges, wanted, "UART wire byte and exact cell boundaries")


def uart_exchange(name, byte, *, rate=UART_TICKS, stop=1, false_start=False, address=0x42, words=None, l1=True):
    model = machine(name, words=words, l1=l1)
    tx = name == "uart_tx"
    rx = name == "uart_rx"
    if tx:
        model.tx.append(byte)
    request = uart_bits(byte, stop)
    if name == "uart_addressed":
        request = uart_bits(address) + (request if address == 0x42 else [])
    sync1 = sync2 = level = 1
    response_edges = []
    for cycle in range(20_000):
        request_at = cycle - 50
        cell = request_at // rate
        pin = request[cell] if not tx and 0 <= cell < len(request) else 1
        if false_start:
            pin = int(not 0 <= request_at < 100)
        observed = sync2
        sync1, sync2 = pin, sync1
        model.step(0xFE | observed, start=cycle == 0)
        new = resolve(model, 0xFF) >> (0 if tx else 1) & 1
        if new != level:
            response_edges.append((cycle, new))
            level = new
        if not model.running:
            break
    i2c.require(not model.running and not model.fault and not model.oe, "UART did not finish safely")
    i2c.expect(list(model.tx), [], "UART TX FIFO consumption")
    result = byte if name in ("uart_tx", "uart_rx", "uart_echo") else byte ^ 0xA5
    if tx:
        reply, expected_rx = result, []
    elif rx:
        reply, expected_rx = None, [0, 2] if false_start else [byte, int(not stop)]
    elif address != 0x42 or not stop or false_start:
        reply, expected_rx = None, [0xE1 if address != 0x42 else 0xE2]
    else:
        reply, expected_rx = result, [result, 0]
    uart_wire(response_edges, reply)
    i2c.expect(payload(model), expected_rx, "UART RX FIFO bytes")


def uart(name):
    for byte in range(256):
        uart_exchange(name, byte)
    if name != "uart_tx":
        for rate in (340, 354):
            for byte in PATTERNS:
                uart_exchange(name, byte, rate=rate)
        uart_exchange(name, 0x5A, stop=0)
        if name != "uart_addressed":
            uart_exchange(name, 0, false_start=True)
    if name == "uart_addressed":
        uart_exchange(name, 0, address=0x41)
    return "wire/FIFO checks for all 256 bytes" if name != "uart_rx" else "FIFO checks for all 256 bytes"


def uart_service():
    model = machine("uart_echo_service")
    model.rx.extend([(0, 0)] * 8)
    sync1 = sync2 = last = 1
    cycle = 0

    def advance(pins, edges):
        nonlocal sync1, sync2, last, cycle
        for pin in pins:
            observed = sync2
            sync1, sync2 = pin, sync1
            event = model.step(0xFE | observed, start=cycle == 0, rx_full=True)
            i2c.require(event is None or event.kind not in (3, 4), "UART service touched a FIFO")
            level = resolve(model, 0xFF) >> 1 & 1
            if level != last:
                edges.append((cycle, level))
            last = level
            cycle += 1

    edges = []
    advance(repeat(1, 400_100), edges)
    i2c.require(model.running and not edges, "UART service responded while idle")
    for byte in range(256):
        edges = []
        request = chain.from_iterable(repeat(bit, UART_TICKS) for bit in uart_bits(byte))
        advance(chain(request, repeat(1, (10 * UART_TICKS) + 100)), edges)
        uart_wire(edges, byte)
        i2c.require(model.running and not model.fault and model.oe == 2 and last == 1,
                    "UART service failed to stay active with TX idle between requests")
    model.step(0xFF, stop=True)
    i2c.require(not model.running and not model.oe and not model.fault, "UART service STOP failed")
    return "256 exchanges on one START; idle and STOP checked"


def spi(name, *, words=None):
    mode = int(name[-1])
    cpol, cpha = mode >> 1, mode & 1
    for byte in PATTERNS:
        model = machine(name, words=words)
        model.tx.append(byte)
        response = byte ^ 0x3C
        miso = edges = 0
        decoded = []
        last_sclk, last_mosi = cpol, 0
        idle = selected = complete = False
        sync1 = sync2 = 0xF8 | cpol
        for cycle in range(2048):
            observed = sync2
            sync1, sync2 = 0xF8 | (miso << 2) | cpol, sync1
            model.step(observed, start=cycle == 0)
            if not model.running:
                break
            if not model.oe:
                continue
            i2c.expect(model.oe, 11, "SPI output ownership")
            sclk, mosi, cs = model.pins & 1, model.pins >> 1 & 1, model.pins >> 3 & 1
            if cs:
                i2c.expect(sclk, cpol, "SPI idle polarity")
                idle = True
                if selected:
                    selected, complete = False, True
            elif not selected:
                i2c.require(idle and not complete and sclk == cpol, "SPI unexpected CS")
                selected = True
                if not cpha:
                    miso = response >> 7
            elif sclk != last_sclk:
                edges += 1
                if (sclk != cpol) != cpha:
                    i2c.expect(mosi, last_mosi, "SPI MOSI changed on sample edge")
                    decoded.append(mosi)
                if (sclk != cpol) == cpha and len(decoded) < 8:
                    miso = response >> (7 - len(decoded)) & 1
            last_sclk, last_mosi = sclk, mosi
        i2c.require(complete and not model.oe and not model.fault, "SPI did not complete and release")
        i2c.expect(edges, 16, "SPI edge count")
        i2c.expect(decoded, [byte >> bit & 1 for bit in range(7, -1, -1)], "SPI MOSI bits")
        i2c.expect(payload(model), [response], "SPI MISO byte")
    return "eight payloads with reactive full-duplex peer"


class ControllerMonitor(i2c.Monitor):
    """Existing I2C wire decoder with the controller's speed-profile limits."""

    def __init__(self, speed):
        super().__init__()
        self.low_min, self.high_min, self.setup_min, self.period_min = (
            (188, 160, 10, 400) if speed == 100 else (52, 24, 4, 100)
        )

    def step(self, t, scl, sda, device_low):
        if self.active and scl != self.scl:
            if scl:
                i2c.require(t - self.fall >= self.low_min, "controller SCL low time")
                i2c.require(t - self.sda_at >= self.setup_min, "controller SDA setup time")
                i2c.require(t - self.rise >= self.period_min, "controller SCL maximum frequency")
            else:
                i2c.require(t - self.rise >= self.high_min, "controller SCL high time")
                i2c.require(t - self.start_at >= self.high_min, "controller START hold")
        if self.active and scl and self.scl and sda != self.sda:
            minimum = self.high_min if sda or self.period_min == 100 else self.low_min
            i2c.require(t - self.rise >= minimum, "controller STOP/repeated START setup")
        super().step(t, scl, sda, device_low)


def controller(name, *, source=None):
    speed = 100 if name.endswith("100k") else 400
    bus = i2c.Bus()
    bus.monitor = ControllerMonitor(speed)
    prefix = ["S", (0xA0, "A"), (0x10, "A")]
    if "_write_" in name:
        i2c.expect(bus.run(i2c.Firmware(name, [0xA0, 0x10, 0xA5], 80, l1=True, source=source)), [0], "write status")
        i2c.expect(bus.monitor.frames, [*prefix, (0xA5, "A"), "P"], "write frames")
    else:
        bus.run(i2c.Firmware(f"i2c_write_{speed}k", [0xA0, 0x10, 0xA5], 80, l1=True))
        bus.monitor.frames.clear()
        i2c.expect(bus.run(i2c.Firmware(name, [0xA0, 0x10, 0xA1], 80, l1=True)), [0xA5, 0], "read result")
        i2c.expect(bus.monitor.frames, [*prefix, "S", (0xA1, "A"), (0xA5, "N"), "P"], "read frames")
    return f"{speed} kHz profile wire timing, frame and FIFO checks"


def device():
    checks = {}
    for controller_l1 in (False, True):
        key = f"controller_l1_{int(controller_l1)}"
        checks[key] = i2c.check_firmware(device_l1=True, controller_l1=controller_l1)
    i2c.check_external(l1=True)
    i2c.check_aborts(l1=True)
    must_reject(lambda: i2c.check_firmware(i2c.MUTANTS["late_ack"](), device_l1=True), "device data valid")
    return checks


def shifter(name, *, words=None):
    model = machine(name, words=words)
    trace = []
    for cycle in range(4500):
        model.step(start=cycle == 0)
        sample = (resolve(model, 2 if name.startswith("usb") else 0), model.oe)
        if not trace or sample != trace[-1][1:]:
            trace.append((cycle * 25, *sample))
        if not model.running:
            break
    i2c.require(not model.running and not model.oe and not model.fault, "Shifter did not halt cleanly")
    if name.startswith("usb"):
        i2c.expect(symbols.usb(trace), (0xC3, b"\xff\x7e", 675, 3, 1350, 675), "USB DATA0 fields")
        return "Shifter enabled; 675 ns bit, three stuffed bits, DATA0/CRC16"
    frame, half, tail = symbols.ethernet(trace)
    i2c.expect(frame[:-4], bytes.fromhex("ff ff ff ff ff ff 02 00 00 00 00 01 88 b5")
               + bytes(range(45)) + b"\0", "Ethernet frame")
    i2c.expect((half, tail), (50, 300), "Ethernet half-cell and TP_IDL")
    return "Shifter enabled; 50 ns half-cell, 64-byte frame/FCS"


def pulse_model(case_id, mode, byte, phase):
    model = machine("pulse_uart_heldout")
    requests = []
    if mode != 1:
        time = 12.5 + 31 * 25 + phase
        for bit in range(7, -1 if mode == 0 else 4 if mode == 2 else 6, -1):
            requests.append((time, 1))
            if mode == 3:
                break
            time += (80 if byte >> bit & 1 else 40) * 25
            requests.append((time, 0))
            time += 40 * 25
    end = (requests[-1][0] if requests else 0) + (26400 if mode == 0 else 38400)
    states = [(0, 0xFE, 0, 0)]
    request = iter(requests)
    next_edge = next(request, None)
    pin = sync1 = sync2 = 0
    for cycle in range(int(end // 25) + 1):
        now = cycle * 25 + 12.5
        if next_edge and next_edge[0] < now:
            pin = next_edge[1]
            next_edge = next(request, None)
        observed = sync2
        sync1, sync2 = pin, sync1
        model.step(0xFE | observed, start=cycle == 4)
        state = (resolve(model, 0xFE | pin), model.oe, (8 if model.fault else 0))
        if state != states[-1][1:]:
            states.append((now, *state))
    states.append((end, *states[-1][1:]))
    return {"id": case_id, "mode": mode, "byte": byte, "phase": phase, "start": 0,
            "end": end, "requests": requests, "states": states,
            "status": (model.fault << 24) | int(model.running)}


def must_reject(check, reason):
    try:
        check()
    except (i2c.Failure, symbols.Rejected) as error:
        if reason in str(error):
            return str(error)
        raise
    raise RuntimeError(f"deliberate defect escaped: {reason}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/verification/l1-programs.json")
    args = parser.parse_args()
    report = {"evidence_level": "Python cycle model", "python": platform.python_version(), "programs": {}}
    report["git_commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    report["source_sha256"] = {str(path.relative_to(ROOT)): heldout.locked.digest(path) for path in (
        *sorted(PROGRAMS.glob("*.*")),
        *(ROOT / "verification" / name for name in (
            "l1_programs.py", "i2c_device.py", "firmware_protocols.py", "candidate_heldout.py",
            "reviewer_heldout.py", "symbol_pin_checks.py",
        )),
        ROOT / "tools/plmodel.py", ROOT / "tools/plasm.py",
    )}
    results = report["programs"]

    def record(name, check):
        try:
            evidence = check()
            results[name] = {"safe": True, "evidence": evidence}
        except (i2c.Failure, symbols.Rejected, firmware.ProtocolError) as error:
            results[name] = {"safe": False, "reason": str(error)}
        print(name, json.dumps(results[name]), flush=True)

    for name in ("uart_tx", "uart_rx", "uart_echo", "uart_transform", "uart_addressed"):
        record(name, lambda: uart(name))
    record("uart_echo_service", uart_service)
    for mode in range(4):
        name = f"spi_mode{mode}"
        record(name, lambda: spi(name))
    for speed in (100, 400):
        for kind in ("write", "read"):
            name = f"i2c_{kind}_{speed}k"
            record(name, lambda: controller(name))
    record("i2c_device", device)
    for name in ("usb_ls_data0_tx", "eth10_tx_frame"):
        record(name, lambda: shifter(name))
    for case in firmware.cases():
        rows = firmware.model_samples(case, firmware.program_words(case), l1=True)
        entry = results.setdefault(case.program, {"safe": True, "wire_cases": {}})
        try:
            entry["wire_cases"][case.name] = firmware.check(case, rows)
        except firmware.ProtocolError as error:
            if case.reject and str(error).startswith("checker accepted"):
                raise
            if case.reject:
                entry["wire_cases"][case.name] = {
                    "rejected": str(error), "legacy_expected_rejection": case.reject,
                }
            else:
                entry.update(safe=False, reason=str(error))
        print(case.name, json.dumps(entry["wire_cases"].get(case.name, entry.get("reason"))), flush=True)
    pulse_cases = [pulse_model(i, *case) for i, case in enumerate(heldout.CASE_MATRIX)]
    pulse = heldout.summarize(pulse_cases)
    first_failed = next((result["id"] for result in pulse["cases"] if result["errors"]), None)
    if first_failed is not None:
        pulse["first_failure_trace"] = pulse_cases[first_failed]
    results["pulse_uart_heldout"] = {"safe": pulse["status"] == "PASS", "evidence": pulse}
    print("pulse_uart_heldout", {k: v for k, v in pulse.items() if k not in ("cases", "first_failure_trace")}, flush=True)
    # Check that representative corrupt programs are rejected by the same oracles.
    original, _ = image("uart_tx")
    words = original.copy()
    words[5] += 1  # Shift the scheduled bit boundaries one clock late.
    uart_exchange("uart_tx", 0xA5, l1=False)
    spi_source = (PROGRAMS / "spi_mode0.plasm").read_text().replace("OUT MSB", "OUT LSB")
    spi_words, _ = firmware.assemble(spi_source)
    i2c_source = (PROGRAMS / "i2c_write_100k.plasm").read_text().replace(".equ LOW 200", ".equ LOW 90")
    usb_words, _ = image("usb_ls_data0_tx")
    usb_words = usb_words.copy()
    usb_words[4] += 1  # Use 28 clocks per bit, beyond the USB data-rate window.
    report["negative_controls"] = {
        "uart_boundary": must_reject(
            lambda: uart_exchange("uart_tx", 0xA5, words=words, l1=False), "UART wire"
        ),
        "spi_reversed_mosi": must_reject(lambda: spi("spi_mode0", words=spi_words), "SPI MOSI bits"),
        "i2c_fast_scl": must_reject(
            lambda: controller("i2c_write_100k", source=i2c_source), "controller SCL low time"
        ),
        "usb_bad_rate": must_reject(lambda: shifter("usb_ls_data0_tx", words=usb_words), "USB source bit rate"),
    }
    i2c.expect(sorted(results), sorted(path.stem for path in PROGRAMS.glob("*.plasm")), "example coverage")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()

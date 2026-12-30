"""Receiver enabled profile. Drive only public SPI and protocol pins."""
from collections import deque
from pathlib import Path
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

from test import host_frame

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "verification"), str(ROOT / "tools")]
from plasm import assemble, decode
from plmodel import Machine
from receiver_checks import packed, program
from receiver_judge import ieee8023, private_nrz, usb_low_speed
from receiver_wire import bits_lsb, ethernet, ethernet_frame, invented, usb


def value(signal):
    return int(signal.value)


async def command(dut, op, address=0, data=0, status=0, lane=0):
    await host_frame(dut, (op << 56) | (lane << 48) | (address << 32) | data)
    response = await host_frame(dut, 0)
    assert response >> 48 == 0xa500 | status, (op, address, hex(response))
    return response & 0xffffffff


async def initialize(dut):
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, 25, unit="ns").start())
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 10)
    await Timer(1, unit="ns")
    assert await command(dut, 6, address=5) == 7


async def upload(dut, words, owner, mode, holes=()):
    await command(dut, 0x0d)
    for i, word in enumerate(words):
        if i not in holes:
            await command(dut, 1, address=i, data=word)
    await command(dut, 3, data=owner)
    await command(dut, 0x0e, data=mode)
    assert await command(dut, 6, address=6) == mode


async def drive(dut, wave):
    await RisingEdge(dut.start_lane)
    last = 0
    for time, pins in wave[1:]:
        time_ps = round(time * 1000)
        await Timer(time_ps - last, unit="ps")
        dut.uio_in.value = pins
        last = time_ps


async def watch_model(dut, words, owner, mode, holes):
    m = Machine(words, owner=owner, receiver=bool(mode & 4), l1=bool(mode & 1),
                shifter=bool(mode & 2), valid=set(range(len(words))) - set(holes))
    idle = value(dut.uio_in)
    rises = deque([idle, idle])
    falls = deque([idle])
    saw_start = False
    for _ in range(40000):
        await FallingEdge(dut.clk)
        await ReadOnly()
        f = value(dut.uio_in)
        await RisingEdge(dut.clk)
        rises.append(value(dut.uio_in))
        falls.append(f)
        r, f = rises.popleft(), falls.popleft()
        start, stop, reset = value(dut.start_lane), value(dut.stop_lane), not value(dut.lane_reset_n)
        saw_start = saw_start or start
        if not saw_start:
            continue
        queued = m.capture.write if m.capture.live and not (reset or stop or start) else None
        assert value(dut.write_word) == bool(queued), (m.cycle, queued)
        if queued:
            assert (value(dut.write_address), value(dut.write_data)) == queued, m.cycle
        m.step(r, half_pins=f, start=start, stop=stop, reset=reset)
        await ReadOnly()
        actual = (bool(value(dut.uo_out) & 2), value(dut.pc), value(dut.fault),
                  value(dut.isr), value(dut.x), value(dut.y), bool(value(dut.finished)),
                  bool(value(dut.active)))
        expected = (m.running, m.pc, m.fault, m.isr, m.x, m.y, m.done, m.capture.live)
        assert actual == expected, (m.cycle, actual, expected)
        assert value(dut.uio_oe) == m.oe
        assert value(dut.uio_out) == m.pins & m.oe
        if not m.running:
            return m
    raise AssertionError("Receiver differential watchdog expired")


async def packet(dut, name, wave, bits, *, entry="", mode=7, msb=False, expected=1, prelude=()):
    words, listing = program(name)
    words = list(words)
    if entry:
        words[0] = 0x50000000 | listing["symbols"][entry]
    words = list(prelude) + words
    owner = (3 if name == "usb_ls_packet_rx" else 1) | (4 if prelude else 0)
    start = len(prelude) + listing["symbols"].get(entry, 0)
    header = next(i for i in range(start, len(words)) if words[i] >> 24 == 0xff)
    window = decode(words[header], receiver=True)["window"]
    holes = range(header + 1, header + 1 + window)
    dut.uio_in.value = wave[0][1]
    await upload(dut, words, owner, mode, holes)
    monitor = cocotb.start_soon(watch_model(dut, words, owner, mode, holes))
    stimulus = cocotb.start_soon(drive(dut, wave))
    await command(dut, 4)
    await stimulus
    m = await monitor
    # The task can finish in ReadOnly; advance time before doing SPI.
    await Timer(1, unit="ns")
    assert m.fault == 0
    assert len(m.rx) == 1 and m.rx[0][1] == expected
    assert (await command(dut, 8)) & 255 == expected
    if bits is not None:
        expected_words = packed(bits, msb)
        assert (m.x | (m.y << 8)) == len(bits)
        for i, expected_word in enumerate(expected_words, header + 1):
            assert await command(dut, 2, address=i) == expected_word
        if len(expected_words) < window:
            await command(dut, 2, address=header + 1 + len(expected_words), status=7)
    assert await command(dut, 2, address=header + 1 + window) == 0x80000000


@cocotb.test()
async def receiver_cycle_and_pin_replay(dut):
    await initialize(dut)
    for ping, mode in [(False, 4), (True, 7)]:
        frame = ethernet_frame(ping)
        waveform = ethernet(frame, origin=1103.375)
        assert ieee8023(waveform) == frame
        # Run a real symbol before capture on a separate owned pad.
        prelude, _ = assemble("SYMCFG 0, 4, 4, 4\nSYMDIV 1\nSYMOUT 1\n.word 0") if ping else ([], None)
        await packet(dut, "eth10_rx", waveform, bits_lsb(frame), mode=mode, prelude=prelude)
    for kind, mode in [("token", 5), ("data", 6), ("ack", 7)]:
        waveform = usb(kind, origin=1107.625)
        _, bits = usb_low_speed(waveform)
        await packet(dut, "usb_ls_packet_rx", waveform, bits, entry=kind, mode=mode,
                     expected=1 if bits else 0)
    waveform = invented(origin=1101.25)
    await packet(dut, "invented_rx", waveform, private_nrz(waveform), msb=True, expected=33)
    await packet(dut, "usb_ls_packet_rx", usb("data", origin=1106.375, defect="bad_crc"),
                 None, entry="data", expected=0)


@cocotb.test()
async def receiver_host_exclusion_and_stop(dut):
    await initialize(dut)
    words, _ = program("eth10_rx")
    header = next(i for i, word in enumerate(words) if word >> 24 == 0xff)
    holes = range(header + 1, header + 26)
    await upload(dut, words, 1, 7, holes)
    monitor = cocotb.start_soon(watch_model(dut, words, 1, 7, holes))
    await command(dut, 4)
    assert value(dut.active)
    await command(dut, 2, address=header + 1, status=1)
    await command(dut, 1, address=header + 1, data=0xdeadbeef, status=1)
    await command(dut, 0x0d, status=1)
    await command(dut, 0x0e, status=1)
    await command(dut, 1, address=header + 1, data=0x336699cc, lane=1)
    assert await command(dut, 2, address=header + 1, lane=1) == 0x336699cc
    await command(dut, 5)
    await monitor
    assert not value(dut.active)
    await command(dut, 2, address=header + 1, status=7)
    await command(dut, 2, address=header + 26)


@cocotb.test()
async def receiver_reset_cancels_queued_capture(dut):
    await initialize(dut)
    words, _ = program("eth10_rx")
    header = next(i for i, word in enumerate(words) if word >> 24 == 0xff)
    await upload(dut, words, 1, 4, range(header + 1, header + 26))
    stimulus = cocotb.start_soon(drive(dut, ethernet(ethernet_frame(), origin=1103.375)))
    start = cocotb.start_soon(command(dut, 4))
    for _ in range(6000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if value(dut.write_word):
            assert value(dut.write_address) == header + 1
            break
    else:
        raise AssertionError("Reset check did not reach a pending capture write")
    await Timer(1, unit="ns")
    dut.rst_n.value = 0
    await Timer(1, unit="ns")
    assert not value(dut.write_word)
    await ClockCycles(dut.clk, 5)
    start.cancel()
    stimulus.cancel()
    await Timer(1, unit="ns")
    dut.ui_in.value = 1
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 12)
    await Timer(1, unit="ns")
    assert await command(dut, 6, address=6) == 0
    await command(dut, 2, address=header + 1, status=7)

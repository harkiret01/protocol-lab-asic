"""Receiver enabled profile. Drive only public SPI and protocol pins."""
from collections import deque
import os
from pathlib import Path
import random
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

from test import host_frame

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "verification"), str(ROOT / "tools")]
from plasm import assemble, decode
from plmodel import Machine
from receiver_checks import capture_header, packed, program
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
    # The memory under test must be the one the run asked for.
    assert value(dut.sram_macro) == (os.environ.get("RECEIVER_SRAM_TEST") == "yes")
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
        # A change exactly on a clock edge has no defined order in simulation.
        time_ps += 3 if time_ps % 12500 == 0 else 0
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
    header = capture_header(words, start)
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
    header = capture_header(words)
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
    header = capture_header(words)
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


def noise(seed, idle, high, shortest, longest, length=60000):
    """Random levels held for random times, with no protocol behind them."""
    rng = random.Random(seed)
    time, level, trace = 1000.0, idle, [(0, idle)]
    while time < length:
        level = rng.choice([v for v in range(high + 1) if v != level])
        trace.append((time, level))
        time += rng.uniform(shortest, longest)
    return trace + [(time, idle)] if level != idle else trace


def short_sync(seed):
    """USB sync with one zero missing. The packet behind it is otherwise good."""
    trace = usb("token", seed=seed, origin=1100)
    first = trace[1][0]
    return [trace[0]] + [(time, level ^ 3 if level else 0) for time, level in trace[2:]
                         if time > first][:-1] + [(trace[-1][0], 2)]


def rough_waves():
    """Seeded noisy, damaged, silent and meaningless inputs for each program."""
    eth = [ethernet(ethernet_frame(seed=s), origin=1100 + 3.7 * s, jitter=8, seed=s,
                    period=50 * (1 + (s - 3) * 5e-5)) for s in range(6)]
    eth += [ethernet(ethernet_frame(seed=9), origin=1100, jitter=j, seed=j) for j in (15, 20, 25)]
    eth += [ethernet(ethernet_frame(seed=5), origin=1104, defect=d) for d in ("bad_crc", "cut", "polarity")]
    eth += [ethernet(ethernet_frame(seed=6) + bytes(range(n)), origin=1107) for n in (31, 36, 60)]
    # Break the middle of one bit after sync, then carry on with a valid frame.
    broken = ethernet(ethernet_frame(seed=7), origin=1102)
    eth += [broken[:n] + broken[n + 2:] for n in (120, 121, 300)]
    eth += [noise(s, 0, 1, 20, 130) for s in range(5)] + [[(0, 0)]]
    yield "eth10_rx", "", 1, eth
    for kind in ("token", "data", "ack"):
        waves = [usb(kind, origin=1100 + 41.3 * s, jitter=125, seed=s,
                     period=2000 / 3 * (1 + (s - 2) * 0.007)) for s in range(5)]
        waves += [usb(kind, origin=1105, jitter=j, seed=j) for j in (200, 280)]
        waves += [usb(kind, origin=1103, seed=3, defect=d)
                  for d in ("cut", "polarity", "stuff") + (() if kind == "ack" else ("bad_crc", "overlong"))]
        waves += [noise(s, 2, 2, 300, 1500) for s in range(3)] + [short_sync(4), [(0, 2)]]
        yield "usb_ls_packet_rx", kind, 3, waves
    yield "usb_ls_packet_rx", "token", 3, [usb("token", origin=1109, defect="missing_end")]
    odd = [invented(origin=1100 + 7.9 * s, jitter=20, seed=s) for s in range(6)]
    odd += [invented(origin=1101, seed=2, defect=d) for d in ("bad_crc", "cut", "polarity")]
    odd += [noise(s, 1, 1, 60, 400) for s in range(4)] + [[(0, 1)]]
    yield "invented_rx", "", 1, odd


async def compare(dut, words, owner, mode, holes, wave):
    """Run one capture beside the model and return the finished model."""
    dut.uio_in.value = wave[0][1]
    await ClockCycles(dut.clk, 6)
    await Timer(1, unit="ns")
    monitor = cocotb.start_soon(watch_model(dut, words, owner, mode, holes))
    stimulus = cocotb.start_soon(drive(dut, wave))
    await command(dut, 4)
    m = await monitor
    await stimulus
    await Timer(1, unit="ns")
    assert m.fault == 0 and len(m.rx) == 1, (m.fault, m.rx)
    assert (await command(dut, 8)) & 255 == m.rx[0][1]
    return m


def random_setup(rng):
    """A legal but arbitrary Receiver program and a signal near its bit rate."""
    end, stuff = rng.randrange(3), rng.randrange(3)
    run = rng.randint(1, 7) if stuff else 0
    pin, pair = rng.sample(range(8), 2)
    step = rng.choice([rng.randint(60, 1024), rng.randint(300, 1024), 1024])
    window = rng.randrange(4)
    lines = [
        f"RXLINE {rng.randrange(3)}, {rng.randrange(2)}, {pin}, {pair}, {step}, {rng.randint(0, run)}",
        f"RXSYNC {rng.randrange(1 << 16)}, {rng.choice([1, 2, 3, 4, 6])}, {rng.randrange(4)}",
        f"RXPOLY {rng.choice([0, 1, 2, 3, 5, 8, 16, 32])}", f".word {rng.randrange(1 << 32)}",
        "RXINIT", f".word {rng.randrange(1 << 32)}", "RXRES", f".word {rng.randrange(1 << 32)}",
        f"RXFRAME {end}, {stuff}, {run}, {rng.randrange(2)}, {0 if end == 2 else rng.randint(1, 90)}",
        f"RXIN {window}, {rng.randint(20, 160)}", *[".word 0"] * window, "PUSH", "HALT",
    ]
    period = 12.5 * 4096 / step
    other = rng.randrange(256) & ~(1 << pin | 1 << pair)
    level = lambda a, b: other | a << pin | b << pair
    trace, time = [(0, level(0, 1))], 1000 + rng.random() * 100
    for _ in range(rng.randint(40, 160)):
        a = rng.randrange(2)
        b = a if rng.random() < 0.04 else a ^ 1  # Now and then both low or both high.
        trace.append((time + rng.uniform(0, 0.3) * period, level(a, b)))
        time += period
    return lines, 9, window, trace


@cocotb.test()
async def receiver_random_settings_match_model(dut):
    """Arbitrary legal settings, not just the shipped programs, equal the model."""
    await initialize(dut)
    rng, seen = random.Random(0x5278), {}
    for number in range(150):
        lines, header, window, wave = random_setup(rng)
        words, _ = assemble("\n".join(lines))
        assert decode(words[header], receiver=True)["window"] == window
        holes = set(range(header + 1, header + 1 + window))
        dut.uio_in.value = wave[0][1]
        mode = 4 | rng.randrange(4)
        await upload(dut, words, 255, mode, holes)
        try:
            m = await compare(dut, words, 255, mode, holes, wave)
        except AssertionError:
            dut._log.error("setup %d: %s", number, "; ".join(lines))
            raise
        seen[m.rx[0][1]] = seen.get(m.rx[0][1], 0) + 1
    dut._log.info("random settings: %d captures, status counts %s", number + 1, dict(sorted(seen.items())))
    assert len(seen) >= 8, seen


@cocotb.test()
async def receiver_rough_signals_match_model(dut):
    """Noise, damage and silence: every clock and every stored word equal the model."""
    await initialize(dut)
    seen, runs = {}, 0
    for index, (name, entry, owner, waves) in enumerate(rough_waves()):
        words, listing = program(name)
        words = list(words)
        if entry:
            words[0] = 0x50000000 | listing["symbols"][entry]
        header = capture_header(words, listing["symbols"].get(entry, 0))
        window = decode(words[header], receiver=True)["window"]
        size = len(words)
        holes = set(range(header + 1, header + 1 + window))
        mode = 4 | (index % 4)
        dut.uio_in.value = waves[0][0][1]
        await upload(dut, words, owner, mode, holes)
        for wave in waves:
            m = await compare(dut, words, owner, mode, holes, wave)
            seen[m.rx[0][1]] = seen.get(m.rx[0][1], 0) + 1
            runs += 1
            # The next capture starts over the words this one left behind.
            words = [m.words[i] for i in range(size)]
            holes = {i for i in range(size) if i not in m.valid}
        for i in range(size):
            if i in holes:
                await command(dut, 2, address=i, status=7)
            else:
                assert await command(dut, 2, address=i) == words[i], (name, entry, i)
    dut._log.info("rough signals: %d captures, status counts %s", runs, dict(sorted(seen.items())))
    # Good, overflow, stuffing error, lost lock and time-out must all have happened.
    union = 0
    for status in seen:
        union |= status
    assert union & 0x1f == 0x1f, seen

"""Pin recording using the repository's cocotb top-level host test helpers.

Only the RTL runner environment imports this module.
"""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, First, ReadOnly, ValueChange
from cocotb.utils import get_sim_time

from test import (host_commands, i2c_controller_and_device, load_program, start_symbol_capture,
                  symbol_host, usb_drive)
from usb_ls_stimulus import data, symbols, token


def time_ps():
    return int(get_sim_time(unit="ps"))


def save(name, samples, end):
    start = samples[0][0]
    rows = [(time - start, value) for time, value in samples]
    target = Path(os.environ["SIGROK_CAPTURE_DIR"]) / f"{name}.host.json"
    target.write_text(json.dumps({"rows": rows, "end_ps": end - start}) + "\n")


def wanted(name):
    return name in os.environ["SIGROK_CAPTURE_CASES"].split(",")


async def watch(dut, samples, *, i2c=False):
    # For I2C the original wired_i2c_bus helper ties SDA1 and SDA2 and
    # feeds both resolved levels back into uio_in. For USB uio_in represents
    # the peer driver with idle pull bias and RTL OE selects the local driver.
    while True:
        await ReadOnly()
        if i2c:
            if dut.uio_in.value.is_resolvable:
                value = int(dut.uio_in.value) & 3
            else:
                await ValueChange(dut.uio_in)
                continue
        else:
            oe = int(dut.uio_oe.value)
            value = ((int(dut.uio_out.value) & oe) | (int(dut.uio_in.value) & ~oe)) & 3
        if not samples or samples[-1][1] != value:
            samples.append((time_ps(), value))
        if i2c:
            await ValueChange(dut.uio_in)
        else:
            await First(*(ValueChange(pin) for pin in (dut.uio_oe, dut.uio_out, dut.uio_in)))


@cocotb.test(skip=not wanted("i2c_device"))
async def capture_i2c_device(dut):
    samples = []
    watcher = cocotb.start_soon(watch(dut, samples, i2c=True))
    await i2c_controller_and_device(dut)
    watcher.cancel()
    save("i2c_device", samples, time_ps())


async def transmit(dut, name, period_ps):
    await load_program(dut, name, [], period_ps=period_ps)
    await symbol_host(dut, 0x0e, data=2)
    captured = await start_symbol_capture(dut, bias=2)
    assert await symbol_host(dut, 6) == 0
    rows = [(cycle * period_ps, pins & 3) for cycle, (pins, _) in enumerate(captured)
            if cycle == 0 or (pins & 3) != (captured[cycle - 1][0] & 3)]
    save(name, rows, (len(captured) - 1) * period_ps)


@cocotb.test(skip=not wanted("usb_ls_data0_tx"))
async def capture_usb_tx(dut):
    await transmit(dut, "usb_ls_data0_tx", 25_000)


@cocotb.test(skip=not wanted("usb_ls_data0_tx_36mhz"))
async def capture_usb_tx_36mhz(dut):
    await transmit(dut, "usb_ls_data0_tx_36mhz", 27_778)


@cocotb.test(skip=not wanted("usb_ls_rx_36mhz"))
async def capture_usb_rx(dut):
    name = "usb_ls_rx_36mhz"
    await load_program(dut, name, [], period_ps=27_778)
    dut.uio_in.value = 2
    await symbol_host(dut, 0x0e, data=1)
    await symbol_host(dut, 4)
    samples = []
    watcher = cocotb.start_soon(watch(dut, samples))
    await ClockCycles(dut.clk, 4)
    packet = data(0xc3, b"\xff\x7e")
    cells, _ = symbols(packet)
    ack, _ = symbols(b"\xd2")
    await usb_drive(dut, cells + [0, 0, 2, 2] + ack + [0, 0, 2])
    await ClockCycles(dut.clk, 48)
    watcher.cancel()
    save(name, samples, time_ps())
    expected = packet + b"\xd2"
    status, *received = await host_commands(dut, [(6, 0, 0)] + [(8, 0, 0)] * len(expected))
    assert status >> 16 == len(expected)
    assert status & 1 and int(dut.uio_oe.value) == 0
    assert bytes(word & 0xff for word in received) == expected
    await symbol_host(dut, 5)


@cocotb.test(skip=not wanted("usb_ls_nak_36mhz"))
async def capture_usb_nak(dut):
    name = "usb_ls_nak_36mhz"
    await load_program(dut, name, [], period_ps=27_778)
    dut.uio_in.value = 2
    await symbol_host(dut, 0x0e, data=3)
    await symbol_host(dut, 4)
    samples = []
    watcher = cocotb.start_soon(watch(dut, samples))
    await ClockCycles(dut.clk, 4)
    cells, _ = symbols(token(0x69, 42))
    await usb_drive(dut, cells + [0, 0, 2])
    await ClockCycles(dut.clk, 600)
    watcher.cancel()
    save(name, samples, time_ps())
    status = await symbol_host(dut, 6)
    assert status >> 8 == 0 and status & 1
    await symbol_host(dut, 5)

# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0

import cocotb
from pathlib import Path
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer


@cocotb.test()
async def test_project(dut):
    # External-pin-only smoke test; compatible with a gate netlist.
    clock = Clock(dut.clk, 25, unit="ns")
    cocotb.start_soon(clock.start())

    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0xFF
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1

    await ClockCycles(dut.clk, 12)
    await Timer(1, unit="ns")
    assert int(dut.uio_oe.value) == 0

    async def wait8():
        await ClockCycles(dut.clk, 8)
        await Timer(1, unit="ns")

    async def frame(word, bits=64):
        dut.ui_in.value = 0
        await wait8()
        result = 0
        for bit in range(bits):
            mosi = (word >> (63 - bit % 64)) & 1
            dut.ui_in.value = mosi << 2
            await wait8()
            dut.ui_in.value = (mosi << 2) | 2
            await wait8()
            result = ((result << 1) | (int(dut.uo_out.value) & 1)) & ((1 << 64) - 1)
            dut.ui_in.value = mosi << 2
        await wait8()
        dut.ui_in.value = 1
        await wait8()
        return result

    async def command(op, engine=0, address=0, data=0, expected=0):
        await frame((op << 56) | (engine << 48) | (address << 32) | data)
        response = await frame(0)
        assert response >> 56 == 0xA5
        assert (response >> 48) & 255 == expected, f"response={response:016x}"
        return response & 0xFFFFFFFF

    assert await command(0) == 0x504C0001
    await command(2, expected=7)
    await frame((1 << 56) | 0x10010101, bits=63)
    assert int(dut.uo_out.value) & 0x80
    await command(2, expected=7)
    await command(9)
    await command(1, address=0, data=0x10010101)
    await command(1, address=1, data=0x607FFFFF)
    assert await command(2) == 0x10010101
    await command(3, data=1)
    await command(4)
    assert int(dut.uo_out.value) & 2
    assert int(dut.uio_oe.value) == 1
    assert int(dut.uio_out.value) & 1
    await command(1, data=0, expected=1)
    await command(5)
    assert int(dut.uio_oe.value) == 0
    await command(13)
    await command(2, expected=7)

    # A real protocol program loaded through host pins, with no internal taps.
    # This same test runs against the routed netlist and actual SRAM model.
    words = (Path(__file__).resolve().parents[1] / "programs/uart_transform.hex").read_text().split()
    import json
    metadata = json.loads((Path(__file__).resolve().parents[1] / "programs/uart_transform.json").read_text())
    for address in range(len(metadata["listing"])):
        await command(1, address=address, data=int(words[address], 16))
    await command(3, data=2)  # RX pin0 is input; TX pin1 is exclusively owned.
    await command(10)
    await command(4)

    async def receive_uart():
        for _ in range(8000):
            await ClockCycles(dut.clk, 1)
            await Timer(1, unit="ns")
            if int(dut.uio_oe.value) & 2 and not (int(dut.uio_out.value) & 2):
                break
        else:
            raise AssertionError("No autonomous UART response")
        await ClockCycles(dut.clk, 173)
        await Timer(1, unit="ns")
        assert not (int(dut.uio_out.value) & 2), "UART start bit"
        value = 0
        for bit in range(8):
            await ClockCycles(dut.clk, 347)
            await Timer(1, unit="ns")
            assert int(dut.uio_oe.value) & 2, "TX released during a data bit"
            value |= ((int(dut.uio_out.value) >> 1) & 1) << bit
        await ClockCycles(dut.clk, 347)
        await Timer(1, unit="ns")
        assert int(dut.uio_out.value) & 2, "UART stop bit"
        return value

    receiver = cocotb.start_soon(receive_uart())
    request = 0x3C
    for bit in [0, *[(request >> k) & 1 for k in range(8)], 1]:
        dut.uio_in.value = 0xFE | bit
        await ClockCycles(dut.clk, 347)
        await Timer(1, unit="ns")
    assert await receiver == request ^ 0xA5
    await ClockCycles(dut.clk, 400)
    await Timer(1, unit="ns")
    assert int(dut.uio_oe.value) == 0, "HALT must release protocol outputs"
    assert (await command(8)) & 255 == request ^ 0xA5
    assert (await command(8)) & 255 == 0
    assert ((await command(6)) >> 24) == 0, "Unexpected engine fault"

    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 4)
    await Timer(1, unit="ns")
    assert int(dut.uio_oe.value) == 0
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 12)
    await command(2, expected=7)  # SRAM contents survive, validity does not.

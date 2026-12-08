# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0

import cocotb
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

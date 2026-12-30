# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0

import json
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer


async def host_frame(dut, word, bits=64):
    async def wait8():
        await ClockCycles(dut.clk, 8)
        await Timer(1, unit="ns")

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

    async def command(op, engine=0, address=0, data=0, expected=0):
        await host_frame(dut, (op << 56) | (engine << 48) | (address << 32) | data)
        response = await host_frame(dut, 0)
        assert response >> 56 == 0xA5
        assert (response >> 48) & 255 == expected, f"response={response:016x}"
        return response & 0xFFFFFFFF

    assert await command(0) == 0x504C0001
    await command(2, expected=7)
    await host_frame(dut, (1 << 56) | 0x10010101, bits=63)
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


PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
SPI_SCLK, SPI_MOSI, SPI_MISO, SPI_CS = (1 << pin for pin in range(4))
SPI_OUTPUTS = SPI_SCLK | SPI_MOSI | SPI_CS
SCL, SDA = 1, 2
I2C_LINES = SCL | SDA
ENGINE_0_RUNNING = 1 << 1


async def host_commands(dut, commands):
    # A frame shifts out the previous command's response. Drain with PING.
    words = [(op << 56) | (address << 32) | data for op, address, data in commands]
    await host_frame(dut, words[0])
    results = []
    for previous, word in zip(commands, [*words[1:], 0]):
        response = await host_frame(dut, word)
        assert response >> 48 == 0xA500, f"Host command {previous}: {response:016x}"
        results.append(response & 0xFFFFFFFF)
    return results


async def load_program(dut, program, tx, *, period_ps=25_000):
    cocotb.start_soon(Clock(dut.clk, period_ps, unit="ps").start())
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0xFF
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    await Timer(1, unit="ns")
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 12)
    await Timer(1, unit="ns")

    metadata = json.loads((PROGRAMS / f"{program}.json").read_text())
    image = (PROGRAMS / f"{program}.hex").read_text().split()
    words = [int(word, 16) for word in image[:metadata["words"]]]
    config = metadata["owner"] | (metadata["open_drain"] << 8)
    await host_commands(dut, [
        *((1, address, word) for address, word in enumerate(words)),
        (3, 0, config),
        *((7, 0, byte) for byte in tx),
    ])


async def run_program(dut, target, expected_rx):
    # Start observing before the host commits START. The complete transfer can
    # fit inside the following host response frame.
    observer = cocotb.start_soon(target)
    await host_commands(dut, [(4, 0, 0)])
    await observer
    reads = [(6, 0, 0)] + [(8, 0, 0)] * len(expected_rx)
    status, *rx = await host_commands(dut, reads)
    assert status >> 8 == len(expected_rx) << 8, f"Fault or incorrect FIFO levels: {status:08x}"
    assert status & 0x21 == 0, f"Engine still running or host framing error: {status:08x}"
    received = [word & 0xFF for word in rx]
    assert received == expected_rx, f"Host RX: expected {expected_rx}, got {received}"


async def sample_pins(dut):
    await ClockCycles(dut.clk, 1)
    await Timer(1, unit="ns")
    return int(dut.uio_out.value), int(dut.uio_oe.value)


async def spi_target(dut, *, cpol, cpha, reply, expected_mosi):
    # Start MISO low to make the first transition observable with this reply.
    bias = (0xFF & ~(SPI_SCLK | SPI_MISO)) | (SPI_SCLK if cpol else 0)
    dut.uio_in.value = bias
    saw_idle = selected = complete = False
    last_sclk, last_mosi = cpol, 0
    edges = bits = mosi_byte = 0

    for _ in range(2048):
        out, oe = await sample_pins(dut)
        if oe == 0:
            assert not selected, "SPI outputs released before CS deasserted"
            if complete:
                return
            continue
        assert oe == SPI_OUTPUTS, f"Unexpected SPI enables: {oe:02x}"
        sclk = bool(out & SPI_SCLK)
        mosi = bool(out & SPI_MOSI)
        if out & SPI_CS:
            assert sclk == cpol, "SPI SCLK must idle at CPOL"
            saw_idle = True
            if selected:
                assert edges == 16 and bits == 8, f"SPI transfer had {edges} edges and {bits} bits"
                assert mosi_byte == expected_mosi, (
                    f"SPI MOSI: expected {expected_mosi:02x}, got {mosi_byte:02x}"
                )
                selected, complete = False, True
                dut.uio_in.value = bias
        elif not selected:
            assert saw_idle and not complete and sclk == cpol, "Unexpected SPI select"
            selected = True
            if not cpha:
                dut.uio_in.value = bias | (SPI_MISO if reply & 0x80 else 0)
        elif sclk != last_sclk:
            edges += 1
            assert edges <= 16, "Extra SPI clock edge"
            leading = sclk != cpol
            if leading != cpha:
                assert mosi == last_mosi, "SPI MOSI changed on the sampling edge"
                mosi_byte = (mosi_byte << 1) | mosi
                bits += 1
            elif bits < 8:
                mask = 0x80 >> bits
                dut.uio_in.value = bias | (SPI_MISO if reply & mask else 0)
        last_sclk, last_mosi = sclk, mosi

    raise AssertionError("SPI did not complete and release its pins")


@cocotb.test()
async def test_spi_mode0(dut):
    await load_program(dut, "spi_mode0", [0xA6])
    target = spi_target(dut, cpol=0, cpha=0, reply=0x96, expected_mosi=0xA6)
    await run_program(dut, target, [0x96])


@cocotb.test()
async def test_spi_mode3(dut):
    await load_program(dut, "spi_mode3", [0xA6])
    target = spi_target(dut, cpol=1, cpha=1, reply=0x96, expected_mosi=0xA6)
    await run_program(dut, target, [0x96])


class I2cTarget:
    def __init__(self, dut):
        self.dut = dut
        self.controller_low = 0
        self.target_low = 0
        self.levels = I2C_LINES

    def update_bus(self):
        self.levels = I2C_LINES & ~(self.controller_low | self.target_low)
        self.dut.uio_in.value = 0xFC | self.levels

    async def sample(self):
        out, oe = await sample_pins(self.dut)
        assert not (out & oe & I2C_LINES), "I2C controller actively drove SDA or SCL high"
        self.controller_low = oe & ~out & I2C_LINES
        self.update_bus()

    async def edge(self, expected):
        for _ in range(2048):
            previous = self.levels
            await self.sample()
            changed = previous ^ self.levels
            if changed & SCL:
                event = "rise" if self.levels & SCL else "fall"
                if event == "rise":
                    assert not (changed & SDA), "I2C SDA changed with rising SCL"
            elif changed & SDA and self.levels & SCL:
                event = "STOP" if self.levels & SDA else "START"
            else:
                continue
            assert event == expected, f"I2C expected {expected}, saw {event}"
            return bool(self.levels & SDA)
        raise AssertionError(f"I2C timed out waiting for {expected}")

    def drive_sda(self, bit):
        assert not (self.levels & SCL), "I2C target must change SDA while SCL is low"
        self.target_low = 0 if bit else SDA
        self.update_bus()

    async def receive_byte(self, expected, field):
        value = 0
        for _ in range(8):
            value = (value << 1) | await self.edge("rise")
            await self.edge("fall")
        assert value == expected, f"I2C {field}: expected {expected:02x}, got {value:02x}"

        self.drive_sda(0)
        assert not await self.edge("rise"), "I2C target ACK must be low on ninth clock"
        assert not (self.controller_low & SDA), "I2C controller held SDA during target ACK"
        await self.edge("fall")
        self.drive_sda(1)

    async def send_byte(self, value):
        for shift in range(7, -1, -1):
            bit = (value >> shift) & 1
            self.drive_sda(bit)
            assert await self.edge("rise") == bit, "I2C read bit was altered on the bus"
            assert not (self.controller_low & SDA), "I2C controller drove SDA during target data"
            await self.edge("fall")
        self.drive_sda(1)
        assert await self.edge("rise"), "I2C controller must NACK the final read byte"
        await self.edge("fall")

    async def transaction(self, *, write=None, reply=None):
        await self.edge("START")
        await self.edge("fall")
        await self.receive_byte(0xA0, "address 0x50 + write")
        await self.receive_byte(0x10, "register")
        if reply is None:
            await self.receive_byte(write, "write data")
        else:
            assert await self.edge("rise"), "I2C SDA must be high before repeated START"
            await self.edge("START")
            await self.edge("fall")
            await self.receive_byte(0xA1, "address 0x50 + read")
            await self.send_byte(reply)
        assert not await self.edge("rise"), "I2C SDA must be low before STOP"
        await self.edge("STOP")
        assert int(self.dut.uo_out.value) & ENGINE_0_RUNNING, "I2C STOP must precede HALT"
        for _ in range(2048):
            await self.sample()
            assert self.levels == I2C_LINES, "I2C bus must stay idle after STOP"
            if not (int(self.dut.uo_out.value) & ENGINE_0_RUNNING):
                return
        raise AssertionError("I2C did not HALT")


@cocotb.test()
async def test_i2c_write(dut):
    await load_program(dut, "i2c_write_400k", [0xA0, 0x10, 0xA5])
    await run_program(dut, I2cTarget(dut).transaction(write=0xA5), [0])


@cocotb.test()
async def test_i2c_read(dut):
    await load_program(dut, "i2c_read_400k", [0xA0, 0x10, 0xA1])
    await run_program(dut, I2cTarget(dut).transaction(reply=0x96), [0x96, 0])


async def lane_command(dut, op, address=0, data=0, *, lane=0):
    await host_frame(dut, (op << 56) | (lane << 48) | (address << 32) | data)
    response = await host_frame(dut, 0)
    assert response >> 48 == 0xA500, f"Host command {op:02x} lane {lane}: {response:016x}"
    return response & 0xFFFFFFFF


async def load_lane(dut, program, lane, tx=()):
    metadata = json.loads((PROGRAMS / f"{program}.json").read_text())
    image = (PROGRAMS / f"{program}.hex").read_text().split()[:metadata["words"]]
    config = metadata["owner"] | (metadata["open_drain"] << 8)
    frames = [(1, address, int(word, 16)) for address, word in enumerate(image)]
    frames += [(3, 0, config), *((7, 0, byte) for byte in tx)]
    # Each response arrives with the next frame. Finish with a PING.
    words = [(op << 56) | (lane << 48) | (address << 32) | data for op, address, data in frames]
    await host_frame(dut, words[0])
    for word in [*words[1:], 0]:
        response = await host_frame(dut, word)
        assert response >> 48 == 0xA500, f"Loading {program}: {response:016x}"


async def wired_i2c_bus(dut, frames):
    """Join SDA pins 1 and 2 with pull-ups and decode the wires.

    Lane 0 is the controller on SCL 0 and SDA 1. Lane 1 is the device on SDA 2.
    """
    scl = sda = 1
    bits, device = [], []
    last_fall = 0
    cycle = 0
    while True:
        out, oe = await sample_pins(dut)
        assert not (out & oe & 7), "An I2C line was driven high"
        low = oe & ~out
        new_scl, new_sda = int(not low & 1), int(not low & 6)
        dut.uio_in.value = 0xF8 | new_scl | (6 if new_sda else 0)
        cycle += 1
        if scl and new_scl and sda != new_sda:
            frames.append("P" if new_sda else "S")
            bits, device = [], []
        elif new_scl and not scl:
            assert sda == new_sda, "SDA changed with rising SCL"
            bits.append(new_sda)
            device.append(int(bool(low & 4)))
            if len(bits) == 9:
                value = sum(bit << (7 - i) for i, bit in enumerate(bits[:8]))
                frames.append((value, "N" if bits[8] else "A", device[8]))
                bits, device = [], []
        elif scl and not new_scl:
            last_fall = cycle
        if (low & 4) and not (wired_i2c_bus.last_low & 4):
            assert cycle - last_fall <= 36, "Device drove SDA later than 900 ns after SCL fell"
        wired_i2c_bus.last_low = low
        scl, sda = new_scl, new_sda


wired_i2c_bus.last_low = 0


@cocotb.test()
async def test_i2c_controller_and_device(dut):
    """One engine is the I2C controller and the other is the device."""
    await i2c_controller_and_device(dut)


@cocotb.test()
async def test_i2c_controller_and_device_l1(dut):
    """Run both I2C lanes with L1 (early fetch) enabled."""
    await i2c_controller_and_device(dut, l1=True)


async def i2c_controller_and_device(dut, *, l1=False):
    cocotb.start_soon(Clock(dut.clk, 25, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0xFF
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 12)
    await Timer(1, unit="ns")

    async def controller(program, tx, replies):
        await load_lane(dut, program, 0, tx)
        frames.clear()
        await lane_command(dut, 4)
        for _ in range(40):
            if not (await lane_command(dut, 6)) & 1:
                break
        else:
            raise AssertionError("I2C controller did not HALT")
        status = await lane_command(dut, 6)
        assert status >> 24 == 0, f"I2C controller fault {status >> 24}"
        assert (status >> 16) & 0xFF == replies, f"I2C controller status {status:08x}"
        return [await lane_command(dut, 8) & 0xFF for _ in range(replies)]

    frames = []
    await load_lane(dut, "i2c_device", 1)
    if l1:
        for lane in (0, 1):
            await lane_command(dut, 0x0E, data=1, lane=lane)
            assert await lane_command(dut, 6, address=6, lane=lane) == 1
    cocotb.start_soon(wired_i2c_bus(dut, frames))
    await lane_command(dut, 4, lane=1)

    # The third item says whether the device pulled SDA low for the ninth bit.
    pointer = ["S", (0xA0, "A", 1), (0x10, "A", 1)]
    assert await controller("i2c_write_400k", [0xA0, 0x10, 0x9C], 1) == [0]
    assert frames == [*pointer, (0x9C, "A", 1), "P"], f"Write frames: {frames}"
    for _ in range(2):
        assert await controller("i2c_read_400k", [0xA0, 0x10, 0xA1], 2) == [0x9C, 0]
        assert frames == [*pointer, "S", (0xA1, "A", 1), (0x9C, "N", 0), "P"], f"Read frames: {frames}"
    # Address 0x51 belongs to nobody, so its write must be NACKed.
    assert await controller("i2c_write_400k", [0xA2, 0x10, 0x00], 1) == [1]
    assert frames == ["S", (0xA2, "N", 0), "P"], f"Wrong-address frames: {frames}"

    status = await lane_command(dut, 6, lane=1)
    assert status & 1 and status >> 24 == 0, f"I2C device stopped or faulted: {status:08x}"
    await lane_command(dut, 5, lane=1)
    assert not int(dut.uio_oe.value) & 4, "I2C device held SDA after host STOP"


@cocotb.test()
async def test_l1_fetch(dut):
    """Exercise the L1 host contract and observe cadence at the external pins."""
    cocotb.start_soon(Clock(dut.clk, 25, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0xff
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 12)
    await Timer(1, unit="ns")

    async def command(op, address=0, data=0, *, lane=0, status=0):
        await host_frame(dut, (op << 56) | (lane << 48) | (address << 32) | data)
        response = await host_frame(dut, 0)
        assert response >> 48 == 0xa500 | status, f"L1 host response {response:016x}"
        return response & 0xffffffff

    async def load(words):
        await host_commands(dut, [(13, 0, 0), (10, 0, 0),
                                  *((1, addr, word) for addr, word in words.items())])

    async def observe_run():
        cycle = None
        transitions = []
        previous = None
        for _ in range(1400):
            out, oe = await sample_pins(dut)
            if int(dut.uo_out.value) & ENGINE_0_RUNNING:
                cycle = 0 if cycle is None else cycle + 1
                if oe and out != previous:
                    transitions.append((cycle, out))
                    previous = out
            elif cycle is not None:
                assert oe == 0
                return cycle + 2, transitions  # Count START and the terminal edge.
        raise AssertionError("L1 run did not terminate")

    async def run(*, fault=0):
        observer = cocotb.start_soon(observe_run())
        await command(4)
        counts = await observer
        status = await command(6)
        assert status >> 24 == fault
        assert (status >> 16) & 255 == 0, "A speculative PUSH reached RX"
        return counts

    high, low, halt, push = 0x10010101, 0x10010001, 0, 0x80000000
    capabilities = await command(6, address=5)
    assert capabilities & 1
    assert await command(6, address=6) == 0
    # Bit 1 enables the symbol shifter where it exists, so probe a reserved bit.
    await command(0x0e, data=capabilities + 1, status=2)  # lowest unsupported mode bit
    await command(0x0e, address=1, data=1, status=2)
    await command(3, data=1)
    await load(dict(enumerate([high, low] * 16 + [halt])))
    legacy_cycles, legacy_edges = await run()
    assert legacy_edges == [(2 + 2*i, 1 - i % 2) for i in range(32)]
    await command(0x0e, data=1)
    assert await command(6, address=6) == 1
    assert await command(6, address=6, lane=1) == 0
    l1_cycles, l1_edges = await run()
    assert l1_edges == [(2 + i, 1 - i % 2) for i in range(32)]
    assert (legacy_cycles, l1_cycles) == (67, 35)
    dut._log.info("M RTL straight-line benchmark: START through HALT %d -> %d clocks, pin spacing 2 -> 1 clocks",
                  legacy_cycles, l1_cycles)

    # JMP NONZERO falls through with ISR reset. JMP to word 5 skips PUSH.
    await load(dict(enumerate([high, 0x55000005, low, 0x50000005, push, high, halt])))
    assert (await run())[1] == [(2, 1), (4, 0), (7, 1)]

    # DELAY 3, an immediately high WAIT on pin 1, and a scheduled WAIT_AT.
    await load(dict(enumerate([high, 0x60000003, low, 0x74800010, high, 0xb0000004, low, halt])))
    assert (await run())[1] == [(2, 1), (8, 0), (11, 1), (15, 0)]

    # Invalid speculative words fault only when the architectural path needs them.
    await load({0: high, 1: 0x50000003, 3: low, 4: halt})
    assert (await run())[1] == [(2, 1), (5, 0)]
    await load({0: high})
    assert await run(fault=2) == (4, [(2, 1)])

    # An empty PULL times out, and the prefetched PUSH must never retire.
    await load({0: high, 1: 0x90000008, 2: push})
    assert await run(fault=6) == (12, [(2, 1)])

    # Last-slot PUSH faults before any effects, with either mode.
    await load({0: 0x500000ff, 255: push})
    assert await run(fault=2) == (5, [])
    await command(0x0e)
    assert await run(fault=2) == (5, [])
    await command(0x0e, data=1)

    # STOP during a blocked PULL, then reload and obtain a fresh instruction.
    await load({0: high, 1: 0x907fffff, 2: push})
    await command(4)
    assert int(dut.uo_out.value) & ENGINE_0_RUNNING
    await command(0x0e, status=1)
    await command(4, status=1)
    await command(1, data=0, status=1)
    await command(13, status=1)
    await command(5)
    assert not (int(dut.uo_out.value) & ENGINE_0_RUNNING)
    assert int(dut.uio_oe.value) == 0
    await load({0: high, 1: halt, 2: push})
    assert await run() == (4, [(2, 1)])

    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 4)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 12)
    await Timer(1, unit="ns")
    assert await command(6, address=6) == 0


async def symbol_host(dut, op, address=0, data=0, *, lane=0, status=0):
    await host_frame(dut, (op << 56) | (lane << 48) | (address << 32) | data)
    response = await host_frame(dut, 0)
    assert response >> 48 == 0xa500 | status, f"Symbol host response {response:016x}"
    return response & 0xffffffff


async def capture_symbols(dut, *, bias=0):
    """Sample external pins every 25 ns, relative to externally visible START."""
    samples = []
    for _ in range(4500):
        pins, oe = await sample_pins(dut)
        running = int(dut.uo_out.value) & ENGINE_0_RUNNING
        if running or samples:
            samples.append((pins | (bias & ~oe), oe))
            if not running:
                assert oe == 0
                return samples
    raise AssertionError("Symbol program did not terminate")


async def start_symbol_capture(dut, *, bias=0):
    observer = cocotb.start_soon(capture_symbols(dut, bias=bias))
    await symbol_host(dut, 4)
    return await observer


def symbol_edges(samples):
    return [(cycle * 25, pins, oe) for cycle, (pins, oe) in enumerate(samples)
            if cycle == 0 or samples[cycle] != samples[cycle - 1]]


def symbol_decoder():
    # The same monitor is importable from RTL and gate-level runs in test/.
    import sys
    sys.path.insert(0, str(PROGRAMS.parent / "verification"))
    import symbol_pin_checks
    return symbol_pin_checks


@cocotb.test()
async def test_usb_ls_data0_tx(dut):
    await load_program(dut, "usb_ls_data0_tx", [])
    await symbol_host(dut, 0x0e, data=2)
    trace = symbol_edges(await start_symbol_capture(dut, bias=2))
    pid, payload, bit_ns, stuffed, se0_ns, j_ns = symbol_decoder().usb(trace)
    assert (pid, payload, bit_ns, stuffed, se0_ns, j_ns) == (0xc3, b"\xff\x7e", 675, 3, 1350, 675)
    assert await symbol_host(dut, 6) == 0
    dut._log.info("M simulation USB DATA0 PASS: SYNC, PID, CRC16, %d stuffed bits, "
                  "%d ns bit, %d ns SE0, %d ns J", stuffed, bit_ns, se0_ns, j_ns)


@cocotb.test()
async def test_eth10_tx_frame(dut):
    await load_program(dut, "eth10_tx_frame", [])
    await symbol_host(dut, 0x0e, data=3)
    trace = symbol_edges(await start_symbol_capture(dut))
    frame, half_ns, tail_ns = symbol_decoder().ethernet(trace)
    assert frame[:-4] == bytes.fromhex("ff ff ff ff ff ff 02 00 00 00 00 01 88 b5") + bytes(range(45)) + b"\0"
    assert half_ns == 50
    assert tail_ns == 300
    assert await symbol_host(dut, 6) == 0
    dut._log.info("M simulation Ethernet PASS: Manchester, PRE/SFD, %d-byte frame, FCS, "
                  "%d ns half-cell, %d ns TP_IDL positive hold", len(frame), half_ns, tail_ns)


async def reset_symbol_host(dut):
    cocotb.start_soon(Clock(dut.clk, 25, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0xff
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    await Timer(1, unit="ns")
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 12)
    await Timer(1, unit="ns")


async def load_symbol_words(dut, words):
    await host_commands(dut, [(13, 0, 0), (10, 0, 0),
                              *((1, addr, word) for addr, word in words.items())])


@cocotb.test()
async def test_symbol_divide_by_one(dut):
    await reset_symbol_host(dut)
    await symbol_host(dut, 3, data=3)
    words = [0xf3030103, 0xf4030203, 0xf7000001, 0xf8000011,
             0x44444444, 0xfffffffc, 0x10030303, 0]
    for l1, first in ((0, 10), (1, 7)):
        await symbol_host(dut, 0x0e, data=2 | l1)
        await load_symbol_words(dut, dict(enumerate(words)))
        samples = await start_symbol_capture(dut)
        expected = [(0, 0)] * first + [(1 + i % 2, 3) for i in range(17)]
        assert samples[:first + 17] == expected, f"divide-by-one or word boundary stretched a symbol (L1={l1})"
        assert samples[first + 17:first + 20] == [(1, 3), (1, 3), (3, 3)], "wrong resume PC or cadence"
        assert samples[-1] == (0, 0)
        assert await symbol_host(dut, 6) == 0
        assert await symbol_host(dut, 6, address=3) == 7
        assert await symbol_host(dut, 6, address=4) == 3  # stream event, PINS, HALT
        event = await symbol_host(dut, 0x0b)
        assert event == 0x01030100, f"wrong final stream pins/OE/data: {event:08x}"
        event_hi = await symbol_host(dut, 0x0c)
        assert (event_hi >> 4) & 15 == 1
        dut._log.info("M simulation divide-by-one L1=%d: 17 symbols, 1 clock (25 ns) across the word boundary", l1)


@cocotb.test()
async def test_symbol_host_faults_and_stop(dut):
    await reset_symbol_host(dut)
    assert await symbol_host(dut, 6, address=5) & 2
    assert await symbol_host(dut, 6, address=6) == 0
    await symbol_host(dut, 0x0e, data=await symbol_host(dut, 6, address=5) + 1, status=2)
    await symbol_host(dut, 3, data=1)

    async def faults(words, code, driven=0):
        await load_symbol_words(dut, words)
        samples = await start_symbol_capture(dut)
        assert await symbol_host(dut, 6) >> 24 == code
        assert sum(bool(oe) for _, oe in samples) == driven

    for word in (0xf3010101, 0xf4010101, 0xf5010101, 0xf6010101, 0xf7000001, 0xf8000001):
        await faults({0: word, 1: 0, 2: 0}, 1)

    await symbol_host(dut, 0x0e, data=2)
    assert await symbol_host(dut, 6, address=6) == 2
    assert await symbol_host(dut, 6, address=6, lane=1) == 0
    for word in (0xf3010201, 0xf7000000, 0xf7010001, 0xf8000000, 0xf8001001):
        await faults({0: word, 1: 0, 2: 0}, 1)
    await faults({0: 0xf3020202, 1: 0}, 3)
    await faults({0: 0xf3010101, 1: 0x500000fe, 254: 0xf8000001, 255: 0}, 2)
    await faults({0: 0xf3010101, 1: 0xf8000001, 3: 0}, 2)
    await faults({0: 0xf3010101, 1: 0xf8000011, 2: 0, 4: 0}, 2, driven=16)

    await load_symbol_words(dut, {0: 0xf3010101, 1: 0xf700ffff, 2: 0xf8000001, 3: 0, 4: 0})
    await symbol_host(dut, 4)
    assert (int(dut.uio_out.value), int(dut.uio_oe.value)) == (1, 1)
    await symbol_host(dut, 0x0e, data=3, status=1)
    assert await symbol_host(dut, 6, address=6) == 2
    await symbol_host(dut, 5)
    assert int(dut.uio_oe.value) == 0
    assert await symbol_host(dut, 6, address=4) == 0


@cocotb.test()
async def test_symbol_lane_independence(dut):
    await reset_symbol_host(dut)
    await symbol_host(dut, 3, data=1)
    await symbol_host(dut, 3, data=2, lane=1)
    await symbol_host(dut, 0x0e, data=2)
    await symbol_host(dut, 0x0e, data=3, lane=1)

    # Lane 0 stays active while lane 1 is written, read back and started.
    slow = [0xf3010101, 0xf700ffff, 0xf8000001, 0, 0]
    await load_symbol_words(dut, dict(enumerate(slow)))
    await symbol_host(dut, 4)
    fast = [0xf3020202, 0xf7000001, 0xf8000001, 0, 0]
    for address, word in enumerate(fast):
        await symbol_host(dut, 1, address, word, lane=1)
        assert await symbol_host(dut, 2, address, lane=1) == word

    async def observe_lane_one():
        lane_one = []
        for _ in range(1300):
            pins, oe = await sample_pins(dut)
            assert (pins & 1, oe & 1) == (1, 1)
            if int(dut.uo_out.value) & 4:
                lane_one.append((pins >> 1, oe >> 1))
            elif lane_one:
                return lane_one
        raise AssertionError("Lane 1 did not execute")

    observer = cocotb.start_soon(observe_lane_one())
    await symbol_host(dut, 4, lane=1)
    assert await observer == [(0, 0)] * 6 + [(1, 1)] * 3
    assert await symbol_host(dut, 6, lane=1) == 0
    await symbol_host(dut, 5)


@cocotb.test()
async def test_usb_36mhz_data0_tx(dut):
    # Even picosecond period for the 1 ps testbench timescale.
    period_ps = 27_778
    await load_program(dut, "usb_ls_data0_tx_36mhz", [], period_ps=period_ps)
    await symbol_host(dut, 0x0e, data=2)
    samples = await start_symbol_capture(dut, bias=2)
    trace = [(cycle * period_ps / 1000, pins, oe)
             for cycle, (pins, oe) in enumerate(samples)
             if cycle == 0 or samples[cycle] != samples[cycle - 1]]
    pid, payload, bit_ns, stuffed, se0_ns, j_ns = symbol_decoder().usb(trace)
    assert (pid, payload, stuffed) == (0xc3, b"\xff\x7e", 3)
    assert abs(bit_ns - 24 * period_ps / 1000) < 0.001
    assert abs(se0_ns - 2 * bit_ns) < 0.001
    assert abs(j_ns - bit_ns) < 0.001
    assert await symbol_host(dut, 6) == 0


async def usb_drive(dut, cells, *, period_ps=666_672):
    for line in cells:
        dut.uio_in.value = line
        await Timer(period_ps, unit="ps")
    dut.uio_in.value = 2


@cocotb.test()
async def test_usb_36mhz_raw_rx(dut):
    symbol_decoder()  # Also makes the wire fixtures importable from test/.
    from usb_ls_stimulus import data, symbols

    await load_program(dut, "usb_ls_rx_36mhz", [], period_ps=27_778)
    dut.uio_in.value = 2
    await symbol_host(dut, 0x0e, data=1)
    await symbol_host(dut, 4)
    packet = data(0xc3, b"\xff\x7e")
    cells, _ = symbols(packet)
    # Minimum two bits after SE0-to-J before the next SOP.
    ack, _ = symbols(b"\xd2")
    await usb_drive(dut, cells + [0, 0, 2, 2] + ack + [0, 0, 2])
    await ClockCycles(dut.clk, 48)
    expected = packet + b"\xd2"
    status, *received = await host_commands(dut, [(6, 0, 0)] + [(8, 0, 0)] * len(expected))
    assert status >> 16 == len(expected)
    assert status & 1 and int(dut.uio_oe.value) == 0
    assert bytes(word & 0xff for word in received) == expected
    await symbol_host(dut, 5)


@cocotb.test()
async def test_usb_36mhz_nak(dut):
    from fractions import Fraction
    from cocotb.utils import get_sim_time

    symbol_decoder()
    from usb_ls_stimulus import symbols, token
    from usb_ls_wire import reply

    period_ps = 27_778
    await load_program(dut, "usb_ls_nak_36mhz", [], period_ps=period_ps)
    dut.uio_in.value = 2
    await symbol_host(dut, 0x0e, data=3)
    await symbol_host(dut, 4)

    async def capture():
        trace = [(0, 2, 0)]
        for _ in range(1550):
            pins, oe = await sample_pins(dut)
            if oe or trace[-1][2]:
                state = (pins & oe) | (2 & ~oe)
                if (state, oe) != trace[-1][1:]:
                    # sample_pins waits 1 ns after the clock edge.
                    time = Fraction(int(get_sim_time(unit="ps")) - 1000, period_ps)
                    trace.append((time, state, oe))
        return trace

    monitor = cocotb.start_soon(capture())
    cells, _ = symbols(token(0x69, 42))
    start = Fraction(int(get_sim_time(unit="ps")), period_ps)
    await usb_drive(dut, cells + [0, 0, 2])
    turnaround = reply(await monitor, 24, start + (len(cells) + 2) * 24, b"\x5a")
    dut._log.info("USB 36 MHz NAK turnaround %.3f clocks", float(turnaround))
    status = await symbol_host(dut, 6)
    assert status >> 8 == 0 and status & 1
    await symbol_host(dut, 5)


@cocotb.test()
async def test_usb_36mhz_enumerate(dut):
    import sys

    symbol_decoder()
    sys.path.insert(0, str(PROGRAMS.parent / "tools"))
    from usb_ls_enumerate_rtl import enumeration

    await enumeration(dut, host_frame)

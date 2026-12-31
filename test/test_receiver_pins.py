"""Receiver tests that use only the chip's pins, so they also run on the finished layout.

Expected data comes from the independent wire judges, not from the cycle model.
"""
import cocotb
from cocotb.triggers import ClockCycles, RisingEdge, Timer
from cocotb.clock import Clock

from test_receiver import command, value
from receiver_checks import capture_header, packed, program
from receiver_judge import ieee8023, private_nrz, usb_low_speed
from receiver_wire import USB_CELL_NS, bits_lsb, ethernet, ethernet_frame, invented, usb
from plasm import decode


async def running(dut, lane, wanted, limit):
    for _ in range(limit):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if bool(value(dut.uo_out) & (2 << lane)) == wanted:
            return
    raise AssertionError(f"lane {lane} running never became {wanted}")


async def play(dut, lane, wave):
    await running(dut, lane, True, 20000)
    last = 0
    for time, pins in wave[1:]:
        time_ps = round(time * 1000)
        await Timer(time_ps - last, unit="ps")
        dut.uio_in.value = pins
        last = time_ps
    await running(dut, lane, False, 40000)


async def receive(dut, name, wave, bits, *, entry="", mode=4, msb=False, expected=1, lane=0):
    words, listing = program(name)
    words = list(words)
    if entry:
        words[0] = 0x50000000 | listing["symbols"][entry]
    header = capture_header(words, listing["symbols"].get(entry, 0))
    window = decode(words[header], receiver=True)["window"]
    dut.uio_in.value = wave[0][1]
    await command(dut, 0x0d, lane=lane)
    for i, word in enumerate(words):
        if not header < i <= header + window:
            await command(dut, 1, address=i, data=word, lane=lane)
    await command(dut, 3, data=3 if name == "usb_ls_packet_rx" else 1, lane=lane)
    await command(dut, 0x0e, data=mode, lane=lane)
    assert await command(dut, 6, address=6, lane=lane) == mode
    stimulus = cocotb.start_soon(play(dut, lane, wave))
    await command(dut, 4, lane=lane)
    await stimulus
    await Timer(1, unit="ns")
    got = (await command(dut, 8, lane=lane)) & 255
    assert got == expected, (name, entry, got, expected)
    if bits is not None:
        capture = packed(bits, msb)
        for i, word in enumerate(capture, header + 1):
            assert await command(dut, 2, address=i, lane=lane) == word, (name, entry, i)
        if len(capture) < window:
            # Nothing may be written past the end of the packet.
            await command(dut, 2, address=header + 1 + len(capture), status=7, lane=lane)
    assert await command(dut, 2, address=header + 1 + window, lane=lane) == 0x80000000
    await command(dut, 3, data=0, lane=lane)


async def initialize(dut):
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    clock = cocotb.start_soon(Clock(dut.clk, 25, unit="ns").start())
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 10)
    await Timer(1, unit="ns")
    assert await command(dut, 6, address=5) == 7
    return clock


@cocotb.test()
async def test_receiver_ethernet(dut):
    clock = await initialize(dut)
    for ping, mode, lane in [(False, 4, 0), (True, 7, 1)]:
        frame = ethernet_frame(ping)
        wave = ethernet(frame, origin=1103.375, jitter=8, seed=3)
        assert ieee8023(wave) == frame
        await receive(dut, "eth10_rx", wave, bits_lsb(frame), mode=mode, lane=lane)
    await receive(dut, "eth10_rx", ethernet(frame, origin=1103.375, defect="bad_crc"),
                  None, expected=0)
    clock.cancel()


@cocotb.test()
async def test_receiver_usb(dut):
    clock = await initialize(dut)
    # Sender clocks 1.2% slow and fast, inside the 1.5% USB allows, so tracking must work.
    for kind, mode, lane, rate in [("token", 4, 0, 1), ("data", 6, 1, 1.012),
                                   ("data", 4, 0, 0.988), ("ack", 7, 0, 1)]:
        wave = usb(kind, origin=1107.625, jitter=100, seed=4, period=USB_CELL_NS * rate)
        # The judge reads at the ideal rate, so it gets the same packet at that rate.
        _, bits = usb_low_speed(usb(kind, origin=1107.625, seed=4))
        await receive(dut, "usb_ls_packet_rx", wave, bits, entry=kind, mode=mode, lane=lane,
                      expected=1 if bits else 0)
    await receive(dut, "usb_ls_packet_rx", usb("data", origin=1106.375, defect="bad_crc"),
                  None, entry="data", expected=0)
    clock.cancel()


@cocotb.test()
async def test_receiver_invented_protocol(dut):
    clock = await initialize(dut)
    wave = invented(origin=1101.25, jitter=10, seed=2)
    await receive(dut, "invented_rx", wave, private_nrz(wave), msb=True, expected=33)
    clock.cancel()

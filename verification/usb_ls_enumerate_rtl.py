"""Cocotb pin adapter for the two EP0 enumeration schedules."""
from fractions import Fraction

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Event, First, ReadOnly, Timer, ValueChange
from cocotb.utils import get_sim_time

from usb_ls_enumerate import ControlEndpoint
from usb_ls_enumerate_cases import RESET, original_exchanges, second_exchanges
from usb_ls_stimulus import BIT, J
from usb_ls_wire import reply

PERIOD_PS = 27_778


class RtlWire:
    def __init__(self, dut):
        self.dut = dut
        self.host_line = J
        self.trace = None
        self.origin = 0
        self.eop = 0
        self.stopped = Event()

    def propagate(self):
        oe = int(self.dut.uio_oe.value)
        physical = (int(self.dut.uio_out.value) & oe) | (self.host_line & ~oe)
        self.dut.uio_in.value = physical

    async def monitor(self):
        while not self.stopped.is_set():
            await First(ValueChange(self.dut.uio_out), ValueChange(self.dut.uio_oe),
                        self.stopped.wait())
            await ReadOnly()
            if self.trace is not None:
                oe = int(self.dut.uio_oe.value) & 3
                line = (int(self.dut.uio_out.value) & oe) | (self.host_line & ~oe)
                if (line, oe) != self.trace[-1][1:]:
                    time = Fraction(int(get_sim_time(unit="ps")) - self.origin, PERIOD_PS)
                    assert not oe or time >= self.eop, "device drove during a host packet"
                    self.trace.append((time, line, oe))
            # Apply ideal pad readback well before the next core sampling edge.
            await Timer(1, unit="ps")
            self.propagate()

    async def transfer(self, edges, end, *, on_reset=None):
        self.origin = int(get_sim_time(unit="ps"))
        self.eop = edges[-1][0]
        self.trace = [(0, J, 0)]
        previous = 0
        for time, level in edges:
            if time > previous:
                await Timer((time - previous) * PERIOD_PS, unit="ps")
            self.host_line = level
            self.propagate()
            previous = time
        if on_reset is not None:
            await on_reset()
        remaining = self.origin + end * PERIOD_PS - int(get_sim_time(unit="ps"))
        assert remaining > 0, "management host exceeded bus reset recovery interval"
        await Timer(remaining, unit="ps")
        trace, self.trace = self.trace, None
        return trace


async def enumeration(dut, host_frame):
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = J
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, PERIOD_PS, unit="ps").start())
    await ClockCycles(dut.clk, 10)
    await Timer(1, unit="ns")
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 12)
    await Timer(1, unit="ns")

    endpoint = ControlEndpoint()
    wire = RtlWire(dut)
    monitor = cocotb.start_soon(wire.monitor())

    async def frames(generator):
        raw = None
        while True:
            try:
                word = generator.send(raw)
            except StopIteration:
                return
            raw = await host_frame(dut, word)

    async def reset_session():
        await frames(endpoint.reset())

    try:
        await frames(endpoint.load())
        for exchanges, address in ((original_exchanges, 42), (second_exchanges, 6)):
            turnarounds = []
            for edges, end, expected in exchanges():
                is_reset = edges == RESET
                trace = await wire.transfer(edges, end, on_reset=reset_session if is_reset else None)
                turnaround = reply(trace, BIT, edges[-1][0], expected)
                if turnaround is not None:
                    turnarounds.append(turnaround)
                flags = int(dut.uo_out.value)
                assert flags & 0x9e == 0x06, f"unexpected host/lane status pins {flags:02x}"
                if not is_reset:
                    await frames(endpoint.service(flags))
            assert endpoint.configured and endpoint.address == address
            dut._log.info("EP0 address %d: %d replies, %.3f–%.3f core clocks",
                          address, len(turnarounds), float(min(turnarounds)), float(max(turnarounds)))
    finally:
        # End the monitor normally. Awaiting it also reports any failure it saw.
        wire.stopped.set()
        await monitor

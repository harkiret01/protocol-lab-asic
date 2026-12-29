"""Sampled-clock stimulus and digital loopback for waveform contracts."""

from bisect import bisect_right
from itertools import product

from plproof_contracts import order


def scenarios(spec):
    protocol = spec["protocol"]
    nominal = {"name": "frame"}
    if protocol == "uart_tx":
        yield nominal
        yield {"name": "empty TX FIFO", "fault": 6, "last": 0}
    elif protocol == "uart_rx":
        for start, period in product(inclusive(spec["start"]), inclusive(spec["period"])):
            yield dict(nominal, start=start, period=period, last=start + period * 9)
            yield {"name": "bad stop", "status": 1, "start": start, "period": period,
                   "last": start + period * 9}
        for start in inclusive(spec["start"]):
            yield {"name": "false start", "status": 2, "start": start, "last": start + spec["glitch"]}
        yield {"name": "no start", "fault": 4, "last": 0}
    elif protocol == "heldout":
        for start in inclusive(spec["start"]):
            for data in range(256):
                last = start + 7 * spec["pulse_low"] + 8 * spec["pulse_high"][0]
                last += (spec["pulse_high"][1] - spec["pulse_high"][0]) * bin(data).count("1")
                yield dict(nominal, start=start, data=data, last=last)
            yield {"name": "missing first pulse", "fault": 4, "last": 0}
            yield {"name": "missing fourth pulse", "start": start, "data": 0x5a, "pulses": 3,
                   "last": start + 240, "fault": 4}
            yield {"name": "stuck high", "start": start, "stuck": True, "last": start, "fault": 4}
    elif protocol in ("spi", "i2c_write", "i2c_read", "i2c_device"):
        yield from BUS_SCENARIOS[protocol](spec)
    else:
        yield nominal


def inclusive(bounds):
    return range(bounds[0], bounds[1] + 1)


class Peer:
    """Input edges are tagged at the clock on which the engine samples them."""

    def __init__(self, spec, bdd, tx, data, case):
        self.spec, self.bdd, self.tx, self.data, self.case = spec, bdd, tx, data, case
        self.bias = spec.get("bias", 0)
        self.loopback = spec.get("loopback", 0)
        self.delay = spec.get("feedback_latency", 3)
        self.samples = sorted(self.waveform().items())
        self.edges = [time for time, _ in self.samples]
        self.initial = ()

    def waveform(self):
        case = self.case
        if "start" not in case:
            return {}
        start = case["start"]
        if self.spec["protocol"] == "uart_rx":
            if case.get("status") == 2:
                return {start: 0, start + self.spec["glitch"]: 1}
            frame = (0, *order((self.data,), lsb=True), int(case["name"] != "bad stop"))
            return {start + i * case["period"]: bit for i, bit in enumerate(frame)}
        wave = {}
        if case.get("stuck"):
            return {start: 1}
        for bit in order((case["data"],))[:case.get("pulses", 8)]:
            high, low = self.spec["pulse_high"], self.spec["pulse_low"]
            wave[start] = 1
            start += high[bit]
            wave[start] = 0
            start += low
        return wave

    def external(self, cycle):
        index = bisect_right(self.edges, cycle)
        level = self.samples[index - 1][1] if index else self.bias & 1
        return (self.bias & ~1) | level, self.edges[index] if index < len(self.edges) else None

    def advance(self, state, cycle, pins, oe):
        """Return (peer state, digital bus levels included in feedback)."""
        pad = (pins & oe) | (self.bias & ~oe)
        return state, pad

    def wake(self, state):
        return None


BUS_SCENARIOS = {}
PEERS = {}

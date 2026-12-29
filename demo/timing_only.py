"""A separate comparison that ignores payload values but retains timing rules."""

import re

from plproof_bus import I2CJudge, SPIJudge
from plproof_contracts import Grid, JUDGES, Pulses
from plprove import prove


class UARTTiming(Grid):
    def require(self, obs, label, value, expected=True):
        if not re.fullmatch(r"pin 0 cell [1-8]", label):
            super().require(obs, label, value, expected)


SPI_PAYLOAD = re.compile(
    r"SPI pin 1 (?:first-bit launch|bit \d+(?: launch window)?|final bit hold)|RX push 0"
)


class SPITiming(SPIJudge):
    def require(self, obs, label, value, expected=True):
        if not SPI_PAYLOAD.fullmatch(label):
            super().require(obs, label, value, expected)


class NeoPixelTiming(Pulses):
    def datum_window(self, obs, label, width, datum, ranges):
        allowed = any(lo <= width <= hi for lo, hi in ranges)
        self.require(obs, f"{label}: {width} clocks outside both allowed ranges", allowed)


class I2CTiming(I2CJudge):
    def require(self, obs, label, value, expected=True):
        if not re.fullmatch(r"I2C pin 1 (?:wire|master drive) slot \d+|RX push 0", label):
            super().require(obs, label, value, expected)


TIMING_JUDGES = {
    "uart_tx": UARTTiming,
    "spi": SPITiming,
    "ws2812b": NeoPixelTiming,
    "i2c_write": I2CTiming,
}


def check_timing(words, spec):
    """Use the same input set and proof engine with a separate judge.

    The worker handles one request at a time. Restore the protocol judge even
    when a timing run raises, so it cannot affect the full-contract verdict.
    """
    protocol = spec["protocol"]
    original = JUDGES[protocol]
    JUDGES[protocol] = TIMING_JUDGES[protocol]
    try:
        return prove(words, dict(spec, scope="Timing and framing over the contract input set; payload values omitted."))
    finally:
        JUDGES[protocol] = original

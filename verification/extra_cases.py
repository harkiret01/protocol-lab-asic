"""Bounded test input sets and controlled mutations for the extra protocols."""
from dataclasses import replace

import named_extras as judge
from extra_programs import dshot600, dshot_packet, hc595_chain, i2s_tx


def no_peer():
    return lambda cycle, bus, pins, oe: (0, 0)


def extra_cases(Run):
    dshot = dshot600()
    for throttle, telemetry in ((0, 0), (48, 0), (1000, 1), (2047, 1)):
        tx = tuple(dshot_packet(throttle, telemetry))
        case = Run(f"dshot600_{throttle}_{telemetry}", "dshot600", dshot, no_peer,
                   lambda pins, t=throttle, r=telemetry: judge.dshot(pins, t, r),
                   tx=tx, bias=0, limit=6000, match_artifacts=True)
        yield case
        if throttle == 1000:
            yield replace(case, name=case.name+"_checksum", tx=(tx[0], tx[1] ^ 1),
                          reject="DShot checksum")
            yield replace(case, name=case.name+"_pulse",
                          source=dshot.replace("WAIT_AT 23", "WAIT_AT 29").replace("COMMIT_AT 27", "COMMIT_AT 21"),
                          match_artifacts=False, reject="DShot600 high width")

    i2s = i2s_tx()
    for left, right in ((0, 0xffff), (0x8000, 0x7fff), (0x96a5, 0x6996)):
        tx = (*left.to_bytes(2, "big"), *right.to_bytes(2, "big"))
        case = Run(f"i2s_tx_{left:04x}_{right:04x}", "i2s_tx", i2s, no_peer,
                   lambda pins, e=(left, right): judge.i2s(pins, e),
                   tx=tx, owner=7, bias=4, limit=1600, match_artifacts=True)
        yield case
        if left == 0x96a5:
            yield replace(case, name=case.name+"_ws",
                          source=i2s.replace("STAGE 5, 4, 5", "STAGE 1, 0, 1"),
                          match_artifacts=False, reject="I2S WS one-bit lead")
            yield replace(case, name=case.name+"_bit_order", source=i2s.replace("OUT MSB, 1", "OUT LSB, 1"),
                          match_artifacts=False, reject="I2S stereo data")

    hc595 = hc595_chain()
    for far, near in ((0, 255), (255, 0), (0x96, 0x69)):
        case = Run(f"hc595_chain_{far:02x}_{near:02x}", "hc595_chain", hc595, no_peer,
                   lambda pins, e=(far, near): judge.hc595(pins, e),
                   tx=(far, near), owner=7, bias=0, limit=800, match_artifacts=True)
        yield case
        if far == 0x96:
            yield replace(case, name=case.name+"_bit_order", source=hc595.replace("OUT MSB, 1", "OUT LSB, 1"),
                          match_artifacts=False, reject="74HC595 chain shift order")
            yield replace(case, name=case.name+"_latch",
                          source=hc595.replace("STAGE 4, 4, 4", "STAGE 4, 0, 4"),
                          match_artifacts=False, reject="74HC595 clock spacing or storage pulses")

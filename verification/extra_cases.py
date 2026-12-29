"""Bounded test input sets and controlled mutations for the extra protocols."""
from dataclasses import replace

import named_extras as judge
from extra_programs import (dali_forward, dshot600, dshot_packet, dmx512_tx, hc595_chain, hd44780_write, i2s_tx,
                            lin_master, lin_payload, midi_note, modbus_request, modbus_rtu,
                            sent_fast, servo_pwm, wiegand26)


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

    for width in (1000, 1500, 2000):
        source = servo_pwm(width)
        case = Run(f"servo_pwm_{width}", "servo_pwm", source, no_peer,
                   lambda pins, w=width: judge.servo(pins, w), bias=0,
                   limit=900_000, match_artifacts=(width == 1500))
        yield case
        if width == 1500:
            yield replace(case, name=case.name+"_period",
                          source=source.replace("WAIT_AT 739900", "WAIT_AT 699900"),
                          match_artifacts=False, reject="Servo refresh period")

    for facility, card in ((0x12, 0x3456), (0, 0), (255, 65535)):
        source = wiegand26(facility, card)
        case = Run(f"wiegand26_{facility:02x}_{card:04x}", "wiegand26", source, no_peer,
                   lambda pins, f=facility, c=card: judge.wiegand(pins, f, c),
                   owner=3, open_drain=3, limit=530_000, match_artifacts=(facility == 0x12))
        yield case
        if facility == 0x12:
            old = source.splitlines()[3]
            new = "STAGE 3, 2, 3" if old == "STAGE 3, 1, 3" else "STAGE 3, 1, 3"
            yield replace(case, name=case.name+"_parity", source=source.replace(old, new, 1),
                          match_artifacts=False, reject="Wiegand parity")

    source = hd44780_write()
    for command, char in ((0x80, 0x41), (0xa7, 0), (0xe7, 255)):
        case = Run(f"hd44780_write_{command:02x}_{char:02x}", "hd44780_write", source, no_peer,
                   lambda pins, c=command, v=char: judge.lcd(pins, c, v),
                   tx=(command, char), owner=63, bias=0, limit=6000, match_artifacts=True)
        yield case
        if command == 0x80:
            yield replace(case, name=case.name+"_short_pulse",
                          source=source.replace("PINS 2, 2, 2\nDELAY 40", "PINS 2, 2, 2\nDELAY 8"),
                          match_artifacts=False, reject="LCD enable high")
            yield replace(case, name=case.name+"_short_execution_gap",
                          source=source.replace("DELAY 2400", "DELAY 1600"),
                          match_artifacts=False, reject="LCD instruction execution gap")

    for address, value in ((1, 0x20), (0, 0), (0xff, 0xff)):
        source = dali_forward(address, value)
        case = Run(f"dali_forward_{address:02x}_{value:02x}", "dali_forward", source, no_peer,
                   lambda pins, a=address, v=value: judge.dali(pins, a, v),
                   bias=1, limit=750_000, match_artifacts=(address == 1))
        yield case
        if address == 1:
            yield replace(case, name=case.name+"_short_stop",
                          source=source.replace("DELAY 66668", "DELAY 50000"),
                          match_artifacts=False, reject="DALI stop/idle length")

    for status, data, tick in ((0, (1, 2, 3, 4, 5, 6), 120), (15, (0,)*6, 120),
                               (0, (15,)*6, 120), (5, (10, 5, 10, 5, 10, 5), 3600)):
        source = sent_fast(status, data, tick)
        case = Run(f"sent_fast_{status}_{data[0]}_{tick}", "sent_fast", source, no_peer,
                   lambda pins, s=status, d=data, t=tick: judge.sent(pins, s, d, t*25),
                   bias=1, limit=1_048_000, match_artifacts=(data[0] == 1))
        yield case
        if data[0] == 1:
            lines = source.splitlines()
            lines[-5] = f"COMMIT_AT {int(lines[-5].split()[1])+tick}"
            yield replace(case, name=case.name+"_crc", source="\n".join(lines),
                          match_artifacts=False, reject="SENT CRC")

    source = lin_master()
    for identifier, data in ((0, b"\0\0"), (0x12, b"\0\xff"), (0x3b, b"\xff\xff"),
                             (0x01, b"\x3e\x00")):
        tx = lin_payload(identifier, data)
        case = Run(f"lin_master_{identifier:02x}_{data.hex()}", "lin_master", source, no_peer,
                   lambda pins, i=identifier, d=data: judge.lin(pins, i, d),
                   tx=tx, bias=1, limit=160_000, match_artifacts=True)
        yield case
        if identifier == 0x12:
            yield replace(case, name=case.name+"_checksum", tx=(*tx[:-1], tx[-1]^1),
                          reject="LIN enhanced checksum")
            yield replace(case, name=case.name+"_pid", tx=(tx[0], tx[1]^64, *tx[2:]),
                          reject="LIN PID parity")

    source = dmx512_tx()
    for values in ((0, 255), (255, 0), (0x96, 0x69)):
        case = Run(f"dmx512_tx_{values[0]:02x}_{values[1]:02x}", "dmx512_tx", source, no_peer,
                   lambda pins, v=values: judge.dmx512(pins, v), tx=(0, *values),
                   owner=3, bias=1, limit=55_000, match_artifacts=True)
        yield case
        if values[0] == 0:
            yield replace(case, name=case.name+"_short_mark",
                          source=source.replace("WAIT_AT 640", "WAIT_AT 320"),
                          match_artifacts=False, reject="DMX mark after break")
            yield replace(case, name=case.name+"_start_code",
                          tx=(0x17, *values), reject="DMX start code")

    source = midi_note()
    for channel, key, velocity in ((0, 60, 64), (15, 127, 127), (2, 0, 0)):
        tx = (0x90+channel, key, velocity)
        case = Run(f"midi_note_{channel}_{key}_{velocity}", "midi_note", source, no_peer,
                   lambda pins, c=channel, k=key, v=velocity: judge.midi(pins, c, k, v),
                   tx=tx, bias=1, limit=43_000, match_artifacts=True)
        yield case
        if channel == 0:
            yield replace(case, name=case.name+"_status",
                          tx=(0x80+channel, *tx[1:]), reject="MIDI Note On payload")

    source = modbus_rtu()
    for address, register, count in ((1, 0, 1), (247, 65411, 125), (17, 107, 3)):
        tx = modbus_request(address, register, count)
        case = Run(f"modbus_rtu_{address}_{register}_{count}", "modbus_rtu", source, no_peer,
                   lambda pins, a=address, r=register, c=count: judge.modbus(pins, a, r, c),
                   tx=tx, owner=3, bias=1, limit=360_000, match_artifacts=True)
        yield case
        if address == 1:
            yield replace(case, name=case.name+"_crc", tx=(*tx[:7], tx[7]^1), reject="Modbus CRC")
            yield replace(case, name=case.name+"_short_gap",
                          source=source.replace("DELAY 80209", "DELAY 80100"),
                          match_artifacts=False, reject="Modbus t3.5")

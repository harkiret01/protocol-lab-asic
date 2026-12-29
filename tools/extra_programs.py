"""Additional firmware-only protocol examples at 40 MHz."""


def dshot600():
    return """; DShot600 on pin0. TX FIFO contains a complete MSB-first packet.
PINS 1, 0, 1
DELAY 2000
LDI Y, 2
MARK
byte:
PULL 20000
LDI X, 8
bit:
STAGE 1, 1, 1
COMMIT_AT 17
WAIT_AT 23
OUT MSB, 0
STAGE 1, 0, 1
COMMIT_AT 27
JMP LOOP, bit
JMP YLOOP, byte
DELAY 2000
HALT
"""


def dshot_packet(throttle, telemetry):
    if not 0 <= throttle < 2048 or telemetry not in (0, 1):
        raise ValueError("DShot throttle or telemetry out of range")
    command = throttle*2 + telemetry
    checksum = (command ^ (command >> 4) ^ (command >> 8)) & 15
    return (16*command + checksum).to_bytes(2, "big")


def i2s_tx():
    rise = "STAGE 1, 1, 1\nCOMMIT_AT 20\n"
    fall = "STAGE 1, 0, 1\nCOMMIT_AT 20\n"
    bit = "OUT MSB, 1\n" + rise
    code = ("; I2S SCK0/SD1/WS2. TX FIFO left high/low, right high/low.\n"
            "; Prime WS before one dummy clock. Flip WS on the falling edge\n"
            "; one SCK before the following word's MSB is sampled.\n"
            "PINS 7, 4, 7\nMARK\nSTAGE 4, 0, 4\nCOMMIT_AT 20\n" + rise + fall)
    for channel, next_ws in (("left", 4), ("right", 0)):
        code += (f"PULL 20000\nLDI X, 8\n{channel}_high:\n" + bit + fall
                 + f"JMP LOOP, {channel}_high\nPULL 20000\nLDI X, 6\n{channel}_low:\n"
                 + bit + fall + f"JMP LOOP, {channel}_low\n" + bit
                 + f"STAGE 5, {next_ws}, 5\nCOMMIT_AT 20\n" + bit + fall)
    return code + "HALT\n"


def hc595_chain():
    return """; Two 74HC595s. SHCP0/DS1/STCP2. TX [farther byte, nearer byte].
PINS 7, 0, 7
LDI Y, 2
MARK
byte:
PULL 20000
LDI X, 8
bit:
OUT MSB, 1
STAGE 1, 1, 1
COMMIT_AT 20
STAGE 1, 0, 1
COMMIT_AT 20
JMP LOOP, bit
JMP YLOOP, byte
STAGE 4, 4, 4
COMMIT_AT 20
STAGE 4, 0, 4
COMMIT_AT 20
HALT
"""


def emit_extras(emit):
    emit("dshot600", dshot600(), owner=1, open_drain=0, tx_bytes=2, rx_bytes=0,
         protocol="DShot600 unidirectional transmit", tx_example=list(dshot_packet(1000, 0)))
    emit("i2s_tx", i2s_tx(), owner=7, open_drain=0, tx_bytes=4, rx_bytes=0,
         protocol="I2S 16-bit stereo transmit", sck_hz=1_000_000,
         tx_example=[0x80, 0x00, 0x7f, 0xff])
    emit("hc595_chain", hc595_chain(), owner=7, open_drain=0, tx_bytes=2, rx_bytes=0,
         protocol="74HC595 two-stage shift and storage latch", shift_hz=1_000_000,
         tx_example=[0x96, 0x69])

    emit("servo_pwm", servo_pwm(1500), owner=1, open_drain=0, tx_bytes=0, rx_bytes=0,
         protocol="RC servo PWM", pulse_us=1500, period_us=20000)
    emit("wiegand26", wiegand26(0x12, 0x3456), owner=3, open_drain=3, tx_bytes=0, rx_bytes=0,
         protocol="Wiegand H10301 26-bit reader", facility=0x12, card=0x3456)
    emit("hd44780_write", hd44780_write(), owner=63, open_drain=0, tx_bytes=2, rx_bytes=0,
         protocol="HD44780 write in initialized 4-bit mode", tx_example=[0x80, 0x41])
    emit("dali_forward", dali_forward(0x01, 0x20), owner=1, open_drain=0, tx_bytes=0, rx_bytes=0,
         protocol="DALI forward frame", address=1, data=0x20)
    emit("sent_fast", sent_fast(0, (1, 2, 3, 4, 5, 6)), owner=1, open_drain=0,
         tx_bytes=0, rx_bytes=0, protocol="SAE J2716 SENT fast-channel sensor",
         status=0, data=[1, 2, 3, 4, 5, 6], tick_ns=3000)

    emit("lin_master", lin_master(), owner=1, open_drain=0, tx_bytes=5, rx_bytes=0,
         protocol="LIN master publishes two-byte unconditional frame", baud=19_200,
         tx_example=list(lin_payload(0x12, b"\x00\xff")))
    emit("dmx512_tx", dmx512_tx(), owner=3, open_drain=0, tx_bytes=3, rx_bytes=0,
         protocol="DMX512-A null start code with two slots", baud=250_000,
         tx_example=[0, 0, 255])
    emit("midi_note", midi_note(), owner=1, open_drain=0, tx_bytes=3, rx_bytes=0,
         protocol="MIDI 1.0 three-byte Note On transmit", baud=31_250,
         tx_example=[0x90, 0x3c, 0x40])
    emit("modbus_rtu", modbus_rtu(), owner=3, open_drain=0, tx_bytes=8, rx_bytes=0,
         protocol="Modbus RTU read holding registers request", baud=19_200,
         tx_example=list(modbus_request(1, 0, 1)))


def servo_pwm(width_us):
    if not 1000 <= width_us <= 2000:
        raise ValueError("servo example supports 1000 through 2000 us")
    width = width_us*40
    return f"""; Two positive RC servo pulses on pin0, leading edges 20 ms apart.
PINS 1, 0, 1
LDI X, 2
MARK
pulse:
STAGE 1, 1, 1
COMMIT_AT 100
STAGE 1, 0, 1
COMMIT_AT {width}
JMP LOOP, next
HALT
next:
WAIT_AT {800000-width-100}
JMP pulse
"""


def wiegand26(facility, card):
    if not 0 <= facility < 256 or not 0 <= card < 65536:
        raise ValueError("Wiegand-26 facility or card number out of range")
    data = f"{facility:08b}{card:016b}"
    even = data[:12].count("1") % 2
    odd = 1 - data[12:].count("1") % 2
    code = ["; Open-drain Wiegand: D0 pin0, D1 pin1, drive one line per pulse.",
            "PINS 3, 3, 3", "MARK"]
    for bit in f"{even}{data}{odd}":
        code += [f"STAGE 3, {1 if bit == '1' else 2}, 3", "COMMIT_AT 18000",
                 "STAGE 3, 3, 3", "COMMIT_AT 2000"]
    return "\n".join(code+["HALT"])


def hd44780_write():
    return """; 4-bit mode, already initialized. RS0/E1/D4..D7 pins2..5.
; Tie LCD R/W low. FIFO [Set DDRAM Address command, character byte].
PINS 63, 0, 63
LDI Y, 2
byte:
PULL 40000
LDI X, 2
nibble:
OUT MSB, 5
OUT MSB, 4
OUT MSB, 3
OUT MSB, 2
DELAY 40
PINS 2, 2, 2
DELAY 40
PINS 2, 0, 2
DELAY 40
JMP LOOP, nibble
DELAY 2400
PINS 1, 1, 1
JMP YLOOP, byte
HALT
"""


def dali_forward(address, data):
    if not all(0 <= value < 256 for value in (address, data)):
        raise ValueError("DALI forward bytes must be in range 0..255")
    code = ["; DALI forward frame. Pin0 is logic-level active-low bus.",
            "PINS 1, 1, 1", "DELAY 80000", "MARK"]
    for bit in "1" + f"{address:08b}{data:08b}":
        for level in ((0, 1) if bit == "1" else (1, 0)):
            code += [f"STAGE 1, {level}, 1", "COMMIT_AT 16667"]
    return "\n".join(code+["STAGE 1, 1, 1", "COMMIT_AT 16667", "DELAY 66668", "HALT"])


def sent_crc(data):
    """J2716 recommended augmented CRC, initialization 5."""
    table = (0, 13, 7, 10, 14, 3, 9, 4, 1, 12, 6, 11, 15, 2, 8, 5)
    crc = 5
    for nibble in data:
        crc = table[crc] ^ nibble
    return table[crc]


def sent_fast(status, data, tick=120):
    if len(data) != 6 or not all(0 <= nibble < 16 for nibble in (status, *data)):
        raise ValueError("SENT example takes a status and six data nibbles")
    if not 120 <= tick <= 3600:
        raise ValueError("SENT tick must be between 3 and 90 us")
    code = ["; SENT J2716 fast-channel sensor, pin0 idle high.",
            "PINS 1, 1, 1", "MARK"]
    # Each falling edge closes the preceding symbol. The pause starts with
    # its own low pulse, completing the CRC symbol before returning idle.
    prior_gap = tick*10
    for length in [56, *(12+n for n in (status, *data, sent_crc(data))), 12]:
        code += ["STAGE 1, 0, 1", f"COMMIT_AT {prior_gap}",
                 "STAGE 1, 1, 1", f"COMMIT_AT {tick*5}"]
        prior_gap = tick*(length-5)
    return "\n".join(code+[f"DELAY {prior_gap}", "HALT"])


def serial_bytes(ticks, count, stop_bits):
    """Emit a preloaded FIFO sequence, idle high, with 8N framing."""
    return f"""LDI Y, {count}
byte:
PULL 40000
LDI X, 8
MARK
PINS 1, 0, 1
bit:
WAIT_AT {ticks}
OUT LSB, 0
JMP LOOP, bit
WAIT_AT {ticks}
PINS 1, 1, 1
WAIT_AT {ticks*stop_bits}
JMP YLOOP, byte
"""


def lin_payload(identifier, data):
    if not 0 <= identifier <= 0x3b or len(data) != 2:
        raise ValueError("LIN example requires an application ID and two data bytes")
    i = [(identifier >> n) & 1 for n in range(6)]
    p0 = i[0] ^ i[1] ^ i[2] ^ i[4]
    p1 = 1 ^ i[1] ^ i[3] ^ i[4] ^ i[5]
    protected = identifier + 64*p0 + 128*p1
    check = 255 - protected - sum(data)
    while check < 0:
        check += 255
    return (0x55, protected, *data, check)


def lin_master():
    return """; LIN master publishes header and own 2-byte response on TXD0.
PINS 1, 1, 1
DELAY 16000
MARK
STAGE 1, 0, 1
COMMIT_AT 2083
STAGE 1, 1, 1
COMMIT_AT 29162
WAIT_AT 2083
""" + serial_bytes(2083, 5, 1) + "HALT\n"


def dmx512_tx():
    return """; DMX512-A null start code and two slots on TXD0; DE on pin1.
PINS 3, 3, 3
DELAY 400
MARK
STAGE 1, 0, 1
COMMIT_AT 160
STAGE 1, 1, 1
COMMIT_AT 4000
WAIT_AT 640
""" + serial_bytes(160, 3, 2) + "DELAY 40000\nHALT\n"


def midi_note():
    return """; Three-byte MIDI message, current-loop driver fed by pin0.
PINS 1, 1, 1
DELAY 1280
""" + serial_bytes(1280, 3, 1) + "HALT\n"


def modbus_request(address, register, count):
    if not 1 <= address <= 247 or not 1 <= count <= 125 or not 0 <= register <= 65536-count:
        raise ValueError("Modbus read holding register request out of range")
    data = bytes((address, 3))+register.to_bytes(2, "big")+count.to_bytes(2, "big")
    crc = 0xffff
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xa001 if crc & 1 else 0)
    return (*data, *crc.to_bytes(2, "little"))


def modbus_rtu():
    code = """; Modbus RTU 19.2 kbit/s 8E1, TXD0 and active-high DE1.
; Eight preloaded bytes, including little-endian CRC-16.
PINS 3, 1, 3
DELAY 80209
PINS 2, 2, 2
LDI Y, 8
byte:
PULL 40000
LDI X, 8
MARK
PINS 1, 0, 1
"""
    for state, other in (("even", "odd"), ("odd", "even")):
        code += (f"{state}_bit:\nWAIT_AT 2083\nOUT LSB, 0\nDELAY 4\n"
                 + f"JMP PINHIGH, 0, {other}_count\n{state}_count:\n"
                 + f"JMP LOOP, {state}_bit\nWAIT_AT 2083\n"
                 + f"PINS 1, {0 if state == 'even' else 1}, 1\nJMP parity_sent\n")
    return code + """parity_sent:
WAIT_AT 2083
PINS 1, 1, 1
WAIT_AT 2083
JMP YLOOP, byte
PINS 2, 0, 2
DELAY 80209
HALT
"""

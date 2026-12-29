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

#!/usr/bin/env python3
"""Generate small, reviewable firmware programs and their exact encodings."""
from pathlib import Path
import json
from plasm import assemble

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ROOT / "programs"

def emit(name, source, **metadata):
    source = source.strip()+"\n"
    words, listing = assemble(source)
    PROGRAMS.mkdir(exist_ok=True)
    (PROGRAMS/f"{name}.plasm").write_text(source,encoding="utf-8")
    # Padding only makes simulator readmemh deterministic. Loader uses words field.
    (PROGRAMS/f"{name}.hex").write_text("".join(f"{w:08x}\n" for w in words+[0]*(64-len(words))),encoding="ascii")
    listing.update(metadata)
    listing["padded_words"] = 64
    listing["clock_hz"] = 40_000_000
    listing["status"] = "generated; consult verification evidence for tested capabilities"
    (PROGRAMS/f"{name}.json").write_text(json.dumps(listing,indent=2)+"\n")
    print(f"{name}: {len(words)} words")

def uart():
    emit("uart_tx", """
; One 8N1 byte from TX FIFO. TX pin0 needs external idle pull-up after HALT.
.equ BIT 347
PULL 400000
LDI X, 8
PINS 1, 1, 1
MARK
PINS 1, 0, 1
bits:
WAIT_AT BIT
OUT LSB, 0
JMP LOOP, bits
WAIT_AT BIT
PINS 1, 1, 1
WAIT_AT BIT
HALT
""", owner=1, open_drain=0, tx_bytes=1, rx_bytes=0, bit_ticks=347,
         baud_actual=40_000_000/347, protocol="UART TX 8N1")
    emit("uart_rx", """
; RX pin0. Results are [data,status]: 0 valid,1 bad stop,2 false start.
.equ BIT 347
WAIT FALL, 0, 400000
WAIT_AT 173
JMP PINHIGH, 0, false_start
LDI X, 8
bits:
WAIT_AT BIT
IN LSB, 0
JMP LOOP, bits
WAIT_AT BIT
JMP PINLOW, 0, bad_stop
PUSH
LDI ISR, 0
PUSH
HALT
bad_stop:
PUSH
LDI ISR, 1
PUSH
HALT
false_start:
LDI ISR, 0
PUSH
LDI ISR, 2
PUSH
HALT
""", owner=0, open_drain=0, tx_bytes=0, rx_bytes=2, bit_ticks=347,
         protocol="UART RX 8N1", result="[data, status]; timeout is hardware fault4")

def spi(mode):
    cpol, cpha = (mode>>1)&1, mode&1
    clock_active, clock_idle = 1-cpol, cpol
    prefix = f"""; SPI controller mode{mode}: SCLK0 MOSI1 MISO2 CS3, MSB first.
PULL 400000
LDI X, 8
PINS 0x0b, {8+cpol}, 0x0b
DELAY 20
PINS 8, 0, 8
MARK
bits:
"""
    if cpha == 0:
        body = f"""OUT MSB, 1
STAGE 1, {clock_active}, 1
COMMIT_AT 20
IN MSB, 2
STAGE 1, {clock_idle}, 1
COMMIT_AT 20
JMP LOOP, bits
"""
    else:
        body = f"""STAGE 1, {clock_active}, 1
COMMIT_AT 20
OUT MSB, 1
STAGE 1, {clock_idle}, 1
COMMIT_AT 20
IN MSB, 2
JMP LOOP, bits
"""
    suffix = """PUSH
DELAY 20
PINS 8, 8, 8
DELAY 20
HALT
"""
    emit(f"spi_mode{mode}", prefix+body+suffix, owner=0x0b, open_drain=0,
         tx_bytes=1, rx_bytes=1, protocol=f"SPI controller mode{mode}",
         sclk_hz=1_000_000, half_period_ticks=20, tx_example=[0xa6],rx_example=[0x3c],
         electrical_note="External CS pull-up and SCLK idle bias needed after HALT releases OE")

def i2c(rate):
    # Minimum hold windows measured after synchronized SCL-high observation.
    # Each pair alone spans a whole nominal period. Instruction and observed-
    # clock overhead therefore only lowers SCL rate; meeting separate minimum
    # tLOW/tHIGH values alone would not enforce the maximum bus frequency.
    low, high, start = (200,200,200) if rate==100_000 else (60,40,24)
    head = f"""; I2C controller: SCL0 SDA1. Both pins open-drain, external pull-ups.
; TX FIFO [address_write, register, data]; RX [status], 0 ACKed,1 NACK.
.equ LOW {low}
.equ HIGH {high}
.equ START {start}
.equ TIMEOUT 400000
PINS 3, 3, 3
WAIT HIGH, 0, TIMEOUT
WAIT HIGH, 1, TIMEOUT
DELAY LOW
PINS 2, 0, 2
DELAY START
PINS 1, 0, 1
LDI Y, 3
byte:
PULL TIMEOUT
LDI X, 8
bit:
OUT MSB, 1
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY HIGH
PINS 1, 0, 1
JMP LOOP, bit
PINS 2, 2, 2
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY HIGH
JMP PINHIGH, 1, nack
PINS 1, 0, 1
JMP YLOOP, byte
JMP stop
nack:
LDI ISR, 1
stop:
PINS 1, 0, 1
PINS 2, 0, 2
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY HIGH
PINS 2, 2, 2
DELAY LOW
PUSH
HALT
"""
    emit(f"i2c_write_{rate//1000}k",head,owner=3,open_drain=3,tx_bytes=3,rx_bytes=1,
         tx_example=[0xa0,0x10,0xa5],result="[status], 0 ACKed,1 NACK; missing SCL high is fault4",
         protocol="I2C single-controller three-byte write", target_mode_hz=rate,
         timing_minimum_ticks={"low":low,"high":high,"start":start},
         excludes=["multi-controller arbitration", "10-bit addresses", "electrical compliance claim"])

    # Reuse the transmit loop twice by retaining a phase flag in ISR. ACK is
    # tested directly, so it does not overwrite the phase flag. One-byte read
    # keeps complete repeated-START, NACK and explicit STOP inside 64 words.
    combined = f"""; I2C write-register/repeated-START/one-byte read.
; TX [address_write, register, address_read]. RX [data,status] on success;
; NACK during address/register transfer yields [1] only.
.equ LOW {low}
.equ HIGH {high}
.equ START {start}
.equ TIMEOUT 400000
PINS 3, 3, 3
WAIT HIGH, 0, TIMEOUT
WAIT HIGH, 1, TIMEOUT
DELAY LOW
PINS 2, 0, 2
DELAY START
PINS 1, 0, 1
LDI Y, 2
byte:
PULL TIMEOUT
LDI X, 8
bit:
OUT MSB, 1
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY HIGH
PINS 1, 0, 1
JMP LOOP, bit
PINS 2, 2, 2
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY HIGH
JMP PINHIGH, 1, nack
PINS 1, 0, 1
JMP YLOOP, byte
JMP NONZERO, read
PINS 2, 2, 2
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY LOW
PINS 2, 0, 2
DELAY START
PINS 1, 0, 1
LDI ISR, 1
LDI Y, 1
JMP byte
read:
LDI ISR, 0
LDI X, 8
read_bit:
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY HIGH
IN MSB, 1
PINS 1, 0, 1
JMP LOOP, read_bit
PUSH
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY HIGH
PINS 1, 0, 1
JMP stop
nack:
LDI ISR, 1
stop:
PINS 1, 0, 1
PINS 2, 0, 2
DELAY LOW
PINS 1, 1, 1
WAIT HIGH, 0, TIMEOUT
DELAY HIGH
PINS 2, 2, 2
DELAY LOW
PUSH
HALT
"""
    emit(f"i2c_read_{rate//1000}k",combined,owner=3,open_drain=3,tx_bytes=3,rx_bytes=2,
         tx_example=[0xa0,0x10,0xa1],rx_example=[0x5a,0],
         result="success [data,0]; address/register NACK [1]; missing SCL high fault4",
         protocol="I2C single-controller register write + repeated START + one-byte read",
         target_mode_hz=rate, timing_minimum_ticks={"low":low,"high":high,"start":start},
         excludes=["multi-controller arbitration", "10-bit addresses", "multi-byte read", "electrical compliance claim"])

def main():
    uart()
    for mode in range(4): spi(mode)
    for rate in (100_000,400_000): i2c(rate)

if __name__ == "__main__": main()

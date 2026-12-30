#!/usr/bin/env python3
"""Generate small, reviewable firmware programs and their exact encodings."""
from pathlib import Path
import argparse
import json
import sys
from plasm import assemble, DEFAULT_AW

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ROOT / "programs"
PROGRAM_AW = DEFAULT_AW

def write_lf(path, contents, encoding="utf-8"):
    with path.open("w", encoding=encoding, newline="\n") as output:
        output.write(contents)


def emit(name, source, **metadata):
    source = source.strip()+"\n"
    words, listing = assemble(source, aw=PROGRAM_AW)
    PROGRAMS.mkdir(exist_ok=True)
    write_lf(PROGRAMS/f"{name}.plasm", source)
    # Padding only makes simulator readmemh deterministic. Loader uses words field.
    depth = 1 << PROGRAM_AW
    write_lf(PROGRAMS/f"{name}.hex", "".join(f"{w:08x}\n" for w in words+[0]*(depth-len(words))), "ascii")
    listing.update(metadata)
    listing["padded_words"] = depth
    listing.setdefault("clock_hz", 40_000_000)
    listing["status"] = "generated; consult verification evidence for tested capabilities"
    write_lf(PROGRAMS/f"{name}.json", json.dumps(listing,indent=2)+"\n")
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

def uart_responder(name, transform=0, address=None):
    """Finite one-transaction peers: response derives solely from received pins."""
    def receive(prefix):
        return f"""
WAIT FALL, 0, 400000
WAIT_AT 173
JMP PINHIGH, 0, framing_error
LDI X, 8
{prefix}_bits:
WAIT_AT 347
IN LSB, 0
JMP LOOP, {prefix}_bits
WAIT_AT 347
JMP PINLOW, 0, framing_error
"""
    source = "; Autonomous one-shot UART responder. RX0, TX1; external TX idle pull-up.\n"
    if address is not None:
        source += receive("address") + f"XOR ISR, {address}\nJMP NONZERO, wrong_address\n"
    source += receive("payload")
    if transform:
        source += f"XOR ISR, {transform}\n"
    source += """
MOV OSR, ISR
PUSH
LDI X, 8
PINS 2, 2, 2
; Stop was sampled at its center. Finish that stop plus a short guard.
WAIT_AT 190
MARK
PINS 2, 0, 2
tx_bits:
WAIT_AT 347
OUT LSB, 1
JMP LOOP, tx_bits
WAIT_AT 347
PINS 2, 2, 2
WAIT_AT 347
LDI ISR, 0
PUSH
HALT
framing_error:
LDI ISR, 0xe2
PUSH
HALT
"""
    if address is not None:
        source += "wrong_address:\nLDI ISR, 0xe1\nPUSH\nHALT\n"
    emit(name, source, owner=2, open_drain=0, tx_bytes=0, rx_bytes=2,
         protocol="UART autonomous addressed byte transform" if address is not None else "UART autonomous byte response",
         bit_ticks=347, input_bytes=2 if address is not None else 1,
         address=address, response_xor=transform,
         result="success [response,0]; framing error [0xe2]; wrong address [0xe1]; no response on error",
         response_contract="one received payload produces payload XOR response_xor on TX1; no host or TX FIFO intervention")

def heldout_pulse_uart():
    emit("pulse_uart_heldout", """
; Published after rtl-freeze-1. No hardware/ISA changes for this protocol.
; RX0 idle low: high40 encodes0, high80 encodes1; low40 between bits, MSB first.
; Sample at observed rise+62: between both valid pulse widths.
; TX1 emits received byte XOR A5 as 8N1, 80 cycles per bit.
LDI X, 8
receive_bit:
WAIT RISE, 0, 400
WAIT_AT 60
IN MSB, 0
WAIT LOW, 0, 400
JMP LOOP, receive_bit
XOR ISR, 0xa5
MOV OSR, ISR
LDI X, 8
PINS 2, 2, 2
WAIT_AT 32
MARK
PINS 2, 0, 2
transmit_bit:
WAIT_AT 80
OUT LSB, 1
JMP LOOP, transmit_bit
WAIT_AT 80
PINS 2, 2, 2
WAIT_AT 80
HALT
""", owner=2,open_drain=0,tx_bytes=0,rx_bytes=0,
         protocol="held-out pulse-width request / UART response", hardware_freeze="rtl-freeze-1",
         request_order="MSB",request_high_ticks={"zero":40,"one":80},request_low_ticks=40,
         response_xor=165,bit_ticks=80,wait_timeout_ticks=400,
         result="one wire response; missing rise or stuck high faults4 and releases outputs",
         timing_reasoning={"sample_after_observed_rise":62,
                           "response_start_after_final_observed_low":36,
                           "timeout_after_first_observed_rise_if_stuck_high":464},
         excludes=["pulse widths outside the published contract", "analog/pad timing qualification"])

def uart_echo_service():
    emit("uart_echo_service", """
; Continuous half-duplex UART echo. RX0/TX1, 347 cycles/bit.
; Host performs no FIFO operations between requests. Idle polling is unbounded.
; First request starts >=32 clocks after START commitment; subsequent requests
; start >=100 clocks after completion of the previous response stop bit.
arm:
JMP PINHIGH, 0, arm
MARK
WAIT_AT 171
JMP PINHIGH, 0, arm
LDI X, 8
receive_bit:
WAIT_AT 347
IN LSB, 0
JMP LOOP, receive_bit
WAIT_AT 347
JMP PINLOW, 0, arm
MOV OSR, ISR
LDI X, 8
PINS 2, 2, 2
WAIT_AT 190
MARK
PINS 2, 0, 2
transmit_bit:
WAIT_AT 347
OUT LSB, 1
JMP LOOP, transmit_bit
WAIT_AT 347
PINS 2, 2, 2
WAIT_AT 347
JMP arm
""", owner=2,open_drain=0,tx_bytes=0,rx_bytes=0,
         protocol="continuous half-duplex UART echo service",bit_ticks=347,
         first_request_after_start_min_ticks=32,request_gap_after_response_stop_min_ticks=100,
         result="echo each valid request until host STOP; no FIFO data or result logging",
         intentional_unbounded_control_flow=True,
         excludes=["simultaneous request during response", "arbitrary noise/framing-error resynchronization", "analog timing qualification"])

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

def protocol_extensions():
    # For these examples the checked-in assembly is the source of truth.
    for name, owner, open_drain, tx, rx, protocol in (
        ("onewire_read_byte", 3, 1, [0x33], 2, "1-Wire reset/write/read"),
        ("ws2812b_tx", 3, 0, [0x96, 0x69, 0x00, 0xff, 0x81, 0x42], 0, "WS2812B two GRB pixels"),
        ("nec_tx", 7, 0, [0x27, 0x92], 0, "NEC IR envelope and carrier"),
        ("manchester_tx", 3, 0, [0x96], 0, "Manchester 1 Mbit/s transmit"),
    ):
        source = (PROGRAMS / f"{name}.plasm").read_text(encoding="utf-8")
        emit(name, source, owner=owner, open_drain=open_drain, tx_bytes=len(tx),
             rx_bytes=rx, tx_example=tx, protocol=protocol, readback_pin=1)
    emit("i2c_device", (PROGRAMS / "i2c_device.plasm").read_text(encoding="utf-8"),
         owner=4, open_drain=4, tx_bytes=0, rx_bytes=0,
         protocol="I2C device, one stored byte at address 0x50 register 0x10",
         intentional_unbounded_control_flow=True,
         result="runs until host STOP; no FIFO data",
         excludes=["10-bit addresses", "clock stretching", "multiple controllers",
                   "START or STOP while the device is sending", "electrical compliance claim"])


def symbol_tx_programs():
    # Use the proposal's wire encoders as the canonical packet generators.
    sys.path.insert(0, str(ROOT / "docs/proposals/prototype"))
    from tx_programs import ethernet_program, usb_program

    for name, source, protocol, ticks in (
        ("usb_ls_data0_tx", usb_program(), "USB low-speed DATA0 TX", 27),
        ("eth10_tx_frame", ethernet_program(), "10BASE-T minimum frame TX", 2),
    ):
        emit(name, source, owner=3, open_drain=0, tx_bytes=0, rx_bytes=0,
             protocol=protocol, mode=2, symbol_ticks=ticks)


def receiver_programs():
    for name, owner, protocol in (
        ("eth10_rx", 1, "10BASE-T Manchester capture through FCS"),
        ("usb_ls_packet_rx", 3, "USB low-speed capture after SYNC and expected PID"),
        ("invented_rx", 1, "Inverted NRZ capture with nine block codewords, marker and CRC-7"),
    ):
        source = (PROGRAMS / f"{name}.plasm").read_text(encoding="utf-8")
        emit(name, source, owner=owner, open_drain=0, tx_bytes=0, rx_bytes=1,
             protocol=protocol, mode=4)


def main():
    global PROGRAM_AW
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aw",type=int,default=DEFAULT_AW)
    PROGRAM_AW=parser.parse_args().aw
    uart()
    uart_responder("uart_echo")
    uart_responder("uart_transform", transform=0xa5)
    uart_responder("uart_addressed", transform=0xa5, address=0x42)
    heldout_pulse_uart()
    uart_echo_service()
    for mode in range(4): spi(mode)
    for rate in (100_000,400_000): i2c(rate)
    # The archived 64-word fixture build predates the 118-word NEC program.
    if PROGRAM_AW >= 8:
        from extra_programs import emit_extras
        from named_programs import emit_named
        emit_named(emit)
        emit_extras(emit)
    if PROGRAM_AW >= 7:
        receiver_programs()
        protocol_extensions()
        symbol_tx_programs()
    source=(PROGRAMS/"i2c_write_100k.plasm").read_text().replace("LDI Y, 3\n", "")
    begin=source.index("byte:\n")
    end=source.index("JMP YLOOP, byte\n")+len("JMP YLOOP, byte\n")
    body=source[begin:end].replace("JMP YLOOP, byte\n", "")
    expanded=source[:begin]+"".join(body.replace("byte:",f"byte_{i}:")
                    .replace("bit:",f"bit_{i}:").replace("JMP LOOP, bit",f"JMP LOOP, bit_{i}")
                    for i in range(3))+source[end:]
    baseline=PROGRAMS/"baselines";baseline.mkdir(exist_ok=True)
    write_lf(baseline/"i2c_write_x_only.plasm", expanded)
    count=len(assemble(expanded,aw=7)[0])
    write_lf(baseline/"code_size.json", json.dumps({
        "workload":"three-byte I2C write with stretching, ACK/NACK and explicit STOP",
        "x_only_unrolled_words":count,"xy_nested_words":37,"words_saved":count-37,
        "physical_capacity_words":64,"x_only_fits":count<=64,
        "note":"Historical 64-word/AW6 comparison. X-only assembled with AW7 to measure size; final AW8 store fits both. Not a PPA measurement."
    },indent=2)+"\n")
    print(f"X-only I2C write comparison: {count} words versus 37 with X/Y")
    if PROGRAM_AW >= 7:
        usb_36mhz()
    if PROGRAM_AW >= 8:
        usb_receive()
        usb_responder()


def usb_36mhz():
    source = (PROGRAMS / "usb_ls_data0_tx.plasm").read_text(encoding="utf-8")
    emit("usb_ls_data0_tx_36mhz", source.replace("SYMDIV 27\n", "SYMDIV 24\n"),
         owner=3, open_drain=0, tx_bytes=0, rx_bytes=0,
         protocol="USB low-speed DATA0 TX", mode=2, symbol_ticks=24, clock_hz=36_000_000)

def usb_receive():
    from usb_ls_firmware import rx_program

    emit("usb_ls_rx_36mhz", rx_program(), owner=0, open_drain=0,
         tx_bytes=0, rx_bytes=None, clock_hz=36_000_000, mode=1,
         protocol="USB low-speed streaming raw RX",
         result="pushes PID and body octets, including FCS; HALT on framing failure")


def usb_responder():
    from usb_ls_firmware import responder_program

    emit("usb_ls_nak_36mhz", responder_program(), owner=3, open_drain=0,
         tx_bytes=0, rx_bytes=None, clock_hz=36_000_000, mode=3,
         protocol="USB low-speed restricted NAK, address 42 endpoint zero",
         result="NAK to matching IN or matching OUT followed by ZLP; reports SETUP token only")


if __name__ == "__main__": main()

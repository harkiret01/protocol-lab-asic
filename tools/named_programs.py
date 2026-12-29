"""Generate firmware for fixed hardware. Timing is in 40 MHz clocks."""

from itertools import groupby

CAN_EXAMPLE = (0x123, b"\x00\xff")


def can_bits(identifier, payload):
    """Return stuffed SOF through CRC delimiter, and physical arbitration end."""
    if not 0 <= identifier < 2048 or len(payload) > 8:
        raise ValueError("CAN base-format identifier or data length out of range")

    def field(value, width):
        return [int(bit) for bit in f"{value:0{width}b}"]

    core = [0] + field(identifier, 11) + [0, 0, 0] + field(len(payload), 4)
    for byte in payload:
        core.extend(field(byte, 8))
    remainder = 0
    for bit in core:
        feedback = (remainder >> 14) ^ bit
        remainder = (remainder << 1) & 0x7fff
        if feedback:
            remainder ^= 0x4599
    stuffed, stuff_positions, previous, count = [], set(), None, 0
    for index, bit in enumerate(core + field(remainder, 15)):
        stuffed.append(bit)
        count = count + 1 if bit == previous else 1
        previous = bit
        if count == 5:
            previous, count = 1-bit, 1
            stuff_positions.add(len(stuffed))
            stuffed.append(previous)
        if index == 12:  # SOF, ID, RTR
            arbitration_end = len(stuffed)
    return stuffed + [1], arbitration_end, stuff_positions


def can_timing(rate):
    if rate not in (125_000, 500_000):
        raise ValueError("supported CAN rates are 125 and 500 kbit/s")
    period = 40_000_000 // rate
    return period, period * 3 // 4


def can_tx(rate, identifier, payload):
    bits, arbitration_end, stuff_positions = can_bits(identifier, payload)
    period, sample = can_timing(rate)
    code = ["; CAN TXD0/RXD1. Status: 0 ACK, 1 no ACK, 2 arbitration lost, 3 bit error.",
            "PINS 1, 1, 1", f"DELAY {period*11}", "MARK"]
    delta = period
    for index, bit in enumerate(bits[:arbitration_end]):
        code += [f"STAGE 1, {bit}, 1", f"COMMIT_AT {delta}", f"WAIT_AT {sample}"]
        error = "lost" if bit and index not in stuff_positions else "bit_error"
        code += [f"JMP PIN{'LOW' if bit else 'HIGH'}, 1, {error}"]
        delta = period - sample
    body = bits[arbitration_end:]
    for index in range(0, len(body), 8):
        chunk = body[index:index+8]
        value = int("".join(map(str, chunk)).ljust(8, "0"), 2)
        code += [f"LDI OSR, {value}", f"LDI X, {len(chunk)}", f"chunk_{index}:",
                 f"WAIT_AT {delta}", "OUT MSB, 0", f"JMP LOOP, chunk_{index}"]
        if index == 0:
            # Short first interval follows the arbitration sample. The loop
            # needs a full period on subsequent bits of this first chunk.
            code[-1:] = [f"JMP LOOP, rest_{index}", f"JMP done_{index}",
                         f"rest_{index}:", f"WAIT_AT {period}", "OUT MSB, 0",
                         f"JMP LOOP, rest_{index}", f"done_{index}:"]
        delta = period
    code += [f"WAIT_AT {period}", "PINS 1, 1, 1", f"WAIT_AT {sample}",
             "JMP PINLOW, 1, end", "LDI ISR, 1", "end:",
             f"WAIT_AT {12*period-sample}", "PUSH", "HALT",
             "lost:", "PINS 1, 1, 0", "LDI ISR, 2", "PUSH", "HALT",
             "bit_error:", "PINS 1, 1, 0", "LDI ISR, 3", "PUSH", "HALT"]
    # The arbitration path uses COMMIT_AT, while OUT executes two clocks
    # after WAIT_AT. Schedule the first OUT two clocks early to join grids.
    first = code.index("chunk_0:") + 1
    code[first] = f"WAIT_AT {period-sample-2}"
    return "\n".join(code)


def can_rx(rate, identifier, payload):
    bits, _, _ = can_bits(identifier, payload)
    period, sample = can_timing(rate)
    code = ["; CAN exact-frame receiver. TXD0/RXD1. Status: 0 accepted, 1 mismatch.",
            "PINS 1, 1, 1", "WAIT FALL, 1, 400000"]
    # WAIT saw the already synchronized falling edge. Subsequent sample
    # instructions see that same synchronizer delay, so it cancels here.
    code += [f"WAIT_AT {sample-2}", "JMP PINHIGH, 1, mismatch"]
    for run, (bit, group) in enumerate(groupby(bits[1:])):
        count = sum(1 for _ in group)
        check = f"JMP PIN{'LOW' if bit else 'HIGH'}, 1, mismatch"
        if count >= 3:
            code += [f"LDI X, {count}", f"run_{run}:", f"WAIT_AT {period}", check,
                     f"JMP LOOP, run_{run}"]
        else:
            code += [f"WAIT_AT {period}", check]*count
    # Physical edges precede the synchronized observation by two clocks.
    code += ["STAGE 1, 0, 1", f"COMMIT_AT {period-sample}",
             "STAGE 1, 1, 1", f"COMMIT_AT {period}"]
    for index in range(8):  # ACK delimiter and seven EOF bits
        code += [f"WAIT_AT {period if index else sample}",
                 "JMP PINLOW, 1, mismatch"]
    code += ["PUSH", "HALT", "mismatch:", "LDI ISR, 1", "PUSH", "HALT"]
    return "\n".join(code)


def emit_can(emit):
    identifier, payload = CAN_EXAMPLE
    for rate in (125_000, 500_000):
        for role, generate in (("tx", can_tx), ("rx_match", can_rx)):
            emit(f"can_{role}_{rate//1000}k", generate(rate, identifier, payload),
                 owner=1, open_drain=0, tx_bytes=0, rx_bytes=1,
                 protocol=f"Classical CAN base data frame {role}", rate=rate,
                 identifier=identifier, payload=list(payload))


def swd_host():
    """Start in SWJ-DP JTAG mode, read DPIDR, and write DP SELECT."""
    rise = "STAGE 1, 1, 1\nCOMMIT_AT 20\n"
    fall = "STAGE 1, 0, 1\nCOMMIT_AT 20\n"

    def fixed_clock(label, count, data):
        return (f"PINS 2, {2*data}, 2\nLDI X, {count}\n{label}:\n"
                + rise + fall + f"JMP LOOP, {label}\n")

    def shift_out(label):
        return (f"LDI X, 8\n{label}:\nOUT LSB, 1\n" + rise + fall
                + f"JMP LOOP, {label}\n")

    def request(label, header):
        return (f"LDI OSR, {header}\n" + shift_out(label)
                + "PINS 2, 0, 0\n" + rise + fall
                + f"LDI X, 3\n{label}_ack:\n" + rise + "IN MSB, 1\n" + fall
                + f"JMP LOOP, {label}_ack\nXOR ISR, 4\nJMP NONZERO, nack\n"
                + "LDI ISR, 4\nPUSH\n")

    code = "; SWCLK0/SWDIO1. Each ACK is pushed in observed wire order.\n"
    code += "; TX FIFO contains little-endian SELECT and one parity bit.\nPINS 1, 0, 1\nMARK\n"
    code += fixed_clock("reset_one", 56, 1)
    code += "LDI OSR, 0x9e\n" + shift_out("select_lo")
    code += "LDI OSR, 0xe7\n" + shift_out("select_hi")
    code += fixed_clock("reset_two", 56, 1)
    code += fixed_clock("idle_before_read", 2, 0)
    code += request("read_request", "0xa5")
    code += "LDI Y, 4\n"
    for state, other in (("even", "odd"), ("odd", "even")):
        code += (f"{state}_byte:\nLDI X, 8\n{state}_bit:\n" + rise + "IN LSB, 1\n"
                 + f"JMP PINHIGH, 1, {other}_finish_bit\n{state}_finish_bit:\n" + fall
                 + f"JMP LOOP, {state}_bit\nPUSH\nJMP YLOOP, {state}_byte\n"
                 + f"JMP {state}_parity\n")
    for state, bad in (("even", "HIGH"), ("odd", "LOW")):
        code += (f"{state}_parity:\n" + rise + f"JMP PIN{bad}, 1, bad_parity\n" + fall
                 + "JMP read_turn\n")
    code += "bad_parity:\n" + fall + rise + fall + "LDI ISR, 0x80\nPUSH\nJMP idle_end\n"
    code += "read_turn:\n" + rise + fall + "LDI ISR, 0\nPUSH\n"
    code += request("write_request", "0xb1")
    code += rise + fall  # target-to-host turnaround
    code += "LDI Y, 4\nwrite_byte:\nPULL 20000\n" + shift_out("write_bit")
    code += "JMP YLOOP, write_byte\nPULL 20000\nOUT LSB, 1\n" + rise + fall + "JMP idle_end\n"
    code += "nack:\nXOR ISR, 4\nPUSH\n" + rise + fall
    code += "idle_end:\n" + fixed_clock("idle", 8, 0) + "HALT\n"
    return code


def emit_swd(emit):
    emit("swd_host", swd_host(), owner=3, open_drain=0, tx_bytes=5, rx_bytes=7,
         protocol="SWJ-DP switch, DPIDR read, DP SELECT write", rate=1_000_000,
         tx_example=[0x00, 0x00, 0x00, 0x01, 1])


def jtag_host():
    """Read default IDCODE, then scan a 4-bit IR and an 8-bit selected DR."""
    rise = "STAGE 1, 1, 1\nCOMMIT_AT 20\n"
    fall = "STAGE 1, 0, 1\nCOMMIT_AT 20\n"

    def path(tms):
        return "".join(f"PINS 2, {2*bit}, 2\n" + rise + fall for bit in tms)

    def scan(label, width, last, write=False):
        send = "OUT LSB, 2\n" if write else ""
        code = f"LDI X, {width-int(last)}\n{label}:\n"
        code += send + rise + "IN LSB, 3\n" + fall + f"JMP LOOP, {label}\n"
        if last:
            code += "PINS 2, 2, 2\n" + send + rise + "IN LSB, 3\n" + fall
        return code + "PUSH\n"

    code = "; TCK0 TMS1 TDI2 TDO3. FIFO TX [IR, DR], RX [IDCODE LE bytes, IR<<4, DR].\n"
    code += "PINS 7, 2, 7\nMARK\nLDI X, 5\nreset:\n" + rise + fall + "JMP LOOP, reset\n"
    code += path([0, 1, 0, 0])
    code += "LDI Y, 3\nid_byte:\n" + scan("id_bits", 8, False) + "JMP YLOOP, id_byte\n"
    code += scan("id_last", 8, True)
    code += path([1, 0, 1, 1, 0, 0])  # Update DR, idle, then Shift IR
    code += "PULL 20000\n" + scan("ir_bits", 4, True, write=True)
    code += path([1, 0, 1, 0, 0])  # Update IR, idle, then Shift DR
    code += "PULL 20000\n" + scan("dr_bits", 8, True, write=True)
    return code + path([1, 0]) + "HALT\n"


def emit_jtag(emit):
    emit("jtag_host", jtag_host(), owner=7, open_drain=0, tx_bytes=2, rx_bytes=6,
         protocol="JTAG TAP reset, 32-bit IDCODE, 4-bit IR and 8-bit DR",
         rate=1_000_000, tx_example=[2, 0xa5])


def ps2_host_rx():
    code = "; PS/2 clock0/data1. RX [byte, status] (0 OK, 1 parity, 2 framing).\n"
    code += "WAIT FALL, 0, 800000\nJMP PINHIGH, 1, framing\n"
    for state, other in (("even", "odd"), ("odd", "even")):
        code += (f"{state}_start:\nLDI X, 8\n{state}_bit:\nWAIT FALL, 0, 800000\n"
                 + f"IN LSB, 1\nJMP PINHIGH, 1, {other}_count\n{state}_count:\n"
                 + f"JMP LOOP, {state}_bit\nPUSH\nWAIT FALL, 0, 800000\n"
                 + f"JMP PIN{'LOW' if state == 'even' else 'HIGH'}, 1, bad_parity\nJMP stop\n")
    code += "bad_parity:\nLDI ISR, 1\nstop:\nWAIT FALL, 0, 800000\n"
    code += "JMP PINLOW, 1, bad_stop\nJMP finish\nbad_stop:\nLDI ISR, 2\nfinish:\nWAIT HIGH, 0, 800000\nPUSH\nHALT\n"
    code += "framing:\nPUSH\nLDI ISR, 2\nPUSH\nHALT\n"
    return code


def ps2_host_tx():
    return """; Open-drain clock0/data1. TX [command, odd parity bit]. RX [status].
PULL 800000
WAIT HIGH, 0, 800000
WAIT HIGH, 1, 800000
PINS 1, 0, 1
DELAY 4800
PINS 2, 0, 2
DELAY 240
PINS 1, 1, 1
WAIT HIGH, 0, 800000
WAIT FALL, 0, 800000
WAIT HIGH, 0, 800000
LDI X, 8
data:
WAIT FALL, 0, 800000
WAIT_AT 240
OUT LSB, 1
WAIT HIGH, 0, 800000
JMP LOOP, data
PULL 800000
WAIT FALL, 0, 800000
WAIT_AT 240
OUT LSB, 1
WAIT HIGH, 0, 800000
WAIT FALL, 0, 800000
WAIT_AT 240
PINS 2, 2, 2
WAIT HIGH, 0, 800000
WAIT FALL, 0, 800000
WAIT_AT 240
JMP PINLOW, 1, ack
LDI ISR, 1
ack:
WAIT HIGH, 0, 800000
PUSH
HALT
"""


def ps2_send_byte():
    """Generate one device-originated byte already in OSR."""
    rise = "STAGE 1, 1, 1\nCOMMIT_AT 1600\n"
    fall = "STAGE 1, 0, 1\nCOMMIT_AT 800\n"
    code = "MARK\nWAIT_AT 800\nPINS 2, 0, 2\n"
    code += fall + rise + "LDI X, 8\n"
    for state, other in (("even", "odd"), ("odd", "even")):
        # End the branch before raising clock. Both parity paths advance
        # the same time anchor and keep the low and high phases at 40 us.
        code += (f"{state}_bit:\nWAIT_AT 800\nOUT LSB, 1\n" + fall
                 + f"JMP PINHIGH, 1, {other}_finish\n{state}_finish:\n"
                 + rise + f"JMP LOOP, {state}_bit\nWAIT_AT 800\n"
                 + f"PINS 2, {2 if state == 'even' else 0}, 2\nJMP parity\n")
    code += "parity:\n" + fall + rise + "WAIT_AT 800\nPINS 2, 2, 2\n" + fall + rise
    return code + "DELAY 2000\nHALT\n"


def ps2_keyboard_tx():
    return """; Keyboard emits one Set 2 make byte, generating odd parity.
PULL 800000
idle:
WAIT HIGH, 0, 800000
WAIT HIGH, 1, 800000
DELAY 2000
JMP PINLOW, 0, idle
JMP PINLOW, 1, idle
""" + ps2_send_byte()


def ps2_keyboard_command():
    """Clock in one command; send ACK (F4) or Resend with generated parity."""
    rise = "STAGE 1, 1, 1\nCOMMIT_AT 1600\n"
    fall = "STAGE 1, 0, 1\nCOMMIT_AT 1600\n"
    cell = fall + rise
    code = """; Open-drain clock0/data1. Handle one host Enable Scanning transaction.
WAIT FALL, 0, 800000
WAIT LOW, 1, 800000
WAIT HIGH, 0, 800000
MARK
""" + cell + "JMP PINHIGH, 1, bad_frame\nLDI X, 8\n"
    for state, other in (("even", "odd"), ("odd", "even")):
        code += (f"rx_{state}:\n" + cell + "IN LSB, 1\n"
                 + f"JMP PINHIGH, 1, rx_{other}_count\nrx_{state}_count:\n"
                 + f"JMP LOOP, rx_{state}\n" + cell
                 + f"JMP PIN{'LOW' if state == 'even' else 'HIGH'}, 1, resend\nJMP command\n")
    code += """command:
XOR ISR, 0xf4
JMP NONZERO, resend
LDI OSR, 0xfa
JMP stop_bit
resend:
LDI OSR, 0xfe
stop_bit:
""" + cell + """JMP PINLOW, 1, bad_frame
WAIT_AT 800
PINS 2, 0, 2
STAGE 1, 0, 1
COMMIT_AT 800
""" + rise + """WAIT_AT 800
PINS 2, 2, 2
DELAY 2000
""" + ps2_send_byte() + "bad_frame:\nHALT\n"
    return code


def emit_ps2(emit):
    emit("ps2_host_rx", ps2_host_rx(), owner=0, open_drain=0, tx_bytes=0, rx_bytes=2,
         protocol="PS/2 host receive")
    emit("ps2_host_tx", ps2_host_tx(), owner=3, open_drain=3, tx_bytes=2, rx_bytes=1,
         protocol="PS/2 host command with link ACK", tx_example=[0xf4, 0])
    emit("ps2_keyboard_tx", ps2_keyboard_tx(), owner=3, open_drain=3, tx_bytes=1, rx_bytes=0,
         protocol="PS/2 keyboard Set 2 make transmit", rate=12_500, tx_example=[0x1c])
    emit("ps2_keyboard_command", ps2_keyboard_command(), owner=3, open_drain=3,
         tx_bytes=0, rx_bytes=0, protocol="PS/2 keyboard Enable Scanning command and Resend",
         rate=12_500)


def spi_device(mode):
    if mode not in range(4):
        raise ValueError("SPI mode must be 0, 1, 2 or 3")
    idle = "HIGH" if mode & 2 else "LOW"
    active = "LOW" if mode & 2 else "HIGH"
    # Unroll the bit loop so WAIT completion can reach OUT without a jump.
    # A level WAIT can accept an edge already visible when it is armed.
    lead = f"WAIT {active}, 0, 40000\n"
    trail = f"WAIT {idle}, 0, 40000\n"
    send = "OUT MSB, 2\n"
    receive = "IN MSB, 1\n"
    bit = lead+send+trail+receive if mode & 1 else send+lead+receive+trail
    return ("; SPI device SCK0/MOSI1/MISO2/CS3, one selected full-duplex byte.\n"
            "PULL 40000\nWAIT LOW, 3, 40000\n" + bit*8
            + "WAIT HIGH, 3, 40000\nPINS 4, 0, 0\nPUSH\nHALT\n")


def emit_spi_devices(emit):
    for mode in range(4):
        emit(f"spi_device_mode{mode}", spi_device(mode), owner=4, open_drain=0,
             tx_bytes=1, rx_bytes=1, protocol=f"SPI device mode {mode}, MSB first",
             tx_example=[0x69])



def emit_named(emit):
    emit_can(emit)
    emit_swd(emit)
    emit_jtag(emit)
    emit_ps2(emit)
    emit_spi_devices(emit)

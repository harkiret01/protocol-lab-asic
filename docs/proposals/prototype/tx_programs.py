"""Compile packet fixtures to PLASM programs using generic waveform instructions."""
import binascii


def packed(symbols):
    lines = [f"SYMOUT {len(symbols)}"]
    for start in range(0, len(symbols), 16):
        chunk = symbols[start:start + 16]
        data = sum(symbol << (2 * offset) for offset, symbol in enumerate(chunk))
        lines.append(f".word 0x{data:08x}")
    return lines


def lsb_bits(data):
    return [(byte >> bit) & 1 for byte in data for bit in range(8)]


def usb_crc(data):
    crc = 0xffff
    for bit in lsb_bits(data):
        feedback = (crc ^ bit) & 1
        crc >>= 1
        if feedback:
            crc ^= 0xa001
    return crc ^ 0xffff


def usb_program(mutation=None):
    # USB 2.0 §§7.1.7–7.1.10 and 8.3–8.4. Pin 0 is D+, pin 1 is D−.
    payload = bytes.fromhex("ff 7e")
    crc = (usb_crc(payload) ^ (mutation == "crc")).to_bytes(2, "little")
    bits = lsb_bits(b"\x80\xc3" + payload + crc)  # SYNC, DATA0, payload, FCS
    j, k, se0, release = range(4)

    stuffed = []
    ones = 0
    for bit in bits:
        stuffed.append(bit)
        ones = ones + 1 if bit else 0
        if ones == 6:
            if mutation != "stuff":
                stuffed.append(0)
            ones = 0

    state = j
    symbols = []
    for bit in stuffed:
        if not bit:
            state = k if state == j else j
        symbols.append(state)
    eop = [se0] if mutation == "eop" else [se0, se0]
    code = ["SYMCFG 0, 3, 2, 3", "SYMCFG 1, 3, 1, 3", "SYMCFG 2, 3, 0, 3",
            "SYMCFG 3, 3, 0, 0", "SYMDIV 27"]
    code += packed(symbols + eop + [j, release])
    return "\n".join(code + ["HALT"])


def ethernet_program(mutation=None, *, link_pulses=False, last_zero=False):
    # IEEE 802.3 §§3.2–3.3, 7.3 and 14.3.1.2. GPIO codes label differential
    # driver commands. Pin 0 high means positive; pin 1 high means negative.
    header = bytes.fromhex("ff ff ff ff ff ff 02 00 00 00 00 01 88 b5")
    data = bytes(range(45)) + (b"\x02" if last_zero else b"\x00")
    body = header + data
    fcs = (binascii.crc32(body) ^ (mutation == "crc")).to_bytes(4, "little")
    sync = b"\x55" * 7 + b"\xd5"
    idle, pos, neg = range(3)
    symbols = []
    bits = lsb_bits(sync + body + fcs)
    for bit in bits:
        symbols.extend((neg, pos) if bit else (pos, neg))
    if mutation == "midpoint":
        symbols[1] = symbols[0]
    tail = [pos] * (5 if bits[-1] else 6)
    if mutation == "idle":
        tail = [pos]
    code = ["SYMCFG 0, 3, 0, 3", "SYMCFG 1, 3, 1, 3",
            "SYMCFG 2, 3, 2, 3", "SYMDIV 2"]
    code.extend(packed(symbols + tail + [idle]))
    if link_pulses:
        for _ in range(2):
            code.append("DELAY 639990")
            code.extend(packed([pos, pos, idle]))
    return "\n".join(code + ["HALT"])


def host_in_token(address, *, endpoint=0, period_ns=667, offset_ns=1000, bad_crc=False):
    """Independent USB host fixture. Return timestamped D+/D− changes."""
    fields = [(address >> n) & 1 for n in range(7)]
    fields += [(endpoint >> n) & 1 for n in range(4)]
    # USB 2.0 §8.3.5.1, forward polynomial, transmit inverted MSB first.
    remainder = 31
    for bit in fields:
        feedback = (remainder >> 4) ^ bit
        remainder = ((remainder << 1) & 31) ^ (5 if feedback else 0)
    fcs = remainder ^ 31 ^ int(bad_crc)
    bits = lsb_bits(bytes([0x80, 0x69])) + fields + [(fcs >> n) & 1 for n in range(4, -1, -1)]
    line, ones = 2, 0
    symbols = []
    for bit in bits:
        if not bit:
            line ^= 3
        symbols.append(line)
        ones = ones + 1 if bit else 0
        if ones == 6:
            ones = 0
            line ^= 3
            symbols.append(line)
    symbols += [0, 0, 2]
    edges = [(0, 2)]
    for index, symbol in enumerate(symbols):
        if symbol != edges[-1][1]:
            edges.append((offset_ns + index * period_ns, symbol))
    return edges


def usb_nak_program(*, late=False, extra_stuff=False):
    # Literal differential commands for SYNC and NAK PID, in wire order.
    # SYNC ends on K. NAK bits LSB first are 0 1 0 1 1 0 1 0.
    j, k, se0, release = range(4)
    symbols = [k, j, k, j, k, j, k, k, j, j, k, k, k, j, j, k]
    if extra_stuff:
        # Insert an unjustified zero at the end of the PID field.
        symbols.append(j)
    return "\n".join([
        "SYMCFG 0, 3, 2, 3", "SYMCFG 1, 3, 1, 3",
        "SYMCFG 2, 3, 0, 3", "SYMCFG 3, 3, 0, 0", "SYMDIV 27",
        "WAIT RISE, 7, 5000", "SAMPLE", "XOR ISR, 255", "JMP NONZERO, done",
        f"WAIT_AT {220 if late else 81}",
        *packed(symbols + [se0, se0, j, release]), "done: HALT",
    ])


def mii_frame(*, corrupt=False, truncate=False):
    """Independent MAC-side source. RXD changes during RX_CLK low."""
    header = bytes.fromhex("02 00 00 00 00 01 02 00 00 00 00 02 88 b5")
    body = header + bytes(range(46))
    fcs = (binascii.crc32(body) ^ int(corrupt)).to_bytes(4, "little")
    frame = body + fcs
    nibbles = [n for byte in b"\x55" * 7 + b"\xd5" + frame
               for n in (byte & 15, byte >> 4)]
    if truncate:
        nibbles = nibbles[:-3]
    for nibble in nibbles:
        yield from [(0, 1, nibble)] * 8
        yield from [(1, 1, nibble)] * 8
    yield from [(0, 0, 0)] * 8
    yield from [(1, 0, 0)] * 8

"""Wire fixtures from IEEE 802.3 Clause 14 and USB 2.0 Chapters 7–8.

Levels are sampled at the digital interface. The Ethernet fixture represents
Manchester at a logic-level input after analog signaling and squelch.
"""
import binascii
import random
import struct


ETH_CELL_NS = 50
USB_CELL_NS = 2000 / 3
INVENTED_CELL_NS = 125


def bits_lsb(data):
    return [(byte >> bit) & 1 for byte in data for bit in range(8)]


def edges(cells, period, idle, origin, *, jitter=0, seed=0, end=()):
    rng = random.Random(seed)
    trace = [(0, idle)]
    for i, level in enumerate(cells):
        if level != trace[-1][1]:
            trace.append((origin + i * period + rng.uniform(-jitter, jitter), level))
    for extra, level in end:
        if level != trace[-1][1]:
            trace.append((origin + (len(cells) + extra) * period, level))
    return trace


def internet_checksum(data):
    if len(data) % 2:
        data += b"\x00"
    total = sum(int.from_bytes(data[i:i + 2], "big") for i in range(0, len(data), 2))
    while total >> 16:
        total = (total & 0xffff) + (total >> 16)
    return total ^ 0xffff


def ethernet_frame(ping=False, seed=0):
    rng = random.Random(seed)
    macs = bytes.fromhex("020000000002020000000001")
    if ping:
        payload = bytes(rng.randrange(256) for _ in range(52))
        icmp = bytes.fromhex("0800000012ab0001") + payload
        icmp = icmp[:2] + struct.pack(">H", internet_checksum(icmp)) + icmp[4:]
        ip = bytes.fromhex("450000500001000040010000c0000201c0000202")
        ip = ip[:10] + struct.pack(">H", internet_checksum(ip)) + ip[12:]
        frame = macs + b"\x08\x00" + ip + icmp
    else:
        frame = macs + b"\x88\xb5" + bytes(rng.randrange(256) for _ in range(46))
    return frame + struct.pack("<I", binascii.crc32(frame))


def ethernet(frame, *, origin=1000, period=ETH_CELL_NS, jitter=0, seed=0,
             defect=None):
    frame = bytes(frame)
    if defect == "bad_crc":
        frame = frame[:-1] + bytes([frame[-1] ^ 0x40])
    if defect == "overlong":
        frame += bytes(1520)
    wire = bits_lsb(b"\x55" * 7 + b"\xd5" + frame)
    if defect == "cut":
        wire = wire[:-11]
    invert = int(defect == "polarity")
    cells = [half ^ invert for bit in wire for half in (bit ^ 1, bit)]
    return edges(cells, period, invert, origin, jitter=jitter, seed=seed, end=[(0, invert)])


def usb_crc(bits, width):
    crc = (1 << width) - 1
    for bit in bits:
        carry = (crc ^ bit) & 1
        crc = (crc >> 1) ^ ((0x14 if width == 5 else 0xa001) if carry else 0)
    crc ^= (1 << width) - 1
    return [(crc >> i) & 1 for i in range(width)]


def usb_body(kind, seed=0):
    if kind == "token":
        payload = [((0x7ff if seed == 0 else seed & 0x7ff) >> i) & 1 for i in range(11)]
        return 0xe1, payload + usb_crc(payload, 5)  # OUT
    if kind == "data":
        rng = random.Random(seed)
        payload = bits_lsb(b"\xff\xff" + bytes(rng.randrange(256) for _ in range(6)))
        return 0xc3, payload + usb_crc(payload, 16)  # DATA0
    if kind == "ack":
        return 0xd2, []  # ACK
    raise ValueError(kind)


def usb(kind, *, origin=1000, period=USB_CELL_NS, jitter=0, seed=0, defect=None):
    pid, body = usb_body(kind, seed)
    if defect == "bad_crc":
        body[-1] ^= 1
    elif defect == "overlong":
        payload = bits_lsb(bytes([0xff]) * 16)
        body = payload + usb_crc(payload, 16)
    bits = bits_lsb(bytes([0x80, pid])) + body
    if defect == "cut":
        bits = bits[:-3]
    level = 2  # LS J. Pin 0 is D+, pin 1 is D-.
    cells = []
    ones = 0
    for bit in bits:
        if not bit:
            level ^= 3
        cells.append(level)
        ones = ones + 1 if bit else 0
        if ones == 6:
            if defect != "stuff":
                level ^= 3
                cells.append(level)
            ones = 0
    if defect == "missing_end":
        # Keep a legal NRZI transition train going beyond the watchdog.
        cells.extend(level ^ (3 if i % 2 == 0 else 0) for i in range(1300))
    end = [] if defect == "missing_end" else [(0, 0), (2, 2)]
    trace = edges(cells, period, 2, origin, jitter=jitter, seed=seed, end=end)
    if defect == "polarity":
        return [(t, ((p & 1) << 1) | (p >> 1)) for t, p in trace]
    return trace


def invented_payload(seed=0):
    rng = random.Random(seed)
    # Encode 27 data bits as nine four-cell codewords followed by a marker.
    codewords = (0x9, 0x6, 0xa, 0x5, 0xc, 0x3, 0xb, 0x4)
    payload = []
    for _ in range(9):
        codeword = codewords[rng.randrange(8)]
        payload.extend((codeword >> bit) & 1 for bit in range(3, -1, -1))
    payload.append(1)
    state = 0x52
    for bit in payload:
        state = ((state << 1) & 127) ^ (0x2b if (state >> 6) ^ bit else 0)
    return payload + [(state >> pos) & 1 for pos in range(6, -1, -1)]


def invented(*, origin=1000, period=INVENTED_CELL_NS, jitter=0, seed=0, defect=None):
    # Negative-logic NRZ, D2B sync, coded body and CRC-7 x^7+x^5+x^3+x+1.
    body = invented_payload(seed)
    if defect == "bad_crc":
        body[-1] ^= 1
    elif defect == "cut":
        body = body[:-5]
    bits = [int(bit) for bit in "110100101011"] + body
    invert = int(defect != "polarity")
    return edges([bit ^ invert for bit in bits], period, invert, origin,
                 jitter=jitter, seed=seed, end=[(0, invert)])

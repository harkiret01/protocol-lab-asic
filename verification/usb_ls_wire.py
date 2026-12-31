"""Low-speed USB pin judge, from USB 2.0 §§7.1.7–7.1.13 and 8.2–8.5.

Input is one externally observed packet with timestamped two-pin changes. The
time unit is arbitrary as long as the caller gives a bit period in that unit.
This ideal-wire model does not implement analog edge jitter or cable delay.
"""
from bisect import bisect_right
from itertools import groupby


class Rejected(ValueError):
    pass


def require(condition, issue):
    if not condition:
        raise Rejected(issue)


def bytes_on_wire(edges, period):
    """Recover complete octets and the first EOP J edge, before PID dispatch."""
    times, levels = zip(*edges)
    require(levels[:2] == (2, 1), "missing SOP")
    require(0 in levels, "missing EOP")
    eop = levels.index(0)
    start = times[1]
    cells = round((times[eop] - start) / period)
    require(cells >= 16, "short packet")
    require(levels[eop:] == (0, 2), "bad EOP states")
    require(abs(times[eop + 1] - (start + (cells + 2) * period)) <= period / 4,
            "bad EOP width")
    for edge in times[1:eop + 1]:
        grid = round((edge - start) / period)
        require(abs(edge - start - grid * period) <= period / 4, "off-grid transition")
    symbols = [levels[bisect_right(times, start + (cell + 0.5) * period) - 1]
               for cell in range(cells)]
    require(all(level in (1, 2) for level in symbols), "invalid differential state")
    raw = [int(a == b) for a, b in zip([2] + symbols, symbols)]
    require(raw[:8] == [0, 0, 0, 0, 0, 0, 0, 1], "bad SYNC")

    bits, ones = [], 0
    for bit in raw:
        if ones == 6:
            require(bit == 0, "nonzero stuffed bit")
            ones = 0
        else:
            bits.append(bit)
            ones = ones + 1 if bit else 0
    require(ones != 6, "missing final stuffed bit")
    require(len(bits) % 8 == 0, "partial byte")
    octets = bytes(sum(bit << offset for offset, bit in enumerate(bits[i:i + 8]))
                   for i in range(8, len(bits), 8))
    return octets, times[eop + 1]


def remainder(data, width, polynomial):
    value = (1 << width) - 1
    for byte in data:
        for bit in range(8):
            feedback = ((value >> (width - 1)) ^ (byte >> bit)) & 1
            value = (value << 1) & ((1 << width) - 1)
            if feedback:
                value ^= polynomial
    return value


def packet_on_wire(edges, period):
    """Check LS packet type, PID complement, length and transmitted CRC."""
    data, eop = bytes_on_wire(edges, period)
    pid = data[0]
    require((pid & 15) ^ (pid >> 4) == 15, "bad PID complement")
    if pid in (0x2d, 0x69, 0xe1):
        require(len(data) == 3, "bad token length")
        require(remainder(data[1:], 5, 0x05) == 0x0c, "bad CRC5")
    elif pid in (0xc3, 0x4b):
        require(3 <= len(data) <= 11, "bad DATA length")
        require(remainder(data[1:], 16, 0x8005) == 0x800d, "bad CRC16")
    elif pid in (0xd2, 0x5a, 0x1e):
        require(len(data) == 1, "bad handshake length")
    else:
        raise Rejected("PID unsupported at low speed")
    return data, eop


def driven_packets(trace, period):
    """Judge packet bursts from D+/D− plus two output enables."""
    for oe, group in groupby(trace, key=lambda sample: sample[2]):
        entries = list(group)
        require(oe in (0, 3), "partial USB drive")
        if oe == 0:
            continue
        start = entries[0][0]
        edges = [(start - period, 2)] + [(time, line) for time, line, _ in entries]
        packet, eop = packet_on_wire(edges, period)
        yield packet, start, eop


def reply(trace, period, host_eop, expected):
    """Check no response or a single complete reply within §7.1.18.1."""
    packets = list(driven_packets(trace, period))
    if expected is None:
        require(not packets, "unexpected reply")
        return None
    require(len(packets) == 1, "expected one reply")
    require(trace[-1][2] == 0, "missing bus release")
    data, sop, eop = packets[0]
    require(data == expected, "wrong reply packet")
    require(2 * period <= sop - host_eop <= 6.5 * period, "bad turnaround")
    require(trace[-1][0] - eop == period, "bad driven EOP J")
    return sop - host_eop

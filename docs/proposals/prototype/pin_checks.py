"""Independent digital waveform monitors. No imports from the TX programs or ISA."""
from bisect import bisect_right
from statistics import median


class Rejected(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


def usb(trace):
    """Decode an upstream DATA0/1 packet from D+/D− and OE transitions."""
    # USB 2.0 §§7.1.7–7.1.11, 7.1.13, Table 7-10, §§8.3–8.4.
    edges = [(time, state) for time, state, oe in trace if oe or time > trace[0][0]]
    require(len(edges) > 10 and edges[-1][1] == 2, "USB lacks released idle J")
    require(trace[-1][2] == 0 and all(oe == 3 for _, _, oe in trace[1:-1]),
            "USB released or partially drove the bus during the packet")
    require([state for _, state in edges[:7]] == [1, 2, 1, 2, 1, 2, 1], "USB bad SYNC")
    period = median(edges[i + 1][0] - edges[i][0] for i in range(6))
    require(1.4775 <= 1000 / period <= 1.5225, "USB source bit rate")
    time, state = edges[-3]
    require(state == 0 and edges[-2][1] == 2, "USB bad EOP states")
    require(1250 <= edges[-2][0] - time <= 1500, "USB SE0 outside source width")
    require(abs(edges[-1][0] - edges[-2][0] - period) <= 25, "USB EOP J hold")

    raw = []
    previous_time = []
    for index, (start, state) in enumerate(edges[:-3]):
        require(state in (1, 2), "USB invalid differential symbol")
        width = edges[index + 1][0] - start
        cells = round(width / period)
        # The transition into SE0 has its own asymmetric tolerance.
        error = width - cells * period
        low, high = (-40, 100) if index == len(edges) - 4 else (-25, 25)
        require(cells >= 1 and low <= error <= high, "USB consecutive edge timing")
        previous_time.append(start)
        if index >= 2:
            pair = start - previous_time[-3]
            require(abs(pair - round(pair / period) * period) <= 10, "USB paired edge timing")
        raw.extend([0] + [1] * (cells - 1))

    # Decode stuff over the full stream, including its initial SYNC byte.
    bits = []
    ones = removed = 0
    for bit in raw:
        if ones == 6:
            require(bit == 0, "USB missing stuffed zero")
            ones = 0
            removed += 1
            continue
        bits.append(bit)
        ones = ones + 1 if bit else 0
    require(ones != 6, "USB missing stuffed zero at EOP")
    require(len(bits) % 8 == 0, "USB partial byte")
    packet = bytes(sum(b << offset for offset, b in enumerate(bits[i:i+8]))
                   for i in range(0, len(bits), 8))
    require(4 <= len(packet) <= 12 and packet[0] == 0x80, "USB DATA length or SYNC")
    require(packet[1] in (0xc3, 0x4b), "USB bad DATA PID")

    # Polynomial division in MSB-first form of the wire bits including the
    # inverted FCS. A valid USB CRC16 codeword has remainder 0x800d.
    rem = 0xffff
    for bit in bits[16:]:
        top = (rem >> 15) ^ bit
        rem = (rem * 2) & 0xffff
        if top:
            rem ^= 0x8005
    require(rem == 0x800d, "USB bad CRC16 residue")
    return packet[2:-2], period, removed, edges[-2][0] - time


def ethernet(trace, *, link_pulses=False):
    """Decode a minimum untagged frame at the ideal differential-driver input."""
    # IEEE 802.3 §§3.2–3.3, 7.3, 14.2.1.1 and 14.3.1.2/Figs 14-11, 14-13.
    active = trace[1:]
    start = active[0][0]
    times = [time - start for time, _, _ in active]
    packet_end = (8 + 64) * 8 * 100
    require(all(abs(t - round(t / 50) * 50) <= 5 for t in times if t <= packet_end),
            "Ethernet edge off half-bit grid")
    require(all(oe == 3 for time, _, oe in active if time - start <= packet_end),
            "Ethernet TX disabled during frame")

    def symbol(ns):
        return active[bisect_right(times, ns) - 1][1]

    bits = []
    for time in range(0, packet_end, 100):
        first, second = symbol(time + 25), symbol(time + 75)
        require((first, second) in ((1, 2), (2, 1)), "Ethernet missing Manchester midpoint")
        bits.append(int(second == 1))
    decoded = bytes(sum(v << n for n, v in enumerate(bits[i:i+8]))
                    for i in range(0, len(bits), 8))
    require(decoded[:8] == bytes.fromhex("55 55 55 55 55 55 55 d5"), "Ethernet bad PRE/SFD")
    frame = decoded[8:]
    require(len(frame) == 64, "Ethernet wrong minimum frame length")

    # Clause 3.2.9 division in forward polynomial order. This does not use
    # the encoder's library call or compare an FCS produced by the encoder.
    rem = 0xffffffff
    for bit in bits[64:]:
        top = (rem >> 31) ^ bit
        rem = (rem * 2) & 0xffffffff
        if top:
            rem ^= 0x04c11db7
    require(rem == 0xc704dd7b, "Ethernet bad FCS residue")

    idle_start = packet_end - (50 if bits[-1] else 0)
    tail = [(t, state, oe) for t, (_, state, oe) in zip(times, active) if t >= idle_start]
    require(len(tail) >= 2 and tail[0][1:] == (1, 3) and abs(tail[0][0] - idle_start) <= 5,
            "Ethernet TP_IDL must begin with positive drive")
    silence = tail[1][0]
    require(tail[1][1:] == (0, 3) and 250 <= silence - idle_start <= 350,
            "Ethernet TP_IDL positive-hold width")
    expected_transitions = 7 if link_pulses else 3
    require(len(tail) == expected_transitions and tail[-1][1:] == (0, 0),
            "Ethernet extra activity or missed terminal release")
    if link_pulses:
        for leading, trailing in zip(tail[2:-1:2], tail[3:-1:2]):
            require(leading[1:] == (1, 3) and trailing[1:] == (0, 3),
                    "Ethernet bad link pulse polarity")
            require(60 <= trailing[0] - leading[0] <= 130, "Ethernet link pulse width")
            require(8_000_000 <= leading[0] - silence <= 24_000_000,
                    "Ethernet link pulse spacing")
            silence = trailing[0]
    return frame, tail[1][0]-idle_start


def usb_handshake(trace, eop_ns):
    """Independently recover and validate a USB handshake and its turnaround."""
    driven = [row for row in trace if row[2]]
    require(bool(driven), "USB handshake absent")
    sop, first, _ = driven[0]
    require(first == 1, "USB handshake SOP")
    require(len(driven) >= 9, "USB handshake too short")
    period = median(driven[i + 1][0] - driven[i][0] for i in range(6))
    require(1.4775 <= 1000 / period <= 1.5225, "USB handshake rate")
    gap = sop - eop_ns
    require(2 * period <= gap <= 6.5 * period, "USB handshake turnaround")
    require(trace[-1][1:] == (2, 0) and all(oe == 3 for _, _, oe in driven), "USB handshake OE")
    end, se0, _ = driven[-2]
    require(se0 == 0 and driven[-1][1] == 2, "USB handshake EOP")
    require(1250 <= driven[-1][0] - end <= 1500, "USB handshake SE0 width")
    require(abs(trace[-1][0] - driven[-1][0] - period) <= 25, "USB handshake J hold")
    edges = [time for time, _, _ in driven]
    cells = round((end - sop) / period)
    require(abs((end - sop) - cells * period) <= 25, "USB handshake bit alignment")
    previous, ones = 2, 0
    bits = []
    for cell in range(cells):
        line = driven[bisect_right(edges, sop + (cell + 0.5) * period) - 1][1]
        require(line in (1, 2), "USB handshake line state")
        bit = int(line == previous)
        previous = line
        if ones == 6:
            require(bit == 0, "USB handshake missing stuffed zero")
            ones = 0
        else:
            bits.append(bit)
            ones = ones + 1 if bit else 0
    require(ones != 6, "USB handshake missing final stuffed zero")
    require(len(bits) == 16, "USB handshake unexpected bit after PID")
    sync = sum(b << n for n, b in enumerate(bits[:8]))
    pid = sum(b << n for n, b in enumerate(bits[8:]))
    require(sync == 0x80 and pid in (0xd2, 0x5a), "USB bad handshake SYNC or PID")
    return pid, gap, period

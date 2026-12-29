"""Pin-only oracles for the additional firmware examples."""
from firmware_protocols import require


def msb(bits):
    result = 0
    for bit in bits:
        result = result*2+bit
    return result


def dshot(pins, throttle, telemetry):
    """Unidirectional DShot, per Betaflight's DShot protocol reference."""
    edges = pins.edges(0)
    require(len(edges) == 32 and [value for _, value in edges] == [1, 0]*16,
            "DShot frame width or polarity")
    starts = [time for time, _ in edges[::2]]
    require(all(1640 <= b-a <= 1700 for a, b in zip(starts, starts[1:])),
            "DShot600 bit period")
    bits = []
    for (start, _), (end, _) in zip(edges[::2], edges[1::2]):
        length = end-start
        require(600 <= length <= 650 or 1225 <= length <= 1275, "DShot600 high width")
        bits.append(int(length > 1000))
    require(starts[0] >= 50_000 and pins.end-edges[-1][0] >= 50_000, "DShot idle guard")
    require(msb(bits[12:]) == msb(bits[:4]) ^ msb(bits[4:8]) ^ msb(bits[8:12]),
            "DShot checksum")
    require(msb(bits[:11]) == throttle and bits[11] == telemetry, "DShot command or telemetry bit")
    return {"throttle": throttle, "telemetry": telemetry}


def i2s(pins, expected):
    """Philips/NXP I2S bus timing, UM11732."""
    edges = pins.edges(0)
    require(len(edges) == 66 and [value for _, value in edges] == [1, 0]*33,
            "I2S clock count or polarity")
    require(all(b[0]-a[0] == 500 for a, b in zip(edges, edges[1:])), "I2S clock spacing")
    samples = [time for time, value in edges if value]
    ws = [pins.level(2, time) for time in samples]
    require(ws == [0]*16 + [1]*16 + [0], "I2S WS one-bit lead")
    transitions = [time for time, _ in pins.edges(2) if samples[0] < time < samples[-1]]
    require(transitions == [samples[16]-500, samples[32]-500], "I2S WS edge timing")
    bits = [pins.level(1, time) for time in samples[1:]]
    values = (msb(bits[:16]), msb(bits[16:]))
    for time in samples:
        require(all(not (time-100 < change <= time) for change, _ in pins.edges(1)),
                "I2S data setup")
    require(values == expected, "I2S stereo data")
    return {"left": values[0], "right": values[1]}


def hc595(pins, expected):
    """TI SN74HC595 shift/storage-register rising edge behavior."""
    shift = pins.edges(0)
    latch = pins.edges(2)
    require(len(shift) == 32 and [value for _, value in shift] == [1, 0]*16,
            "74HC595 shift clock count")
    require(all(b[0]-a[0] == 500 for a, b in zip(shift, shift[1:])) and
            len(latch) == 2 and latch[0][1] == 1 and latch[1][1] == 0,
            "74HC595 clock spacing or storage pulses")
    require(latch[0][0] > shift[-1][0] and latch[1][0]-latch[0][0] == 500,
            "74HC595 premature storage clock")
    data = []
    for time, value in shift:
        if value:
            require(all(not (time-100 < t <= time or time < t < time+25) for t, _ in pins.edges(1)),
                    "74HC595 data setup or hold")
            data.append(pins.level(1, time))
    actual = (msb(data[:8]), msb(data[8:]))
    require(actual == expected, "74HC595 chain shift order")
    return {"far": actual[0], "near": actual[1]}


def servo(pins, width):
    """Conventional RC servo pulse width and repetition period."""
    edges = pins.edges(0)
    require(len(edges) == 4 and [level for _, level in edges] == [1, 0, 1, 0],
            "Servo missing pulse")
    require(edges[2][0]-edges[0][0] == 20_000_000, "Servo refresh period")
    require(all(b[0]-a[0] == width*1000 for a, b in zip(edges[::2], edges[1::2])),
            "Servo pulse width")
    return {"pulse_us": width, "period_us": 20_000}


def wiegand(pins, facility, card):
    """HID H10301: one pulse per line selection, two parity groups."""
    require(all(not (row["pins"] & row["oe"] & 3) for row in pins.rows),
            "Wiegand outputs must be open drain")
    events = sorted((time, line, level) for line in (0, 1) for time, level in pins.edges(line))
    require(len(events) == 52, "Wiegand pulse count")
    data = []
    starts = []
    for (a, line_a, low), (b, line_b, high) in zip(events[::2], events[1::2]):
        require(line_a == line_b and low == 0 and high == 1 and b-a == 50_000,
                "Wiegand pulse width, overlap or polarity")
        data.append(line_a)
        starts.append(a)
    require(all(b-a == 500_000 for a, b in zip(starts, starts[1:])), "Wiegand bit spacing")
    require(sum(data[:13]) % 2 == 0 and sum(data[13:]) % 2 == 1, "Wiegand parity")
    require((msb(data[1:9]), msb(data[9:25])) == (facility, card), "Wiegand facility/card")
    return {"facility": facility, "card": card}


def lcd(pins, command, character):
    """HD44780U four-bit write order and enable timing."""
    edges = pins.edges(1)
    require(len(edges) == 8 and [bit for _, bit in edges] == [1, 0]*4, "LCD enable count")
    data = []
    registers = []
    for (start, _), (end, _) in zip(edges[::2], edges[1::2]):
        require(end-start >= 450, "LCD enable high under 450 ns")
        for pin in (0, 2, 3, 4, 5):
            require(all(not (start-200 < t <= end+20) for t, _ in pins.edges(pin)),
                    "LCD register/data setup or hold")
        registers.append(pins.level(0, end))
        data.append(sum(pins.level(pin, end) << (pin-2) for pin in range(2, 6)))
    require(registers == [0, 0, 1, 1], "LCD RS command/data")
    require((16*data[0]+data[1], 16*data[2]+data[3]) == (command, character), "LCD nibble order or payload")
    require(edges[4][0]-edges[3][0] >= 37_000 and pins.end-edges[-1][0] >= 37_000,
            "LCD instruction execution gap")
    return {"address": command & 127, "data": character}


def dali(pins, address, data):
    """IEC 62386 forward frame, logic-level bus."""
    edges = pins.edges(0)
    require(edges and edges[0][1] == 0 and edges[0][0] >= 2_000_000, "DALI idle/start")
    start = edges[0][0]
    half = 416_675
    end = start+34*half
    require(pins.end-end >= 4*half and pins.level(0, end) == 1
            and all(time <= end for time, _ in edges), "DALI stop/idle length")
    require(all((time-start) % half == 0 for time, _ in edges), "DALI transition off half-bit grid")
    cells = []
    for i in range(17):
        first, second = (pins.level(0, start+(2*i+j)*half+half//2) for j in (0, 1))
        require(first != second, "DALI missing Manchester transition")
        cells.append(second)
    require(cells[0] == 1 and (msb(cells[1:9]), msb(cells[9:17])) == (address, data),
            "DALI forward payload")
    return {"address": address, "data": data}


def sent(pins, status, data, nominal_tick):
    """J2716 calibration ratio, fast channel and recommended CRC."""
    edges = pins.edges(0)
    require(len(edges) == 20 and [level for _, level in edges] == [0, 1]*10,
            "SENT calibration, data or pause pulse count")
    falls = [time for time, _ in edges[::2]]
    tick = (falls[1]-falls[0])/56
    require(abs(tick-nominal_tick) <= nominal_tick*0.2, "SENT calibration tick")
    require(all(abs((b[0]-a[0])/tick-5) <= 0.25 for a, b in zip(edges[::2], edges[1::2])),
            "SENT low pulse width")
    nibbles = []
    for first, second in zip(falls[1:], falls[2:]):
        ticks = (second-first)/tick
        nibble = round(ticks)-12
        require(abs(ticks-round(ticks)) < 0.25 and 0 <= nibble < 16, "SENT symbol duration")
        nibbles.append(nibble)
    # Simulate the transmitted data and CRC through a bit-serial remainder.
    # Feeding the received CRC leaves a zero residue.
    remainder = 5
    for nibble in nibbles[1:]:
        for bit in range(3, -1, -1):
            feedback = remainder >> 3
            remainder = ((remainder << 1) & 15) | ((nibble >> bit) & 1)
            if feedback:
                remainder ^= 13
    require(remainder == 0, "SENT CRC")
    require(nibbles[0] == status and tuple(nibbles[1:7]) == data, "SENT payload/status")
    return {"status": status, "data": list(data), "tick_ns": tick}


def serial(pins, edges, baud, count, stop_count, even_parity=False):
    """Find each start from an observed falling edge, then sample its frame."""
    bit_ns = 1_000_000_000 / baud
    width = 9+even_parity+stop_count
    falling = [time for time, level in edges if not level]
    stop = None
    data = []
    starts = []
    for _ in range(count):
        starts.append(next((time for time in falling if stop is None or time >= stop), None))
        require(starts[-1] is not None, "Serial missing start edge")
        start = starts[-1]
        levels = [pins.level(0, start+(i+0.5)*bit_ns) for i in range(width)]
        require(levels[0] == 0 and levels[-stop_count:] == [1]*stop_count, "Serial start/stop framing")
        if even_parity:
            require(sum(levels[1:10]) % 2 == 0, "Serial even parity")
        data.append(sum(level << i for i, level in enumerate(levels[1:9])))
        # Exact nominal bit rate may have been rounded to a whole clock.
        stop = start+width*bit_ns-25*width
    require(pins.end >= starts[-1]+width*bit_ns-25*width, "Serial incomplete final stop bit")
    require(not any(time >= stop for time in falling), "Serial unexpected trailing data")
    return data, starts, starts[-1]+width*bit_ns


def lin(pins, identifier, data):
    """LIN 2.2A break, sync, PID and enhanced checksum."""
    edges = pins.edges(0)
    require(len(edges) >= 4 and [level for _, level in edges[:3]] == [0, 1, 0], "LIN break/delimiter")
    require(edges[1][0]-edges[0][0] >= 13*1e9/19_200, "LIN short break")
    require(edges[2][0]-edges[1][0] >= 1e9/19_200, "LIN short delimiter")
    received, starts, end = serial(pins, edges[2:], 19_200, 5, 1)
    start = starts[0]
    sync_edges = [time for time, _ in edges if start <= time < start+9.5*1e9/19_200]
    require(received[0] == 0x55 and len(sync_edges) == 10
            and all(abs(b-a-1e9/19_200) <= 25 for a, b in zip(sync_edges, sync_edges[1:])),
            "LIN sync byte or rate")
    pid = received[1]
    require(pid & 63 == identifier, "LIN identifier")
    require((bin(pid & 0x57).count("1") % 2 == 0) and
            (bin(pid & 0xba).count("1") % 2 == 1), "LIN PID parity")
    require(received[2:4] == list(data), "LIN response data")
    checksum = pid
    for byte in received[2:]:
        checksum += byte
        checksum = (checksum & 255)+(checksum >> 8)
    require(checksum == 255, "LIN enhanced checksum")
    require(end-edges[0][0] <= (34+3*10)*1.4*1e9/19_200, "LIN frame exceeds nominal timing budget")
    return {"identifier": identifier, "data": list(data)}


def dmx512(pins, values):
    """ANSI E1.11 DMX512-A framing at the transceiver's logic pins."""
    edges = pins.edges(0)
    require(len(edges) > 3 and [bit for _, bit in edges[:3]] == [0, 1, 0], "DMX break")
    require(edges[1][0]-edges[0][0] >= 92_000, "DMX break under 92 us")
    require(edges[2][0]-edges[1][0] >= 12_000, "DMX mark after break under 12 us")
    frame, _, _ = serial(pins, edges[2:], 250_000, 3, 2)
    require(frame == [0, *values], "DMX start code or slot data")
    require(pins.end-edges[0][0] >= 1_204_000, "DMX break-to-break guard")
    require(pins.level(1, edges[0][0]) and pins.level(1, pins.end-25), "DMX driver disabled")
    return {"slots": list(values)}


def midi(pins, channel, key, velocity):
    """MIDI 1.0 Note On status and two seven-bit data bytes."""
    received, _, _ = serial(pins, pins.edges(0), 31_250, 3, 1)
    require(received == [0x90+channel, key, velocity] and all(value < 128 for value in received[1:]),
            "MIDI Note On payload")
    return {"channel": channel+1, "key": key, "velocity": velocity}


def modbus(pins, address, register, count):
    """Modbus over Serial Line V1.02 RTU octets and frame silence."""
    edges = pins.edges(0)
    received, starts, end = serial(pins, edges, 19_200, 8, 1, even_parity=True)
    require(received[:6] == [address, 3, *register.to_bytes(2, "big"), *count.to_bytes(2, "big")],
            "Modbus address, function or registers")
    # Process each input bit serially, including the received CRC, and test
    # the full message residue with the normal (unreflected) polynomial.
    crc = 0xffff
    for byte in received:
        for bit in range(8):
            feedback = (crc >> 15) ^ ((byte >> bit) & 1)
            crc = ((crc << 1) & 65535) ^ (0x8005 if feedback else 0)
    require(crc == 0, "Modbus CRC")
    char_ns = 11*1e9/19_200
    require(starts[0] >= 3.5*char_ns and pins.end-end >= 3.5*char_ns,
            "Modbus t3.5 frame separation")
    require(all(b-a-char_ns <= 1.5*char_ns for a, b in zip(starts, starts[1:])),
            "Modbus t1.5 inter-byte silence")
    de = pins.edges(1)
    require(len(de) == 2 and de[0][1] == 1 and de[1][1] == 0 and
            de[0][0] < starts[0] and de[1][0] >= end-25*11, "Modbus driver enable window")
    return {"address": address, "register": register, "count": count}

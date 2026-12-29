"""SWD target and wire monitor, Arm ADIv5 IHI 0031, chapter B4.

https://developer.arm.com/documentation/ihi0031/latest/
"""
from bisect import bisect_right

from firmware_protocols import require


def unpack_lsb(bits):
    return sum(bit << index for index, bit in enumerate(bits))


def digits(value, count):
    return [(value >> index) & 1 for index in range(count)]


def parity(value):
    return bin(value).count("1") % 2


def header(bits):
    require(len(bits) == 8 and bits[0] == bits[7] == 1 and bits[6] == 0
            and (sum(bits[1:5]) % 2) == bits[5], "SWD malformed request")
    return bits[1], bits[2], 4*bits[3] + 8*bits[4]


class Target:
    def __init__(self, data, read_ack, write_ack, bad_parity, lag):
        self.data, self.read_ack, self.write_ack = data, read_ack, write_ack
        self.bad_parity, self.lag = bad_parity, lag
        self.clock, self.drive = 0, (0, 0)
        self.phase, self.seen = "reset", []
        self.response = []
        self.turnaround = False
        self.release = None
        self.write_data = None
        self.receiving_write = False
        self.change = None

    def __call__(self, cycle, bus, outputs, oe):
        clock, data = bus & 1, (bus >> 1) & 1
        if clock and not self.clock:
            if self.phase == "reset":
                if data:
                    self.seen.append(data)
                elif len(self.seen) >= 50:
                    self.phase, self.seen = "switch", [data]
                else:
                    self.seen.clear()
            elif self.phase == "switch":
                self.seen.append(data)
                if len(self.seen) == 16:
                    if unpack_lsb(self.seen) == 0xe79e:
                        self.phase, self.seen = "second_reset", []
                    else:
                        self.phase = "disabled"
            elif self.phase == "second_reset":
                self.seen.append(data)
                if len(self.seen) >= 52 and self.seen[-2:] == [0, 0]:
                    self.phase, self.seen = "request", []
            elif self.phase == "read_turn":
                self.phase = "request"
            elif self.phase == "request":
                if self.seen or data:
                    self.seen.append(data)
                if len(self.seen) == 8:
                    try:
                        transfer = header(self.seen)
                    except ValueError:
                        self.phase = "disabled"
                    else:
                        self.seen = []
                        self.turnaround = True
                        self.phase = "turnaround"
                        if transfer == (0, 1, 0):
                            self.response = digits(self.read_ack, 3)
                            if self.read_ack == 1:
                                self.response += digits(self.data, 32) + [parity(self.data) ^ self.bad_parity]
                            self.release = "read_turn" if self.read_ack == 1 and not self.bad_parity else "disabled"
                        elif transfer == (0, 0, 8):
                            self.response = digits(self.write_ack, 3)
                            self.release = "write" if self.write_ack == 1 else "disabled"
                        else:
                            self.response, self.release = digits(4, 3), "disabled"
            elif self.phase == "write":
                if self.receiving_write:
                    self.seen.append(data)
                    if len(self.seen) == 33:
                        word = unpack_lsb(self.seen[:32])
                        if parity(word) == self.seen[32]:
                            self.write_data = word
                        self.phase = "disabled"
                else:
                    self.receiving_write = True
        elif self.clock and not clock:
            drive = (0, 0)
            if self.phase == "turnaround":
                if self.turnaround:
                    self.turnaround = False
                elif self.response:
                    drive = (2, self.response.pop(0)*2)
                else:
                    self.phase = self.release
            self.change = cycle + self.lag, drive
        if self.change is not None and cycle == self.change[0]:
            self.drive = self.change[1]
            self.change = None
        self.clock = clock
        return self.drive


def check(pins, data, write_word, read_ack, write_ack, bad_parity):
    edges = pins.edges(0)
    require(edges and len(edges) % 2 == 0, "SWD unpaired clocks")
    require(all(edges[i][1] == 1-(i % 2) for i in range(len(edges))), "SWD clock polarity")
    require(all(b[0]-a[0] == 500 for a, b in zip(edges, edges[1:])), "SWD clock spacing")
    times = [time for time, level in edges if level]
    wire = [pins.level(1, time) for time in times]
    host = [bool(pins.rows[bisect_right(pins.times, time)-1]["oe"] & 2) for time in times]
    i = wire.index(0)
    require(i >= 50 and all(host[:i]), "SWD initial line reset")
    require(unpack_lsb(wire[i:i+16]) == 0xe79e and all(host[i:i+16]), "SWD selection sequence")
    i += 16
    reset = i
    while i < len(wire) and wire[i]:
        i += 1
    require(i-reset >= 50 and wire[i:i+2] == [0, 0] and all(host[reset:i+2]),
            "SWD second line reset or idle")
    i += 2

    def request(index, expected, ack):
        require(header(wire[index:index+8]) == expected and all(host[index:index+8]),
                "SWD request address or direction")
        index += 8
        require(len(wire) >= index+4 and not any(host[index:index+4]),
                "SWD host-to-target turnaround")
        require(unpack_lsb(wire[index+1:index+4]) == ack, "SWD wire ACK")
        return index+4

    i = request(i, (0, 1, 0), read_ack)
    status = [unpack_lsb(digits(read_ack, 3)[::-1])]
    if read_ack == 1:
        require(not any(host[i:i+34]), "SWD read drive or target-to-host turnaround")
        require(unpack_lsb(wire[i:i+32]) == data and wire[i+32] == parity(data)^bad_parity,
                "SWD DPIDR wire data or parity")
        i += 34
        status.extend(data.to_bytes(4, "little"))
        status.append(0x80 if bad_parity else 0)
        if not bad_parity:
            i = request(i, (0, 0, 8), write_ack)
            status.append(unpack_lsb(digits(write_ack, 3)[::-1]))
            require(i < len(wire) and not host[i], "SWD write target-to-host turnaround")
            i += 1
            if write_ack == 1:
                require(all(host[i:i+33]) and unpack_lsb(wire[i:i+32]) == write_word,
                        "SWD SELECT data")
                require(wire[i+32] == parity(write_word), "SWD SELECT parity")
                i += 33
    else:
        require(i < len(wire) and not host[i], "SWD non-OK turnaround")
        i += 1
    require(len(wire[i:]) >= 8 and not any(wire[i:]) and all(host[i:]), "SWD idle or unexpected data phase")
    require(pins.rx() == status, "SWD result or read parity handling")
    return {"read_ack": read_ack, "write_ack": write_ack, "read_parity_error": bool(bad_parity)}

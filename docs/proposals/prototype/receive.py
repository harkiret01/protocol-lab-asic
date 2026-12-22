"""Proposal receive datapaths. Inputs are post-synchronizer digital levels."""


class UsbTokenReceiver:
    """Stream an IN token into a reflected CRC register and a status latch."""

    def __init__(self):
        self.line = 2
        self.edge = 0
        self.state = "idle"
        self.status = 0
        self.error = None
        self.reset_packet()

    def reset_packet(self):
        self.ones = self.count = self.header = self.fields = 0
        self.crc = 31

    def accept_bit(self, bit):
        if self.ones == 6:
            if bit:
                self.error = "stuff"
            self.ones = 0
            return
        self.ones = self.ones + 1 if bit else 0
        if self.count < 16:
            self.header |= bit << self.count
        else:
            feedback = (self.crc ^ bit) & 1
            self.crc = (self.crc >> 1) ^ (0x14 if feedback else 0)
            if self.count < 27:
                self.fields |= bit << (self.count - 16)
        self.count += 1

    def step(self, cycle, line):
        if line == self.line:
            return
        prior, width = self.line, cycle - self.edge
        self.line, self.edge = line, cycle
        if self.state == "idle":
            if (prior, line) == (2, 1):
                self.reset_packet()
                self.error = None
                self.status = 0
                self.state = "packet"
        elif self.state == "packet":
            # Each differential transition begins a zero, then all further
            # cells of that run are ones. Rephase at every transition.
            cells = (width + 13) // 27
            if prior not in (1, 2) or not 1 <= cells <= 7 or abs(width - 27 * cells) > 5:
                self.error = "line timing"
            else:
                self.accept_bit(0)
                for _ in range(cells - 1):
                    self.accept_bit(1)
            if line == 0:
                self.state = "eop"
            elif line == 3:
                self.error = "SE1"
                self.state = "idle"
        elif self.state == "eop":
            self.state = "idle"
            if line != 2 or not 27 <= width <= 60:
                self.error = "EOP"
            elif self.count != 32 or self.header != 0x6980 or self.ones == 6:
                self.error = "token framing"
            elif self.crc != 6:
                self.error = "CRC5"
            elif self.fields >> 7:
                self.error = "endpoint"
            if self.error is None:
                self.status = 0x80 | (self.fields & 0x7f)


class MiiReceiver:
    """Capture nibbles, stage them in one SRAM-sized slot and publish on good FCS."""

    def __init__(self):
        self.previous_clock = 0
        self.active = False
        self.low_nibble = None
        self.preamble = 0
        self.in_frame = False
        self.crc = 0xffffffff
        self.sram = bytearray(2048)
        self.length = 0
        self.packet = None
        self.status = None

    def step(self, clock, valid, nibble):
        rising = clock and not self.previous_clock
        self.previous_clock = clock
        if not rising:
            return
        if not valid:
            if not self.active:
                return
            if self.status is None:
                if not self.in_frame or self.low_nibble is not None or self.length < 64:
                    self.status = "truncated"
                elif self.crc != 0xc704dd7b:
                    self.status = "FCS"
                else:
                    self.packet = bytes(self.sram[:self.length])
                    self.status = "published"
            self.active = False
            return
        self.active = True
        if self.status is not None:
            return
        if self.low_nibble is None:
            self.low_nibble = nibble
            return
        byte = self.low_nibble | (nibble << 4)
        self.low_nibble = None
        if not self.in_frame:
            if byte == 0x55:
                self.preamble += 1
            elif byte == 0xd5 and self.preamble:
                self.in_frame = True
            else:
                self.status = "preamble"
            return
        if self.length >= 1518:
            self.status = "oversize"
            return
        self.sram[self.length] = byte
        self.length += 1
        # Forward-form division of wire bits including the incoming FCS.
        for bit in range(8):
            feedback = (self.crc >> 31) ^ ((byte >> bit) & 1)
            self.crc = ((self.crc << 1) & 0xffffffff) ^ (0x04c11db7 if feedback else 0)

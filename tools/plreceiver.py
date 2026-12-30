"""Cycle model of the Receiver datapath for already synchronized half samples."""

CRC_GOOD = 1
OVERFLOW = 2
STUFF_ERROR = 4
LOST_LOCK = 8
TIMEOUT = 16
PARTIAL = 32
MASK32 = 0xffffffff


class Receiver:
    def __init__(self):
        self.line = {"step": 0}
        self.sync_mask = 0
        self.sync_pattern = 0
        self.frame = {"end": 3}
        self.crc_mask = self.polynomial = self.initial = self.residue = 0
        self.live = False

    def configure(self, instruction, literal=None):
        op = instruction["op"]
        if op == "RXLINE":
            self.line = instruction
        elif op == "RXSYNC":
            self.sync_length = instruction["length"]
            self.gain = instruction["gain"]
            self.sync_mask = (1 << self.sync_length) - 1
            self.sync_pattern = instruction["pattern"] & self.sync_mask
        elif op == "RXFRAME":
            self.frame = instruction
        elif op == "RXPOLY":
            self.crc_mask = (MASK32 << (32 - instruction["width"])) & MASK32
            self.polynomial = literal & self.crc_mask
            self.initial = self.residue = 0
        elif op == "RXINIT":
            self.initial = literal & self.crc_mask
        elif op == "RXRES":
            self.residue = literal & self.crc_mask

    def ready(self):
        return (self.line["step"] and self.sync_mask and self.frame["end"] != 3
                and self.line["seed"] <= self.frame["run"]
                and (self.frame["end"] != 2 or self.line["pin"] != self.line["pair"]))

    def input_mask(self):
        mask = 1 << self.line["pin"]
        if self.frame["end"] == 2:
            mask |= 1 << self.line["pair"]
        return mask

    def begin(self, prior, start, window, timeout):
        self.address, self.limit = start, start + window
        self.budget = self.remaining = timeout * 16
        self.phase = self.edges = self.gap = 0
        self.level = (prior >> self.line["pin"]) & 1
        self.track_allowed = (self.frame["end"] != 2 or
                              (not self.level and ((prior >> self.line["pair"]) & 1)))
        self.tracking = self.synced = self.done = False
        self.observation = (False, None)
        self.parity = 0
        self.history = [0, 0]
        self.length = [0, 0]
        self.alignment = 0
        self.previous_cell = None
        self.missing_midpoint = False
        self.run = self.line["seed"]
        self.last_bit = self.sync_pattern & 1
        self.count = self.pack = self.status = 0
        self.crc = self.initial
        self.write = None
        self.live = True

    def recover(self, samples):
        step = self.line["step"]
        center = 2048 + step // 2
        changed = False
        cell = None
        for pins in samples:
            level = (pins >> self.line["pin"]) & 1
            if level != self.level:
                changed = True
                if not self.tracking:
                    self.tracking = True
                    self.phase = step // 2
                else:
                    error = (self.phase - step // 2 + 2048) % 4096 - 2048
                    self.edges = min(5, self.edges + 1)
                    gain = max(0, self.gain - int(self.edges < 5))
                    self.phase = (self.phase - (error >> gain)) % 4096
            self.level = level
            if self.tracking:
                after = self.phase + step
                if cell is None and self.phase <= center < after:
                    pair = (pins >> self.line["pair"]) & 1
                    cell = (level, not (level or pair))
                self.phase = after % 4096
        return changed, cell

    def finish(self, flags=0):
        self.status |= flags
        if self.synced and not self.status and self.crc_mask and self.crc == self.residue:
            self.status |= CRC_GOOD
        if self.count & 7:
            self.status |= PARTIAL
        if self.count & 31 and self.address < self.limit:
            self.queue_word()
        self.done = True

    def queue_word(self):
        self.write = self.address, self.pack
        self.address += 1

    def accept(self, bit):
        mode, threshold = self.frame["stuff"], self.frame["run"]
        if mode and self.run == threshold:
            self.run = int(mode == 2)
            expected = 0 if mode == 1 else self.last_bit ^ 1
            self.last_bit = bit
            if bit != expected:
                self.finish(STUFF_ERROR)
            return
        if mode == 1:
            self.run = self.run + 1 if bit else 0
        elif mode == 2:
            self.run = self.run + 1 if bit == self.last_bit else 1
        self.last_bit = bit
        slot = self.count & 31
        if not slot:
            self.pack = 0
        if self.address < self.limit:
            self.pack |= bit << (31 - slot if self.frame["msb"] else slot)
            if slot == 31:
                self.queue_word()
        else:
            self.status |= OVERFLOW
        self.count = min(65535, self.count + 1)
        feedback = (self.crc >> 31) ^ bit
        self.crc = ((self.crc << 1) & MASK32) ^ (self.polynomial if feedback else 0)

    def decode_cell(self, level, se0):
        end, target = self.frame["end"], self.frame["target"]
        if self.synced and end == 2 and se0:
            self.finish(STUFF_ERROR if self.frame["stuff"] and self.run == self.frame["run"] else 0)
            return
        if self.synced and end == 1 and self.gap >= target:
            self.finish()
            return
        prior, self.previous_cell = self.previous_cell, level
        code = self.line["code"]
        parity = 0
        if code == 2:
            parity = self.parity
            self.parity ^= 1
            if prior is None or (self.synced and parity != self.alignment):
                return
            if prior == level:
                if self.synced:
                    if end == 1:
                        self.missing_midpoint = True
                    else:
                        self.finish(LOST_LOCK)
                else:
                    self.history[parity] = self.length[parity] = 0
                return
            if self.missing_midpoint:
                self.finish(LOST_LOCK)
                return
        bit = (int(level == (prior if prior is not None else level ^ 1))
               if code == 1 else level) ^ self.line["invert"]
        if not self.synced:
            mask = self.sync_mask
            self.history[parity] = ((self.history[parity] << 1) | bit) & mask
            self.length[parity] = min(16, self.length[parity] + 1)
            if self.length[parity] >= self.sync_length and self.history[parity] == self.sync_pattern:
                self.synced = True
                self.alignment = parity
                self.remaining = self.budget
                self.gap = 0
            return
        self.accept(bit)
        if not self.done and end == 0 and self.count == target:
            if not self.frame["stuff"] or self.run != self.frame["run"]:
                self.finish()

    def tick(self, samples):
        """Consume the previous recovered observation, then enqueue the next one."""
        self.write = None
        self.remaining -= 1
        was_synced = self.synced
        edge, cell = self.observation
        self.observation = self.recover(samples) if self.track_allowed else (False, None)
        if edge:
            self.gap = 0
        elif cell is not None:
            self.gap = min(32767, self.gap + 1)
        if cell is not None:
            self.decode_cell(*cell)
        if not self.done and cell is not None and was_synced and self.synced and self.frame["end"] == 0:
            if self.count == self.frame["target"] and (not self.frame["stuff"] or self.run != self.frame["run"]):
                self.finish()
        if not self.done and self.remaining == 0:
            self.finish(TIMEOUT | (LOST_LOCK if self.synced else 0))

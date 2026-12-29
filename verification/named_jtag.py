"""Independent IEEE 1149.1 TAP, and pin scan monitor.

https://standards.ieee.org/ieee/1149.1/4484/
"""
from firmware_protocols import require

# Each row lists the destinations for TMS low and high respectively.
NEXT = {
    "reset": ("idle", "reset"), "idle": ("idle", "select_dr"),
    "select_dr": ("capture_dr", "select_ir"), "select_ir": ("capture_ir", "reset"),
    "capture_dr": ("shift_dr", "exit1_dr"), "capture_ir": ("shift_ir", "exit1_ir"),
    "shift_dr": ("shift_dr", "exit1_dr"), "shift_ir": ("shift_ir", "exit1_ir"),
    "exit1_dr": ("pause_dr", "update_dr"), "exit1_ir": ("pause_ir", "update_ir"),
    "pause_dr": ("pause_dr", "exit2_dr"), "pause_ir": ("pause_ir", "exit2_ir"),
    "exit2_dr": ("shift_dr", "update_dr"), "exit2_ir": ("shift_ir", "update_ir"),
    "update_dr": ("idle", "select_dr"), "update_ir": ("idle", "select_dr"),
}


class Tap:
    def __init__(self, start, identifier, user_data, ir_capture, lag):
        self.state = start
        self.identifier, self.user_data, self.ir_capture = identifier, user_data, ir_capture
        self.clock, self.shift, self.instruction, self.width = 0, 0, 15, 1
        self.lag, self.next_drive, self.drive = lag, None, (0, 0)

    def __call__(self, cycle, bus, pins, oe):
        clock, tms, tdi = bus & 1, (bus >> 1) & 1, (bus >> 2) & 1
        if clock and not self.clock:
            if self.state == "capture_ir":
                self.shift, self.width = self.ir_capture, 4
            elif self.state == "capture_dr":
                if self.instruction == 1:
                    self.shift, self.width = self.identifier, 32
                elif self.instruction in (2, 3):
                    self.shift, self.width = self.user_data, 8
                else:
                    self.shift, self.width = 0, 1
            elif self.state in ("shift_dr", "shift_ir"):
                self.shift = (self.shift >> 1) | (tdi << (self.width-1))
            self.state = NEXT[self.state][tms]
            if self.state == "reset":
                self.instruction = 1
        elif self.clock and not clock:
            if self.state == "update_ir":
                self.instruction = self.shift
            elif self.state == "update_dr" and self.instruction in (2, 3):
                self.user_data = self.shift
            drive = (8, (self.shift & 1)*8) if self.state in ("shift_dr", "shift_ir") else (0, 0)
            self.next_drive = cycle+self.lag, drive
        if self.next_drive and cycle == self.next_drive[0]:
            self.drive = self.next_drive[1]
            self.next_drive = None
        self.clock = clock
        return self.drive


def number(bits):
    return sum(bit << i for i, bit in enumerate(bits))


def check(pins, identifier, user_data, ir_capture, ir, write):
    edges = pins.edges(0)
    require(edges and len(edges) % 2 == 0 and edges[0][1] == 1,
            "JTAG invalid clock waveform")
    require(all(b[0]-a[0] == 500 for a, b in zip(edges, edges[1:])), "JTAG clock spacing")
    rises = [time for time, level in edges if level]
    tms = [pins.level(1, time) for time in rises]
    require(tms[:5] == [1]*5, "JTAG reset needs five TMS high clocks")
    # Decode scans using the TMS pin and IEEE state diagram. The final TMS
    # high clock in Shift-IR/DR shifts one bit before leaving that state.
    state = "reset"
    scans = []
    for index, time in enumerate(rises[5:], 5):
        phase = state
        state = NEXT[state][tms[index]]
        if phase in ("capture_dr", "capture_ir"):
            scans.append((phase[-2:], [], []))
        if phase in ("shift_dr", "shift_ir"):
            scans[-1][1].append(pins.level(2, time))
            scans[-1][2].append(pins.level(3, time))
    require(state == "idle" and [(kind, len(bits)) for kind, bits, _ in scans]
            == [("dr", 32), ("ir", 4), ("dr", 8)], "JTAG scan state or width")
    tx = [number(item[1]) for item in scans]
    rx = [number(item[2]) for item in scans]
    require(tx == [0, ir, write], "JTAG TDI scan data")
    require(rx == [identifier, ir_capture, user_data] and (rx[0] & 1) and (rx[1] & 3) == 1,
            "JTAG TDO scan data")
    require(pins.rx() == [*identifier.to_bytes(4, "little"), ir_capture << 4, user_data],
            "JTAG FIFO scan data")
    return {"idcode": identifier, "ir_capture": ir_capture, "dr": user_data}

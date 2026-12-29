"""Two-lane low-speed endpoint-zero firmware for the fixed ISA."""
from functools import lru_cache

from usb_ls_firmware import sync_and_pid, token_suffix, wire_levels

# Lane 0 drives the command strobe (2) and command selector (3,4).
# Lane 1 drives the USB pair (0,1) and the device-transmitting marker (5).
LISTENER_OWNER = 0x1c
RESPONDER_OWNER = 0x23
DEVICE = bytes.fromhex("12 01 00 02 00 00 00 08 fe ca 01 00 00 01 00 00 00 01")
CONFIG = bytes.fromhex("09 02 19 00 01 01 00 80 32 09 04 00 00 01 ff 00 00 00 07 05 81 03 08 00 0a")


def pid_cases(choices, fallback):
    source = []
    previous = 0
    for pid, label in choices:
        levels = list(wire_levels(bytes([pid]), 1, ones=1))
        assert len(levels) == 8
        expected = sum((line & 1) << bit for bit, line in enumerate(levels))
        source.extend((f"    XOR ISR, {previous ^ expected}", f"    JMP ZERO, {label}"))
        previous = expected
    return "\n".join(source + [f"    JMP {fallback}", ""])


def level_checks(levels, reject, *, first_wait=None):
    source = []
    for index, level in enumerate(levels):
        wait = 24 if index else first_wait
        if wait is not None:
            source.append(f"    WAIT_AT {wait}")
        for pin in (0, 1):
            condition = "PINLOW" if level & (1 << pin) else "PINHIGH"
            source.append(f"    JMP {condition}, {pin}, {reject}")
    return "\n".join(source) + "\n"


def end_of_packet(prefix, reject):
    return f"""
    LDI X, 16
{prefix}_se0:
    JMP PINHIGH, 1, {prefix}_j
    JMP PINHIGH, 0, {reject}
    JMP LOOP, {prefix}_se0
    JMP {reject}
{prefix}_j:
    MARK
    JMP PINHIGH, 0, {reject}
"""


def listener_program(address=0):
    expected = list(wire_levels(token_suffix(address), 1))
    if len(expected) != 16 or expected[0] != 2:
        raise ValueError("address requires an even unstuffed token suffix")
    sync = sync_and_pid("token", "discard").replace(
        "    LDI X, 3", "    JMP PINHIGH, 5, discard\n    LDI X, 3", 1)
    source = "listen:\n    WAIT HIGH, 1, 0x7fffff\n" + sync
    source += pid_cases(((0x69, "in_token"), (0x2d, "setup_token"),
                         (0xe1, "out_token"), (0xd2, "host_ack")), "discard")
    source += """
in_token:
    LDI Y, 1
    JMP suffix
setup_token:
    LDI Y, 2
    JMP suffix
out_token:
    LDI Y, 3
suffix:
"""
    # The first suffix zero reanchors the grid for the address and CRC.
    source += "    JMP PINLOW, 0, address_edge\n" * 24
    source += "    JMP discard\naddress_edge:\n    MARK\n"
    source += "    WAIT_AT 2\n"
    for index in range(2):
        encoded = sum((line & 1) << bit for bit, line in enumerate(expected[index * 8:index * 8 + 8]))
        source += f"""
    LDI X, 8
address_byte_{index}:
    JMP PINLOW, 0, address_j_{index}
    JMP PINHIGH, 1, discard
    JMP address_bit_{index}
address_j_{index}:
    JMP PINLOW, 1, discard
address_bit_{index}:
    IN LSB, 0
    JMP LOOP, address_next_{index}
    XOR ISR, {encoded}
    JMP NONZERO, discard
    JMP address_done_{index}
address_next_{index}:
    WAIT_AT 24
    JMP address_byte_{index}
address_done_{index}:
"""
        if index == 0:
            source += "    WAIT_AT 24\n"
    source += level_checks([0, 0], "discard", first_wait=24)
    source += end_of_packet("token_eop", "discard")
    source += """
    JMP YLOOP, writes
    PINS 0x1c, 4, 0x1c
    JMP clear
writes:
    JMP YLOOP, out
    PINS 0x1c, 12, 0x1c
    JMP clear
out:
    PINS 0x1c, 20, 0x1c
clear:
    DELAY 16
    PINS 0x1c, 0, 0x1c
    JMP listen
host_ack:
"""
    source += level_checks([0, 0], "discard", first_wait=24)
    source += end_of_packet("ack_eop", "discard")
    source += """
    LDI ISR, 0xd2
    PUSH
    JMP listen
discard:
    JMP PINHIGH, 0, discard
    JMP PINHIGH, 1, discard
    DELAY 25
    JMP PINHIGH, 0, discard
    JMP PINHIGH, 1, discard
    WAIT HIGH, 1, 0x7fffff
    JMP PINHIGH, 0, discard
    JMP listen
"""
    return source


def crc16(payload):
    state = 0xffff
    for value in payload:
        for bit in range(8):
            carry = (state ^ (value >> bit)) & 1
            state = (state >> 1) ^ (0xa001 if carry else 0)
    return (state ^ 0xffff).to_bytes(2, "little")


def packed_reply(packet, destination, *, reserve=0):
    levels = list(wire_levels(b"\x80" + packet, 2)) + [0, 0, 2, 3]
    indices = {2: 0, 1: 1, 0: 2, 3: 3}
    source = [f"    SYMOUT {len(levels)}"]
    for start in range(0, len(levels), 16):
        word = sum(indices[level] << (2 * bit)
                   for bit, level in enumerate(levels[start:start + 16]))
        source.append(f"    .word 0x{word:08x}")
    source.extend([f"    JMP {destination}"] * (max(reserve + 1 - len(source), 0) + 1))
    return "\n".join(source) + "\n"


def responder_program(packet=b"\x5a"):
    sync = sync_and_pid("data", "listen")
    # A missed DATA stage must rearm instead of faulting. Begin the SYNC
    # grid at the sampled start plus MARK's branch latency.
    sync = sync[sync.index("    LDI X, 3"):]
    source = """
    SYMCFG 0, 0x23, 0x22, 0x23
    SYMCFG 1, 0x23, 0x21, 0x23
    SYMCFG 2, 0x23, 0x20, 0x23
    SYMCFG 3, 0x23, 0, 0x20
    SYMDIV 24
listen:
    WAIT LOW, 2, 0x7fffff
    WAIT HIGH, 2, 0x7fffff
    JMP PINHIGH, 3, setup
    JMP PINHIGH, 4, out
    WAIT_AT 51
in_reply:
"""
    source += packed_reply(packet, "listen", reserve=7)
    source += """
setup:
    LDI Y, 1
    JMP seek_data
out:
    LDI Y, 2
seek_data:
    LDI X, 43
poll_data:
    JMP PINHIGH, 0, sop
    JMP LOOP, poll_data
    JMP listen
sop:
    MARK
""" + sync
    source += """
    JMP YLOOP, status_pid
""" + pid_cases(((0xc3, "setup_payload"),), "listen")
    source += "status_pid:\n" + pid_cases(((0x4b, "status_crc"),), "listen")
    # DATA1 ZLP has sixteen zero CRC bits. Repeated JK pairs preserve the
    # differential state and the CRC is checked in its entirety.
    source += """
status_crc:
    LDI Y, 1
    JMP first_zero
setup_payload:
    LDI Y, 2
first_zero:
""" + "    JMP PINLOW, 0, payload_edge\n" * 24 + """
    JMP listen
payload_edge:
    MARK
    JMP PINLOW, 1, listen
    JMP YLOOP, setup_body
    LDI X, 8
crc_pair:
    WAIT_AT 14
""" + "    JMP PINLOW, 1, crc_k\n" * 12 + """
    JMP listen
crc_k:
    MARK
    JMP PINLOW, 0, listen
    JMP LOOP, more_crc_pairs
    JMP eop
more_crc_pairs:
    WAIT_AT 14
""" + "    JMP PINLOW, 0, crc_j\n" * 12 + """
    JMP listen
crc_j:
    MARK
    JMP PINLOW, 1, listen
    JMP crc_pair
setup_body:
    LDI X, 7
    LDI Y, 8
    IN LSB, 0
    WAIT_AT 16
    JMP j_poll
"""
    # Data shifter for the restricted SETUP request profile. Payloads with
    # stuffing need a separate receive algorithm. Each edge reanchors the
    # nominal sampling grid, and the previous differential level is in PC.
    for previous, high, low, opposite in (("j", 1, 0, "k"), ("k", 0, 1, "j")):
        source += f"""
{previous}_next:
    WAIT_AT 24
{previous}_poll:
""" + f"    JMP PINLOW, {high}, {previous}_edge\n" * 10 + f"""
    JMP PINHIGH, {low}, listen
    IN LSB, {high}
    JMP LOOP, {previous}_next
    PUSH
    LDI X, 8
    JMP YLOOP, {previous}_next
    JMP skip_crc
{previous}_edge:
    MARK
    JMP PINLOW, {low}, listen
    IN LSB, {high}
    JMP LOOP, {opposite}_shifted
    PUSH
    LDI X, 8
    JMP YLOOP, {opposite}_shifted
    JMP skip_crc
{opposite}_shifted:
    WAIT_AT 16
    JMP {opposite}_poll
"""
    # CRC is checked by the host only for device replies. SETUP receive
    # currently checks the DATA0 PID, the eight captured bytes' timing,
    # and the presence of the CRC field and EOP.
    source += """
skip_crc:
    WAIT_AT 372
    LDI X, 31
seek_eop:
    JMP PINHIGH, 0, more_crc
    JMP PINLOW, 1, crc_end
more_crc:
    JMP LOOP, seek_eop
    JMP listen
crc_end:
    MARK
    WAIT_AT 30
    JMP PINHIGH, 0, listen
    JMP PINHIGH, 1, listen
""" + end_of_packet("setup_eop", "listen") + """
    JMP ack
eop:
""" + level_checks([0, 0], "listen", first_wait=29)
    source += end_of_packet("status_eop", "listen")
    source += """
ack:
    WAIT_AT 59
""" + packed_reply(b"\xd2", "listen")
    return source


def data_reply(pid, payload):
    return bytes([pid]) + payload + crc16(payload)


@lru_cache(maxsize=64)
def images(address=0, packet=b"\x5a"):
    from plasm import assemble

    return (assemble(listener_program(address))[0],
            assemble(responder_program(packet))[0])


def command(op, lane=0, address=0, value=0):
    return (op << 56) | (lane << 48) | (address << 32) | value


def response(word):
    if word >> 48 != 0xa500:
        raise ValueError(f"management command rejected: {word:016x}")
    return word & 0xffffffff


def batch(commands):
    """Yield SPI command words and return the one-frame-delayed results."""
    results = []
    for index, word in enumerate([*commands, command(0)]):
        raw = yield word
        if index:
            results.append(response(raw))
    return results


class ControlEndpoint:
    """Firmware loader and EP0 policy using SPI plus the public RX flags.

    Generator methods yield a 64-bit SPI command and receive its raw reply.
    The caller services the controller between USB transactions.
    """
    def __init__(self):
        self.words = [[], []]
        self.address = 0
        self.pending_address = None
        self.configured = False
        self.pending_configuration = False
        self.queue = []

    def load(self):
        self.words = list(images())
        commands = []
        for lane, (words, owner, modes) in enumerate(zip(
                self.words, (LISTENER_OWNER, RESPONDER_OWNER), (1, 3))):
            commands.extend([command(5, lane), command(10, lane), command(13, lane)])
            commands.extend(command(1, lane, pc, word) for pc, word in enumerate(words))
            commands += [command(3, lane, value=owner), command(14, lane, value=modes)]
        commands += [command(4, 0), command(4, 1)]
        yield from batch(commands)

    def patch(self, lane, words):
        if len(words) != len(self.words[lane]):
            raise ValueError("firmware patch changes store layout")
        changes = [command(1, lane, pc, word)
                   for pc, word in enumerate(words) if self.words[lane][pc] != word]
        if changes:
            yield from batch([command(5, lane), *changes, command(4, lane)])
            self.words[lane] = words

    def reset(self):
        self.address = 0
        self.pending_address = None
        self.configured = self.pending_configuration = False
        self.queue = []
        words = images()
        yield from self.patch(0, words[0])
        yield from self.patch(1, words[1])
        yield from batch([command(5, 0), command(5, 1), command(10, 0),
                          command(10, 1), command(4, 0), command(4, 1)])

    def setup(self, request):
        self.queue = []
        self.pending_address = None
        self.pending_configuration = False
        request_type, request_id = request[:2]
        value = int.from_bytes(request[2:4], "little")
        index = int.from_bytes(request[4:6], "little")
        length = int.from_bytes(request[6:8], "little")
        if (request_type, request_id, index) == (0x80, 6, 0) and value in (256, 512):
            descriptor = DEVICE if value == 256 else CONFIG
            content = descriptor[:length]
            chunks = [content[i:i + 8] for i in range(0, len(content), 8)]
            if len(content) < length and len(content) % 8 == 0:
                chunks.append(b"")
            self.queue = [data_reply(0x4b if i % 2 == 0 else 0xc3, chunk)
                          for i, chunk in enumerate(chunks)]
        elif (request_type, request_id, index, length) == (0, 5, 0, 0) and value < 128:
            if value % 2 == 0 and len(list(wire_levels(token_suffix(value), 1))) == 16:
                self.pending_address = value
                self.queue = [data_reply(0x4b, b"")]
        elif (request_type, request_id, index, length) == (0, 9, 0, 0) and value == 1:
            self.pending_configuration = True
            self.queue = [data_reply(0x4b, b"")]
        if not self.queue:
            self.queue = [b"\x1e"]

    def service(self, flags):
        if flags & 0x40:
            status, = yield from batch([command(6, 1)])
            level = (status >> 16) & 15
            if level == 8:
                pending = yield from batch([command(8, 1)] * 8)
                self.setup(bytes(value & 255 for value in pending))
                packet = self.queue[0]
                yield from self.patch(1, images(packet=packet)[1])
            elif level:
                # Partial capture after a malformed request. Drop it together
                # while stopped, so a subsequent clean SETUP can fill the FIFO.
                yield from batch([command(5, 1), command(10, 1), command(4, 1)])
        if flags & 0x20:
            ack, = yield from batch([command(8, 0)])
            if (ack & 255) != 0xd2:
                raise ValueError("unexpected token-lane event")
            if self.pending_address is not None:
                self.address = self.pending_address
                self.pending_address = None
                yield from self.patch(0, images(address=self.address)[0])
            if self.pending_configuration:
                self.configured = True
                self.pending_configuration = False
            if self.queue:
                self.queue.pop(0)
            packet = self.queue[0] if self.queue else b"\x5a"
            yield from self.patch(1, images(packet=packet)[1])

"""Sigrok configuration and expected wire payloads from the fixture inputs.

This module deliberately has no assembler, encoder, pin judge, or ISA imports.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Decoder:
    stack: str
    pins: tuple
    confidence: str
    annotations: str = ""


# {pin} substitutions are the VCD signal names. The LIN stack selects
# application annotations because its intentional BREAK exceeds a UART frame.
DECODERS = {
    "uart": Decoder("uart:rx={line}:baudrate={rate}", ("line",), "high"),
    "spi": Decoder("spi:clk={clk}:mosi={mosi}:miso={miso}:cs={cs}:cpol={pol}:cpha={pha}",
                   ("clk", "mosi", "miso", "cs"), "high"),
    "i2c": Decoder("i2c:scl={scl}:sda={sda}", ("scl", "sda"), "high"),
    "onewire": Decoder("onewire_link:owr={dq}", ("dq",), "medium",
                       "onewire_link=bit:reset:presence:warnings"),
    "ws2812b": Decoder("rgb_led_ws281x:din={din}", ("din",), "medium"),
    "nec": Decoder("ir_nec:ir={env}:polarity=active-high", ("env",), "low"),
    "can": Decoder("can:can_rx={rxd}:nominal_bitrate={rate}", ("rxd",), "medium",
                   "can=id:ide:dlc:data:ack-slot:eof:warnings"),
    "jtag": Decoder("jtag:tck={tck}:tms={tms}:tdi={tdi}:tdo={tdo}",
                    ("tck", "tms", "tdi", "tdo"), "medium"),
    "swd": Decoder("swd:swclk={clk}:swdio={dio}", ("clk", "dio"), "medium"),
    "ps2": Decoder("ps2:clk={clk}:data={data}", ("clk", "data"), "medium"),
    "i2s": Decoder("i2s:sck={clk}:ws={ws}:sd={data}", ("clk", "ws", "data"), "medium"),
    "midi": Decoder("uart:rx={line}:baudrate=31250,midi", ("line",), "low"),
    "dmx512": Decoder("dmx512:dmx={line}", ("line",), "medium", "dmx512=data:error"),
    "lin": Decoder("uart:rx={line}:baudrate=19200,lin", ("line",), "low", "lin"),
    "modbus": Decoder("uart:tx={line}:baudrate=19200:parity=even,modbus:cschannel=TX:scchannel=RX:framegap=28",
                      ("line",), "low", "uart=tx-warnings:tx-parity-err,modbus"),
    "wiegand": Decoder("wiegand:d0={d0}:d1={d1}:bitwidth_ms=4", ("d0", "d1"), "low"),
    "dali": Decoder("dali:dali={line}:polarity=active-low", ("line",), "low"),
    "usb": Decoder("usb_signalling:dp={dp}:dm={dm},usb_packet", ("dp", "dm"), "medium"),
}


@dataclass(frozen=True)
class Case:
    name: str
    program: str
    decoder: str
    runner: str
    fixture: object
    pins: tuple
    # Each rule defines an annotation stream and its exact expected sequence.
    expected: tuple
    # A probe signal freezes at its preceding level starting at this edge.
    freeze: tuple
    options: tuple = ()
    idle_tail_ns: int = 0
    # Synthetic start of a following PS/2 frame, this long after the capture.
    next_start_ns: int = 0
    # Each separate run selects one data class and its decoder warnings.
    streams: tuple = ()

    def stack(self):
        spec = DECODERS[self.decoder]
        mapping = dict(zip(spec.pins, (f"p{pin}" for pin in self.pins)))
        return spec.stack.format(**mapping, **dict(self.options))


def h(value, digits=2):
    return rf"(?:0x)?{value:0{digits}x}"


def serial(*values):
    return (r"(?:0x)?[0-9a-f]{2}", tuple(h(value) for value in values))


def tokens(selector, *patterns):
    return selector, patterns


def spi(mode, role, mosi, miso, fixture):
    device = role == "device"
    program = f"spi_{'device_' if device else ''}mode{mode}"
    return Case(program, program, "spi", "named" if device else "legacy", fixture,
                (0, 1, 2, 3), (serial(mosi), serial(miso)), (1, 1),
                (("pol", mode >> 1), ("pha", mode & 1)),
                streams=("spi=mosi-data:warnings", "spi=miso-data:warnings"))


def i2c(*events):
    # Standard 7-bit display (0x50); each ninth slot is compared independently.
    return (tokens(r"(?:start(?: repeat(?:ed)?)?|repeated start|stop|n?ack|(?:address|data)\s+(?:read|write):.*)",
                   *events),)


START, REPEAT, STOP = "start", "start repeat(?:ed)?|repeated start", "stop"
WRITE, READ = r"address write:\s*(?:0x)?50", r"address read:\s*(?:0x)?50"
ACK, NACK = "ack", "nack"


def data_write(byte):
    return rf"data write:\s*{h(byte)}"


def data_read(byte):
    return rf"data read:\s*{h(byte)}"


POINTER = (START, WRITE, ACK, data_write(0x10), ACK)


def vectors():
    uart = (
        ("uart_tx", 151, 0, 0x96, 115200),
        ("uart_rx", 282, 0, 0x99, 115200),
        ("uart_echo", 500, 1, 0x96, 115200),
        ("uart_transform", 756, 1, 0x33, 115200),
        ("uart_addressed", 1012, 1, 0x33, 115200),
        ("uart_echo_service", 151, 1, 0x96, 115200),
        ("pulse_uart_heldout", 0, 1, 0xa5, 500000),
    )
    for program, fixture, pin, value, baud in uart:
        runner = {"uart_echo_service": "service", "pulse_uart_heldout": "heldout"}.get(program, "legacy")
        yield Case(program, program, "uart", runner, fixture, (pin,), (serial(value),),
                   (pin, 2), (("rate", baud),))

    for mode in range(4):
        yield spi(mode, "controller", 0xa6, 0x9a, 311 + 8 * mode)
        yield spi(mode, "device", 0x96, 0x69, f"spi_device_mode{mode}_96_69_16_1_6")

    for rate, fixture in ((100, 339), (400, 344)):
        write = f"i2c_write_{rate}k"
        read = f"i2c_read_{rate}k"
        yield Case(write, write, "i2c", "legacy", fixture, (0, 1),
                   i2c(*POINTER, data_write(0xa5), ACK, STOP), (0, 13))
        yield Case(read, read, "i2c", "legacy", fixture + 4, (0, 1),
                   i2c(*POINTER, REPEAT, READ, ACK, data_read(0x5a), NACK, STOP), (0, 13))
    yield Case("i2c_device", "i2c_device", "i2c", "host", "i2c_device", (0, 1),
               i2c(*POINTER, data_write(0x9c), ACK, STOP,
                   *POINTER, REPEAT, READ, ACK, data_read(0x9c), NACK, STOP,
                   *POINTER, REPEAT, READ, ACK, data_read(0x9c), NACK, STOP,
                   START, r"address write:\s*(?:0x)?51", NACK, STOP), (0, 21))

    one_wire = (
        tokens(r".*", "Reset", "Presence: true",
               *(f"Bit: {byte >> bit & 1}" for byte in (0x33, 0x28) for bit in range(8))),
    )
    for fixture in ("onewire", "onewire_max_read_zero"):
        yield Case(fixture, "onewire_read_byte", "onewire", "firmware",
                   fixture, (0,), one_wire, (0, 12))
    yield Case("ws2812b", "ws2812b_tx", "ws2812b", "firmware", "ws2812b", (0,), (
        tokens(r"(?:rgb[:# ]\s*|#)?[0-9a-f]{6}", r"(?:rgb[:# ]\s*|#)?699600", r"(?:rgb[:# ]\s*|#)?81ff42"),
    ), (0, 41))
    yield Case("nec", "nec_tx", "nec", "firmware", "nec", (0,), (
        tokens(r"address:.*", rf"address:\s*{h(0x27)}"),
        tokens(r"command:.*", rf"command:\s*{h(0x92)}"),
    ), (0, 19))

    for rate in (125, 500):
        for role, scenario in (("tx", "ack"), ("rx_match", "valid")):
            program = f"can_{role}_{rate}k"
            yield Case(program, program, "can", "named", f"{program}_0_{scenario}_0", (1,), (
                tokens(r".*",
                       r"(?:base |standard )?identifier:\s*(?:291 \(0x0*123\)|(?:0x)?0*123)",
                       r"identifier extension bit: standard frame",
                       r"data length code:\s*2",
                       r"data(?: byte)?(?: 0)?:\s*(?:0x)?00",
                       r"data(?: byte)?(?: 1)?:\s*(?:0x)?ff",
                       r"ACK slot: ACK", r"End of frame"),
            ), (1, 10), (("rate", rate * 1000),))
    scans = (("DR", 32, 0, 0x12345679), ("IR", 4, 2, 5), ("DR", 8, 0xa5, 0x3c))
    scan_annotations = tuple(
        rf"{reg} {direction}: {value:0{width}b} \(0x0*{value:x}\), {width} bits"
        for reg, width, tdi, tdo in scans
        for direction, value in (("TDI", tdi), ("TDO", tdo))
    )
    yield Case("jtag", "jtag_host", "jtag", "named", "jtag_host_0_reset_0", (0, 1, 2, 3), (
        tokens(r"(?:IR|DR) TD[IO]:.*", *scan_annotations),
    ), (3, 5))
    yield Case("swd", "swd_host", "swd", "named", "swd_host_0_0", (0, 1), (
        tokens(r"(?:data[: ]+)?(?:0x)?[0-9a-f]{8}",
               r"(?:data[: ]+)?(?:0x)?2ba01477", r"(?:data[: ]+)?(?:0x)?01000000"),
    ), (1, 12))
    for role, fixture, value in (
        ("host_rx", "ps2_host_rx_2_30000", 0x96),
        ("keyboard_tx", "ps2_keyboard_tx_3_40000", 0x1c),
    ):
        program = f"ps2_{role}"
        data = tuple(value >> bit & 1 for bit in range(8))
        wire = (0, *data, 1 - sum(data) % 2, 1)
        yield Case(program, program, "ps2", "named", fixture, (0, 1), (
            tokens(r"[01]", *(str(bit) for bit in wire)),
            tokens(r"Data:.*", rf"Data: {value:02x}"),
            tokens(r"(?:Start bit|Parity OK|Stop bit)", "Start bit", "Parity OK", "Stop bit"),
        ), (0, 8), next_start_ns=50_000)
    yield Case("i2s", "i2s_tx", "i2s", "named", "i2s_tx_96a5_6996", (0, 2, 1), (
        tokens(r"left(?: channel)?:.*", r"left(?: channel)?:\s*(?:0x)?0*96a5"),
        tokens(r"right(?: channel)?:.*", r"right(?: channel)?:\s*(?:0x)?0*6996"),
    ), (1, 7))
    yield Case("midi", "midi_note", "midi", "named", "midi_note_0_60_64", (0,), (
        tokens(r".*\bnote (?:on|off)\b.*",
               r"(?=.*\bnote on\b)(?=.*\b(?:channel|ch)\s*[:=]?\s*1\b)"
               r"(?=.*\b(?:60|c[- ]?[45])\b)(?=.*\b(?:velocity|vel)\s*[:=]?\s*64\b).*"),
    ), (0, 8))
    yield Case("dmx512", "dmx512_tx", "dmx512", "named", "dmx512_tx_96_69", (0,), (
        # The direct decoder's data stream carries slot 0 followed by channels
        # 1 and 2, each as decimal and hex. Compare every selected annotation,
        # including errors.
        tokens(r".*", *(rf"{value} / 0x{value:x}" for value in (0x00, 0x96, 0x69))),
    ), (0, 7))
    yield Case("lin", "lin_master", "lin", "named", "lin_master_12_00ff", (0,), (
        tokens(r".*",
               "Break condition", "Sync", r"ID: 12 Parity: 2 \(ok\)",
               r"Data: 0x00", r"Data: 0xff", r"Checksum: 0x6d"),
    ), (0, 14), idle_tail_ns=1_100_000)
    yield Case("modbus", "modbus_rtu", "modbus", "named", "modbus_rtu_17_107_3", (0,), (
        tokens(r".*", r"(?:slave|server) ID: 17", r"Function 3: Read Holding Registers",
               r"Start at address 0x6b / 30108", r"Read 3 units of data", r"CRC correct"),
    ), (0, 14))
    wiegand_payload = f"{0x12:08b}{0x3456:016b}"
    even = wiegand_payload[:12].count("1") % 2
    odd = 1 - wiegand_payload[12:].count("1") % 2
    wiegand_wire = f"{even}{wiegand_payload}{odd}"
    yield Case("wiegand", "wiegand26", "wiegand", "named", "wiegand26_12_3456", (0, 1), (
        tokens(r"[01]", *wiegand_wire),
        tokens(r"\d+ bits.*", f"26 bits {wiegand_wire}"),
    ), (0, 12), idle_tail_ns=4_000_000)
    yield Case("dali", "dali_forward", "dali", "named", "dali_forward_01_20", (0,), (
        tokens(r"Raw data:.*", r"Raw data: 01", r"Raw data: 20"),
    ), (0, 12))

    data0 = r"data0\b.*\bff\s+7e\b.*"
    packets = r"(?:data[01]|ack|nak|in|out|setup)\b.*"
    for program, expected in (
        ("usb_ls_data0_tx", (data0,)),
        ("usb_ls_data0_tx_36mhz", (data0,)),
        ("usb_ls_rx_36mhz", (data0, r"ack\b.*")),
        ("usb_ls_nak_36mhz", (r"in\b.*(?:\b42\b|\b0x2a\b).*", r"nak\b.*")),
    ):
        yield Case(program, program, "usb", "host", program, (0, 1),
                   (tokens(packets, *expected),), (0, 10))


CASES = tuple(vectors())


def select_cases(prefix):
    exact = [case for case in CASES if case.name == prefix]
    return exact or [case for case in CASES
                     if prefix is None or prefix == case.decoder or case.name.startswith(prefix)]


def validate_table():
    for case in CASES:
        assert len(set(case.pins)) == len(case.pins) == len(DECODERS[case.decoder].pins)
        assert case.freeze[0] in case.pins and case.freeze[1] > 0
        assert case.stack()
        assert not case.idle_tail_ns or case.runner == "named"
        assert not case.next_start_ns or case.decoder == "ps2"
        assert not case.streams or len(case.streams) == len(case.expected)
        for selector, patterns in case.expected:
            re.compile(selector)
            for pattern in patterns:
                re.compile(pattern)

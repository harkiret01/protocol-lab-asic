# Firmware protocol implementation notes

## Classical CAN

Bosch CAN 2.0 Part A defines base frame fields, CRC, bit stuffing, arbitration and acknowledgement. Use TXD/RXD on an external transceiver so dominant/recessive combination is in the bus. Use a constant sample point and compare RXD with the transmitted arbitration bit. An exact-match receiver compares a prevalidated physical frame and can acknowledge it without computing CRC in the slot. This uses the incoming wire as the decision source and retains the programmed payload as an explicit restriction.

The model tests use polynomial long division and independent stuffing/decoding for the wire judge. They corrupt the CRC delimiter, remove the ACK drive, force an incorrect ACK status, and extend drive enable past the arbitration-loss bit. A two-flop digital observation delay is modeled. Neither these cases nor the firmware validate oscillator tolerance, hard synchronization beyond start of frame, or analog transceiver timing. [Bosch CAN 2.0 Part A](https://www.bosch-semiconductors.com/media/ip_modules/pdf_2/canliteratur/can2spec.pdf)

## SWD

Arm ADIv5 chapter B4 defines SWJ switching, the LSB-first packet, one-clock turnaround, wire ACKs and even parity. The program duplicates a short receive loop to represent parity in the program counter. It pushes the ACK in wire order interpreted MSB first (OK 4, WAIT 2, FAULT 1), followed on a successful read by four little-endian bytes and a parity status (0 or 0x80). A bad parity status means discard the four bytes. The DP SELECT write ACK follows if attempted. The write uses host parity. The target observes request fields on the wire, then changes SWDIO while SWCLK is low. The monitor checks both directions and checks that host OE is released for sampled turnaround and read phases. Inverted write parity and suppressed read parity status falsify the tests. The two selected target delays are digital stimulus points, without a claim about the full electrical timing range of ADIv5 targets. [Arm IHI 0031](https://developer.arm.com/documentation/ihi0031/latest/)

## JTAG

IEEE 1149.1 defines the TAP state diagram, five-clock reset, capture/shift/update phases, and shift on the same rising clock that exits Shift-IR or Shift-DR. The firmware explicitly visits Run-Test/Idle after reset and each scan. An independent state-machine target starts in each TAP state, drives TDO at falling TCK plus one of two selected launch delays, and loads its user data register on Update-DR. The waveform monitor reconstructs scans from TCK/TMS and checks both scan directions. Reducing reset to four clocks and reversing IR bit order falsify the tests. The mock target's 4-bit IR and 8-bit user DR are explicit fixture parameters, with IDCODE loaded after reset. [IEEE 1149.1](https://standards.ieee.org/ieee/1149.1/4484/)

## PS/2

The PS/2 keyboard/mouse link uses open collector lines with the device supplying clocks in either direction. The host samples device transmissions on falling clock edges and sets command bits during a device-driven low phase for sampling on the rising edge. Host request-to-send inhibits clock for at least 100 µs before releasing it with data low. Hosts then wait for device clocking and a separate link ACK. Receive and keyboard TX track parity in control flow. The command example responds with FA to valid Enable Scanning and FE to a parity error or unsupported command. It models a single command and response, without storing a persistent keyboard scanning state. The judge checks 30–50 µs clock phases, minimum data setup, open-drain OE, odd parity, framing and physical link ACK. Short inhibit, missing ACK, bad parity and wrong response status are exercised. [The PS/2 Mouse/Keyboard Protocol](https://www.burtonsys.com/ps2_chapweske.htm)

## SPI device

Motorola's SPI formats define idle polarity, the first versus second sample edge, and first-bit preload when CPHA is zero. Unrolling removes the taken branch between edge detection and MISO update. In the synchronized model, an edge applied after core edge C is first visible at C+3 and the following OUT executes at C+5. A five-clock SCK half-period has positive digital margin for any strictly interior peer phase. Six core clocks per half-period leave a full additional 25 ns. The 4 MHz 0x96/0x69 vector spans all 24 interior integer-nanosecond offsets. Other vectors and the six-clock rate use the endpoint offsets. The cases vary CS start cycle, check ownership, and reject a four-clock half-period and reversed MOSI assembly. These rates apply to this bounded one-byte program with the documented CS setup and selected-clock profile. [Motorola M68HC11E reference manual](https://www.nxp.com/docs/en/reference-manual/M68HC11E.pdf)

## DShot600, I²S and 74HC595

DShot600 encodes each bit's value in the high duration. The program starts each bit high, uses OUT at the zero cutoff, and forces it low at the one cutoff. This keeps a fixed cell grid with either value, including at the FIFO byte boundary. The judge checks high widths, cell intervals and the XOR checksum. It also exercises a corrupted checksum and an incorrect pulse width. [Betaflight DShot protocol](https://www.betaflight.com/docs/development/API/Dshot)

I²S Word Select changes one bit clock before the next MSB. The firmware updates it with the falling SCK edge immediately before the preceding channel's LSB. The checker decodes both channels from SD, WS and SCK, measures SD setup, and rejects loss of the WS lead or reversed serial bit order. [NXP UM11732 I²S bus specification](https://www.nxp.com/docs/en/user-manual/UM11732.pdf)

The 74HC595 shifts on SHCP's rising edge and copies to output storage only on STCP's rising edge. The program shifts the farthest byte first, then latches both registers. The waveform checker rejects missing latch and reversed shift order. [TI SN74HC595 datasheet](https://www.ti.com/lit/ds/symlink/sn74hc595.pdf)

## Additional pulse and parallel examples

The RC servo example implements the conventional high pulse and 20 ms refresh used by analog hobby servos. An independent edge check rejects a shortened period. The width parameter covers the selected 1–2 ms range, with mechanical position outside digital verification. [Pololu servo interface timing](https://www.pololu.com/blog/17/servo-control-interface-in-detail)

H10301 uses 24 facility/card bits with leading even and trailing odd parity across 12-bit groups. The example schedules separate open-drain D0 and D1 pulses. The checker verifies the selected pulse timing, excludes overlap, and detects inverted parity. [HID Understanding Card Data Formats](https://www.hidglobal.com/sites/default/files/resource_files/understanding_card_data_formats_wp_en.pdf)

The HD44780U four-bit interface writes the high nibble first and latches data on falling E. Fixed delays meet the example's command/data and enable timing without a busy read. The 60 µs guard allows the datasheet’s 37 µs write execution interval at nominal 270 kHz to scale down to the 190 kHz oscillator limit. Short E-high and insufficient instruction time falsify the pin tests. The scope is a display already in 4-bit mode. [Hitachi HD44780U datasheet](https://www.sparkfun.com/datasheets/LCD/HD44780.pdf)

DALI uses a 16-bit Manchester-coded forward payload, one start bit and an idle stop interval. Digital tests use a logic-level abstraction of the transceiver and reject a shortened stop interval. [DALI Alliance standards directory](https://www.dali-alliance.org/dali/standards.html)

SENT calibration precedes the status, data and CRC symbols. The receiver measures tick from successive falling edges and uses a bit-serial CRC residue check. The host uses a nibble lookup CRC and prepares one frame with a pause pulse. The last data-to-pause interval can be falsified by changing the CRC nibble duration without changing the encoder or checker. [SAE J2716](https://www.sae.org/standards/content/j2716_201604/)

## Additional asynchronous serial examples

LIN uses a long break, a recessive delimiter, 0x55 sync and a protected ID followed by the published response. PID parity and end-around carry checksum are checked on data sampled from TXD. Deliberately incorrect versions of each are exercised. [LIN 2.2A specification](https://www.lin-cia.org/fileadmin/microsites/lin-cia.org/resources/documents/LIN_Specification_Package_2.2A.pdf)

DMX512-A uses 250 kbit/s 8N2, a timed break/mark, start code and data slots. The monitor checks start code, slot values and the post-packet break-to-break guard. A different start code and short mark falsify the case. [ESTA ANSI E1.11 published documents](https://tsp.esta.org/tsp/documents/published_docs.php)

MIDI uses 31.25 kbit/s 8N1 and one status followed by seven-bit data bytes. The monitor rejects the wrong status even when all serial framing is valid. [MIDI 1.0 message summary](https://midi.org/summary-of-midi-1-0-messages)

Modbus RTU adds byte parity and a frame CRC to asynchronous serial. The host constructs a function 03 request with the reflected CRC. The verifier checks the same request from sampled bits and independently checks its CRC by residue against the normal polynomial. It also checks that driver enable encloses the byte stream and that t1.5 and t3.5 spacing are respected. A corrupted trailing CRC byte and insufficient t3.5 silence falsify the cases. [Modbus over Serial Line V1.02](https://www.modbus.org/docs/Modbus_over_serial_line_V1_02.pdf)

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

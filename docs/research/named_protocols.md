# Firmware protocol implementation notes

## Classical CAN

Bosch CAN 2.0 Part A defines base frame fields, CRC, bit stuffing, arbitration and acknowledgement. Use TXD/RXD on an external transceiver so dominant/recessive combination is in the bus. Use a constant sample point and compare RXD with the transmitted arbitration bit. An exact-match receiver compares a prevalidated physical frame and can acknowledge it without computing CRC in the slot. This uses the incoming wire as the decision source and retains the programmed payload as an explicit restriction.

The model tests use polynomial long division and independent stuffing/decoding for the wire judge. They corrupt the CRC delimiter, remove the ACK drive, force an incorrect ACK status, and extend drive enable past the arbitration-loss bit. A two-flop digital observation delay is modeled. Neither these cases nor the firmware validate oscillator tolerance, hard synchronization beyond start of frame, or analog transceiver timing. [Bosch CAN 2.0 Part A](https://www.bosch-semiconductors.com/media/ip_modules/pdf_2/canliteratur/can2spec.pdf)

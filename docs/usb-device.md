# Low-speed USB firmware at 36 MHz

This branch retains the 40 MHz DATA0 image. At 36 MHz, 24 clocks give
666.667 ns per USB cell. At 40 MHz, 27 clocks give 675 ns (1.23% slow). The
pin judge decoded DATA0, payload `ff 7e`, CRC16, three stuffed bits, 48 clocks
of SE0 and 24 of driven J. It rejected changed CRC16, rate and SE0 width.
36 MHz lengthens the setup period. The archived 40 MHz routed setup and hold
results are the only physical timing evidence.

| Image | Words | Options | Scope |
|---|---:|---|---|
| `usb_ls_data0_tx_36mhz` | 11 | Shifter (USB and Ethernet send) | Fixed DATA0 |
| `usb_ls_rx_36mhz` | 137 | L1 (early fetch) | Streaming PID, payload and FCS bytes |
| `usb_ls_nak_36mhz` | 215 | L1 and Shifter | Address 42, endpoint zero. IN → NAK. OUT + CRC-valid DATA0/1 ZLP → NAK. SETUP token → FIFO byte `2d`. |

One lane uses D+ on pin 0 and D− on pin 1. The reply image owns both pins. An
external low-speed transceiver and idle bias are assumed. Electrical and
clock-tolerance measurements on the board are PENDING.

## Receive schedule

A start WAIT timestamps the first K with the pad synchronizer in the path.
Firmware checks eight SYNC cells and encodes the previous line state in the
PC. X counts bits to PUSH and Y counts ones down to the required stuffed
transition. SYNC contributes one trailing one; a zero reloads Y to six.
`WAIT_AT` advances a 24-clock grid until an edge reanchors it.

- At a normal grid anchor A, ten one-clock tests of the previous high pin run
  at A+2 through A+11. A+12 checks the opposite pin. A+13 shifts a one into ISR.
  A+14 tests Y. The taken path tests X at A+16. On byte completion A+17 pushes,
  A+18 reloads X, A+19 jumps and A+21 executes the next wait. The extra jump
  after a reanchor makes the following poll and its latest wait two clocks
  later.
- On a detected transition at D, the taken branch reaches MARK at D+2.
  D+3 checks the other pin and D+4 shifts a zero on a differential transition.
  D+5 reloads Y, D+6 tests X, and the path reaches the next wait by D+9.
  The reset grid targets D+18. The stuffed-bit path marks and reloads Y
  without shifting or touching X.
- If both pins are low on a detected transition, the EOP path checks SE0 at
  MARK+33 and J at MARK+57, then checks byte alignment and rearms. Invalid
  framing halts. Bytes already pushed stay visible to the host. Idle WAITs
  time out after about 233 ms; the host then needs to restart the lane.

A maximum-size DATA packet has 96 unstuffed cells through CRC16. The seven
leading SYNC zeros leave at most 14 stuff cells, so drift before EOP can reach
40.21 clocks at −1.5% on a fixed grid. A legal stuffed stream provides a
transition at least every seven cells, limiting the
open-loop rate drift between edges to 2.56 clocks at that rate. The minimum
observed IN-to-nearest-pin-edge distance was 4.00 clocks on the two tested
maximum-length patterns. The model uses ideal two-clock synchronizers without
analog skew, jitter or metastability. Protocol basis is USB 2.0 §§7.1.7–7.1.13,
7.1.18.1, 8.2–8.5 and Chapter 9. [USB-IF specification](https://www.usb.org/document-library/usb-20-specification)

## Scope and replay

The receiver sweep covers every complementary PID, selected tokens, zero- and
eight-byte DATA0/1 patterns, six-one runs starting at all 59 payload offsets,
terminal stuffing and all distinct sampled edge alignments at nominal and
±1.5% (93 packets, 22,054 cases). Two maximum packet patterns add 448 cases
at ±0.25%. Defects include bad SYNC, a bad stuff bit, short/missing EOP and
28 mid-byte truncations. The 106 back-to-back cases use the two-bit minimum
after SE0-to-J. Full-length reception uses
immediate model draining. Eleven pushes arrive in 1,920 clocks on an unstuffed
full packet. Even two ideal 1,024-clock management frame intervals exceed
that span, so the public FIFO cannot guarantee three pops in time.

The restricted responder returned 526 NAKs, 65.000–65.998 clocks
(2.708–2.750 bits) from SE0-to-J, and stayed silent for 444 nominal negative
cases. The scripted enumeration peer exercises reset, device/configuration
descriptors, delayed address change, configuration, NAK retry and a lost ACK.
The firmware fails the first address-zero SETUP. Enumeration and RTL results
are PENDING.

Raw RX forwards corrupt bytes before packet validation. The restricted
responder checks fixed token and ZLP CRC patterns. General CRC16 checking is
absent. An ACK based on unchecked receive data could commit corrupted data
and advance a toggle. The implementation fails USB compliance. A serial CRC16
accumulator with a packet-valid flag would supply the missing integrity
primitive. Guaranteed undrained capture of one maximum packet needs 11 FIFO
entries. Endpoint state and descriptor service still need implementation.

```sh
PYTHONPATH=tools python3 verification/usb_36mhz_tx.py
PYTHONPATH=tools python3 verification/usb_ls_rx.py
PYTHONPATH=tools python3 verification/usb_ls_nak.py
PYTHONPATH=tools python3 verification/usb_ls_enumeration_check.py
cd test && make SIM=icarus COCOTB_TEST_FILTER='test_usb_36mhz_'
```

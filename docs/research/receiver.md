# Receiver design and verification notes

Receiver uses the existing synchronous instruction store for packed captures.
The engine is the only writer during capture, and the store's validity register
uses the same write pulse for host and Receiver writes. The wide resume sum
must fit before arming. The write enable independently checks the live PC and
resume address on each beat. This preserves the instruction fetch and write
ordering under STOP and reset. The previous Shifter (USB and Ethernet send)
port reuse and L1 (early fetch) response tag were the local design references.
The phase loop starts from the coordinator's two-sample integer loop and adds
a registered cell observation and a programmable correction shift.

- **IEEE 802.3.** Clauses 3 and 14 define the wire bit order, minimum MAC frame,
  FCS and Manchester mapping used in the fixtures. The input model starts at
  logic-level Manchester after an analog receiver. The bench checks both a
  minimum frame and a 98-byte IPv4 ICMP echo request, including the IPv4
  and ICMP checksums for the latter. Its FCS judge uses an
  independent serial normal-order remainder while the stimulus uses
  `binascii.crc32`. An FCS bit flip, a cut and reversed polarity falsify
  acceptance. Link pulses, TP_IDL waveform shaping, magnetics and link
  negotiation are outside the digital fixtures.
  [IEEE 802.3-2022](https://standards.ieee.org/ieee/802.3/10422/) · [RFC 791](https://www.rfc-editor.org/rfc/rfc791) · [RFC 792](https://www.rfc-editor.org/rfc/rfc792)
- **USB 2.0.** Chapters 7 and 8 supply the low-speed J/K mapping, NRZI
  transition convention, six-ones insertion rule, PID complement and CRC5/
  CRC16. The independent judge checks the two-cell SE0 and return to J.
  Receiver hardware uses one recovered SE0 observation for framing, and
  firmware selects the expected PID as part of sync. Tests corrupt the CRC,
  truncate the body, continue transitions without SE0, suppress inserted
  stuff bits, expand the payload past the low-speed limit and swap the pair.
  [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification)
- **CAN 2.0.** The generic equal-bit mode can de-stuff a known region and
  include its CRC field in a residue check. Full frame receive needs a
  data-dependent end of the stuffed region from frame type and DLC, then
  separate delimiter, ACK and EOF rules. The static Receiver configuration
  cannot make that transition mid-frame, so this branch does not offer
  `can_frame_rx`. The equal-bit model test exercises a correct and an
  incorrect inserted bit. [Bosch CAN 2.0 Part A](https://www.bosch-semiconductors.com/media/ip_modules/pdf_2/canliteratur/can2spec.pdf)
- **Invented format.** A 12-bit sync `0xd2b` is followed by nine
  three-bit data symbols mapped to four wire bits each and a one-bit marker
  of 1. Symbols 0–7 map to nibbles 9, 6, A, 5, C, 3, B and 4, in that order.
  Seven CRC bits follow the coded body. The wire is negative-logic NRZ at
  8 Mbit/s with idle high, no stuffing and MSB-first packing. CRC-7 uses
  `x^7 + x^5 + x^3 + x + 1`, initial state `0x52` and expected zero residue.
  The judge divides the full bit polynomial and rejects a CRC bit flip, a
  cut and reversed polarity. The final partial byte exercises length and
  packing independently of the CRC flag.
- **CDC and timing.** The falling capture flop feeds a rising synchronizer
  through a half-cycle path. At 40 MHz and 60% high duty, that path gets 10 ns
  before setup, clock skew and uncertainty. The longest anticipated
  rising-domain path applies two dependent phase corrections and phase-center
  tests before the observation register. Clock recovery leaves CRC and
  packing on the other side of that register. Physical verification needs
  corresponding STA path reports and confirmation that both synchronizer
  stages survive mapping. The ideal pin samples in Python do not give an
  MTBF or pad-slew estimate. [Synchronizer references](BIBLIOGRAPHY.md#14-fourteen-ways-to-fool-your-synchronizer)

## Reproduction and coverage

Run `python3 verification/receiver_checks.py` for the packet, defect,
reservation, cancellation and compatibility scenarios. The disabled-model
check compares 256 generated cases, 128 clocks each, with the base interpreter
from `3c1e9a1`. The geometry check exercises all 65,536 eight-bit PC/window
pairs at RXIN. The geometry result covers acceptance and computed endpoints
in the Python model.

For the finite timing sweep, run
`python3 verification/receiver_checks.py --sweep eth --duty 0.5 --seed-base 230000`
and repeat with `usb` and `nrz`, duty values 0.4, 0.5 and 0.6, and the second
seed base 470000. Each run prints source, program and constraint hashes,
Python version, exact error counts per point and a first failing input.
Each group tests 16 equally spaced phases across one 25 ns core clock
(one-eighth of a nominal half-clock sample). The transmitter moves each
data edge independently within the stated jitter interval. The Ethernet
idle return and USB SE0 are deterministic fixture end markers.

| Digital protocol | Clock errors tested | Clean across all phases, duties and seeds | First failing jitter tested |
|---|---:|---:|---:|
| 10BASE-T, 64- and 98-byte frames | −200, 0, +200 ppm | ±12 ns | ±14 ns, 196 / 576 failed |
| USB low-speed OUT, DATA0, ACK | −15,000, 0, +15,000 ppm | ±125 ns | ±150 ns, 9 / 864 failed |
| Invented NRZ, 44 accepted bits | −20,000, 0, +20,000 ppm | ±20 ns | ±30 ns, 10 / 288 failed |

The table is a finite model result at 40 MHz with Python 3.9.6. Closely spaced
jitter magnitudes may have different results. The model also accepted
configurably reversed Manchester polarity and a configurably swapped USB
pair. No clock-recovery gain improvement is claimed against the coordinator's
different test population.

The new CI stage runs the pin-level cocotb differential with the portable
store and with the IHP functional SRAM model. It also invokes
`verification/formal_receiver.py` for 32 bounded rising edges, with an
arbitrary Receiver leaf, an engine-interface miter against the base with
Receiver disabled, a write-window check against independently shadowed bounds,
a reachable write and one deliberate mutation per property. These RTL and
SAT outcomes are **PENDING**. The portable legacy cocotb profile compiles
Receiver out to preserve its existing reserved-mode-bit checks. Receiver
gate-level replay needs its own approved profile because those old host
assertions require bit 2 to be rejected.

The source count is 940 added register bits for the default two-engine
build. Existing rising synchronizers are reused. The area estimate is
86,000–146,000 µm² in standard cells before physical optimization. The
existing IHP mapped report's sequential area divided by its 2,511 flip-flops
is about 49 µm² per bit, which gives about 46,000 µm² for the declared
registers. The remaining 40,000–100,000 µm² is an engineering allowance for
the two phase paths per lane, timers, masks, feedback, storage muxes and
register enables. A planning range of 105,000–220,000 µm² after physical
optimization allows substantial uncertainty. The previous Shifter example
grew to 83,514 µm² routed from an estimate of 28,000–50,000 µm².
Receiver has no new memory macro. Its mapped and routed area, setup and
hold results, and independent final review are **PENDING**.
[Mapped-area basis](../../evidence/ppa/two256_sram_mapped/statistics.json)

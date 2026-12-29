# Low-speed USB at 36 MHz

At 36 MHz the USB cell is 24 core clocks (666.667 ns). The existing 40 MHz
DATA0 example uses 27 clocks (675 ns). The archived physical timing evidence
is for 40 MHz. Enumeration passes in RTL simulation with an idealized
digital host. Board-level USB electrical behavior is PENDING.

| Image | Words | Modes | Scope |
|---|---:|---|---|
| `usb_ls_data0_tx_36mhz` | 11 | Shifter | Fixed DATA0 |
| `usb_ls_rx_36mhz` | 137 | L1 | Streams PID, payload and FCS |
| `usb_ls_nak_36mhz` | 215 | L1, Shifter | Restricted address-42 NAK endpoint |
| Enumeration token lane | 139 | L1 | Token address, endpoint and CRC5; host ACK detection |
| Enumeration data lane | 220 | L1, Shifter | SETUP payload capture, status validation, USB replies |

L1 is early fetch. Shifter sends USB and Ethernet symbols. The enumeration
loader assembles both images from [the firmware generator](../tools/usb_ls_enumerate.py).
The program source, ISA, constraints and test drivers are versioned together.

## Chip and management host

D+ and D− use pins 0 and 1. The token lane owns pins 2–4, which carry a
strobe and a selector for SETUP, IN and OUT. The data lane owns pins 0, 1 and
5. Pin 5 lets the token lane distinguish chip transmissions from host ACKs.
Both lanes sample the synchronized pad inputs. The test fixture models
physical output-to-input readback. A carrier that disables it needs an
alternate signaling scheme. Only two pins are spare, so separate jumpers
for all four feedback signals exceed the pin budget. An external low-speed
transceiver and J bias are assumed.

The token lane validates SYNC, PID, address, endpoint zero and token CRC5,
and checks SE0-to-J framing. The data lane captures eight SETUP bytes into its eight-entry FIFO and
replies with ACK. It checks the DATA1 zero-length status OUT, including
CRC16, and replies with ACK. IN transmits the currently installed packet
with Shifter. Repeating IN after a lost ACK produces the same bytes and
toggle. Only the token lane reports standalone host ACKs.

The management host reads SETUP and ACK events through the SPI FIFO
commands. It chooses descriptor bytes, generates device CRC16 and stuffed
symbols, installs each reply, advances the toggle after ACK, commits the
new address and records configuration one. It writes only changed words
while lanes are stopped. The test peer leaves idle time for this work.
Independently paced host traffic can arrive during a patch or overrun
the SETUP FIFO. Bus reset is observed externally by management, which
rearms both lanes inside the 10 ms reset recovery interval in the model.

At 1 MHz SCLK one frame is 2,328 core clocks, including setup, hold and
inactive gap. The longest tested address transition takes 14 frames,
including FIFO pop, writes, stops, starts and pipelined response checks.
Allowing the 4,000-clock observation interval gives 36,592 clocks
(1.017 ms) from the status ACK EOP, within the 2 ms SET_ADDRESS recovery
interval. This is a result for the timed digital link. SPI software gaps
and operating-system scheduling on a board are outside that result.

## Scope and limits

The first sequence runs the existing `EnumerationHost.enumerate()` on
address 42 and retransmits DATA1 after a lost ACK. The second sequence
starts with a 64-byte descriptor request, resets again during descriptor
service, verifies the queue reset, uses address 6, reads the configuration
header and full configuration, then checks string and unsupported control
reads return STALL. Only the fixed vendor-specific identity and EP0
transactions are implemented. The configuration advertises interrupt
endpoint 0x81. The firmware does not serve it. The profile omits other
standard requests, strings and a keyboard report. OUT data stages beyond the DATA1 ZLP receive no service.

SETUP capture assumes an even request-type byte and no stuffing in its
eight payload bytes. Address rewrites support even addresses with an
unstuffed token suffix. The DATA0 receive path checks framing and CRC-field
presence. It can ACK a corrupt CRC16 and can act on corrupt or incomplete
SETUP bytes if the FIFO contains eight bytes that decode as a supported
request. The test suite reproduces the bad-CRC ACK. The digital
test schedules one outstanding control transfer and valid host ACK
ordering. Standalone ACKs outside that sequence can advance management
state. After a WAIT timeout of about 233 ms the management host must
restart the affected lane. Board timing, arbitrary host compatibility and
USB compliance are outside the demonstrated result.

The Python 3.9.6 model at `a688547` completed 1,012 sessions with 22,798
replies. Both request orders used nominal rate, ±0.25% and ±1.5%. At
each rate, the sweep covered every distinct sampled edge alignment for
one phase shared across a session. The turnaround bound over those
continuous phase intervals was 65–71 clocks (1.806–1.972 µs) after
SE0-to-J. The largest management service interval was 22 frames. The
Cocotb test replays both orders at nominal rate with external pins and
SPI, and passes in Icarus Verilog: 19 replies at address 42 and 26 at
address 6, each 66.964–70.964 core clocks after SE0-to-J.

The independent pin judge checks packet contents, CRC, toggle, turnaround,
EOP and drive release. The replay includes deliberate wrong address,
endpoint, CRC5, status CRC16 and PID, invalid EOP, stale data after reset and
missing STALL. Protocol basis is USB 2.0 §§7.1.7–7.1.13, 7.1.18.1, 8.2–8.5 and
Chapter 9. [USB-IF specification](https://www.usb.org/document-library/usb-20-specification)

```sh
PYTHONPATH=tools:verification python3 verification/usb_ls_enumerate_sweep.py --jobs 6
PYTHONPATH=tools python3 verification/usb_ls_enumeration_check.py
cd test && make SIM=icarus COCOTB_TEST_FILTER='^test\\.test_usb_36mhz_enumerate$'
```

# Firmware examples

All examples are ordinary programs for the same ISA. The listed sizes are actual assembled word counts. Programs and machine-readable metadata are rebuilt by `python tools/build_programs.py`. Whether a capability has passed RTL, gate-level, FPGA or silicon testing is determined by the corresponding evidence; generated firmware alone is not a validation claim.

| Program | Words | Pins and payload | Result |
|---|---:|---|---|
| uart_tx | 12 | TX pin0, one TX FIFO byte | One 8N1 frame, then release outputs |
| uart_rx | 22 | RX pin0 | RX [data,status], status0 valid,1 bad stop,2 false start |
| uart_echo | 28 | RX0, TX1; no TX FIFO bytes | Receive one byte, transmit the same byte; RX [response,0] |
| uart_echo_service | 23 | RX0, TX1; no FIFO traffic | Repeated half-duplex echo until host STOP |
| uart_transform | 29 | RX0, TX1; no TX FIFO bytes | Receive one byte, transmit byte XOR 0xA5; RX [response,0] |
| uart_addressed | 43 | RX0, TX1; request [0x42,payload]; no TX FIFO bytes | Accept address and transmit payload XOR 0xA5; RX [response,0] |
| pulse_uart_heldout | 20 | RX0 idle low, TX1; eight MSB-first pulse-width bits | Transmit request XOR 0xA5 as UART 8N1 at 80 clocks/bit; no FIFO traffic |
| spi_mode0..3 | 18 each | SCLK0, MOSI1, MISO2, CS3; one TX byte | One full-duplex MSB-first byte returned in RX |
| i2c_write_100k / 400k | 37 each | SCL0, SDA1; TX [address-write,register,data] | RX [0] if all ACK; [1] on NACK, with explicit STOP |
| i2c_read_100k / 400k | 64 each | SCL0, SDA1; TX [address-write,register,address-read] | Repeated START, one received byte, controller NACK, explicit STOP; RX [data,0] |

I2C address/register NACK produces [1] without a data byte. A clock-stretch timeout produces engine fault4; a missing TX payload produces fault6. Hardware faults release the lines and do not promise a protocol-level STOP. The software driver must distinguish these cases.

UART uses 347 cycles per bit at a 40 MHz core clock, approximately 115,273.8 baud (+0.064% relative to 115,200). The transmit program schedules every bit against the anchor; it does not accumulate loop-body overhead. The receiver waits for a falling edge, checks the start center, samples eight bits near their centers, and checks the stop bit. These are one-frame examples, not a claim of uninterrupted back-to-back reception. Relaunching through the host adds a service gap.

The three autonomous responders own TX1 only (owner mask2), observe RX0, and never execute PULL. They copy received ISR data to OSR, optionally XOR it first, and transmit after the incoming stop bit plus a short guard. The addressed example can receive its two request frames back-to-back at the nominal bit period; it accepts only address0x42. A wrong address returns RX [0xE1] and no wire response. A false start or bad stop returns RX [0xE2] and no wire response. Timeout remains hardware fault4. These are finite one-transaction programs: after HALT the host may collect results and relaunch. They demonstrate receive-dependent behavior without host intervention during the transaction; they are known workloads, not held-out validation.

`uart_echo_service` is a separate continuous, half-duplex example. Start the first valid 8N1 request at least 32 core clocks after START commitment. Wait for the complete echoed response, including its stop bit, then leave at least 100 clocks before the next request start. Both directions use 347 clocks per bit. The service polls RX while idle, remains running indefinitely, and uses neither PUSH nor PULL, so no host service or FIFO draining is needed between valid exchanges. TX remains high and driven while idle after the first response; STOP releases it. Requests during a response, simultaneous full-duplex traffic and arbitrary framing-error/noise resynchronization are outside its contract. Its intentional infinite idle/service loop is `unproven` under the bounded termination analyzer; that is not a termination guarantee or a firmware error.

The independent `verification/service.py` wire test passed 258 exchanges and 2,718 checks: all 256 bytes on one START, 400,100 idle clocks, empty TX/full RX FIFO conditions, STOP release, and two additional frames after restart/reset. The source-hashed [archived result](../evidence/functional/service/report.json) is included in the checkout; reproduction writes `build/service/report.json`. This validates repeated digital exchanges under the stated gap contract; it does not certify an unlimited set of physical conditions.

The separate `pulse_uart_heldout` program implements the reviewer’s [frozen-hardware challenge](review/HELDOUT_CONTRACT.md). It receives eight MSB-first pulses: high 40 clocks means zero, high 80 means one, and the inter-bit low period is 40. `WAIT RISE` captures the input anchor; a sample 62 clocks after that observed rise separates the two pulse widths. A finite `WAIT LOW` then bounds a stuck-high input. After the final bit, XOR/MOV transform the received byte, and the existing anchored output loop transmits UART with exactly 80 clocks per bit. No protocol-specific hardware was added.

For this short-timeout challenge, issue only the physical START frame and begin peer observation immediately. The normal host `start()` helper sends an additional PING to retrieve acceptance; that transaction takes longer than the input deadline. A CPython caller with the transport installed can use `host.transfer(command(4, 0))` for the START frame, then inspect status only after the wire exchange. This skips immediate acceptance checking, so configuration and readback must already have succeeded. The published independent monitor follows that sequence.

Each pulse-request wait has a 400-cycle timeout. A stuck first high arms WAIT LOW 64 cycles after its observed rise, so the architectural timeout occurs 464 cycles after that observation; missing-first and missing-next rises are likewise bounded. The exact asynchronous external-edge bounds, all 256 bytes at three phases, and absence of stale responses are acceptance obligations of the unchanged reviewer monitor, not conclusions from the instruction count alone. Unsupported pulse widths and physical analog behavior remain outside this firmware contract.

The complete reviewer acceptance passed all 777 cases on `rtl-freeze-1`: 768 normal exchanges and nine timeout cases. Measured response starts were 38.24..62.88 clocks after the final request fall. The latest observed fault-and-release bound was 466.88 clocks after the relevant input transition, below the required 512. The [archived acceptance report](../evidence/functional/heldout-complete/report.json) records the exact hashes and frozen-source matches; reproduction writes `build/heldout-complete/report.json`. [Toolchain.md](toolchain.md) records the initial simulator wall-time failure and unchanged-firmware rerun.

SPI uses 20-cycle half-periods, giving a 1 MHz clock at 40 MHz. CPOL and CPHA are selected through firmware; no mode-specific logic is added to the circuit. Input sampling occurs two internal cycles after the programmed sampling edge, so a target must preserve the documented data window. Independent peer tests must check all modes and the observed delay.

I2C uses open-drain pin configuration and external pull-ups. The 100k profile has LOW/HIGH delays of 200/200 cycles; the 400k profile has 60/40. Instruction overhead and input synchronization make actual SCL rates lower than the named maximum. Each high delay starts after observed SCL-high, supporting bounded target clock stretching. The high/low pair already spans the nominal period, so satisfying a phase minimum cannot accidentally exceed the mode's maximum frequency. Repeated-START setup uses the longer LOW interval; STOP is an explicit SDA release while SCL is already high.

The current I2C examples are single-controller, seven-bit-address transactions. They do not implement multi-controller arbitration, 10-bit addressing, SMBus timing, or electrical qualification. The read example uses 64 words within the final 256-word store; multi-byte reads are a separate firmware exercise.

After HALT, STOP or fault, driven pins are released. UART TX and SPI CS need external pull-ups if their inactive high level must persist; SPI clock needs the appropriate idle bias if a connected device requires it while deselected. I2C already requires pull-ups. Both engines must use disjoint ownership masks when running concurrently.

The generic Y counter was introduced because X was already consumed by the eight-bit loop. The generated X-only unrolled comparison contains 67 words; the X/Y version contains 37, saving 30 words and fitting the original 64-word budget. The X-only source and count are in programs/baselines; that historical capacity comparison is retained explicitly, and both now fit the final 256-word store. The corresponding synthesis ablation is tracked by the architecture/physical team. This is a workload-driven generic feature rather than an I2C opcode.

## I2C device, and both sides of a bus on one chip

`i2c_device` (84 words) makes an engine the *device* on an I2C bus: one stored
byte at address `0x50`, register `0x10`. It runs until host STOP and uses no
FIFO, so the host takes no part in a transfer.

| Transfer | Response |
|---|---|
| `S A0 10 dd P` | Three ACKs. Stores `dd` before ACKing it |
| `S A0 10 S A1` + read | Returns the stored byte, again for every byte the controller ACKs |
| `S A1` + read | The same byte without setting the register first |
| Another address or register | NACK |
| STOP or repeated START before a write's eighth data bit | Old byte kept, and the next transfer works |

SCL is pin 0, which the program only samples. SDA is pin 2, open-drain (owner
and open-drain masks 4). Both need external pull-ups.

To run both sides on one chip, load `i2c_device` in lane 1 and START it, then
run `i2c_write_400k` or `i2c_read_400k` unchanged in lane 0. Join pins 1 and 2
outside the chip: two lanes cannot own the same pin, so each needs its own SDA.

The engine has no spare byte register for a shadow copy, and sending empties
the output shifter. The program therefore reads each bit back from the bus as
it sends it, then restores the byte.

`python verification/i2c_device.py` checks the program in the cycle model. An
independent wire monitor decodes the bus and checks fast-mode timing against
NXP UM10204. The controllers are the existing firmware and a randomized
external one with slow rises and one-clock skew between pins. Writes are cut
short after every bit, and eleven broken devices must be rejected. With the
firmware controllers the device drives SDA at most 18 clocks (450 ns) after SCL
falls, where fast mode allows 900 ns.

The two-engine test, `test_i2c_controller_and_device`, passes in RTL simulation
and on the netlist of the signed-off layout.

Limits: 7-bit addressing, no clock stretching, and one controller. START or
STOP is not detected while the device itself is sending. Rise times and pull-up
values need board measurements.

## Firmware extensions at 40 MHz

Preload the listed TX FIFO bytes before START. The engine reads its own pin 1
through the normal pad input and two-stage synchronizer to branch on each
shifted bit. Keep pin 1 otherwise unconnected. Use the owner and open-drain
masks from each program's JSON metadata. HALT releases the outputs.

| Program | Words | Pins and payload | Digital timing at 40 MHz | Verification |
|---|---:|---|---|---|
| `onewire_read_byte` | 38 | Open-drain DQ0 with pull-up. TX `[0x33]` (Read ROM); RX `[first ROM byte, 0]` or `[1]` on missing presence or stuck-low bus | 500 µs reset low (≥480 µs), 500.2 µs reset recovery (≥480 µs), 70 µs slot spacing, 5/64 µs write-1/write-0 low (1–15/60–120 µs), 5 µs read initiation and 12 µs sample (within 15 µs) | DQ decoder, reactive slave at nominal and boundary presence timings, FIFO check and cycle differential |
| `ws2812b_tx` | 22 | DIN0 with idle pull-down. TX `[G0,R0,B0,G1,R1,B1]`, MSB first | 0.4/0.8 µs high, 0.85/0.45 µs low and 1.25 µs period including byte crossings (±0.15 µs each); 300.25 µs final low through HALT (>50 µs) | DIN pulse and two-pixel GRB decoder and cycle differential |
| `nec_tx` | 118 | Envelope0 and carrier2, both idle low. TX `[address,command]`, LSB first with firmware-generated complements | 9/4.5 ms leader, 562.5 µs marks, spaces within 0.15 µs of 562.5/1687.5 µs, 37.987 kHz carrier at 1/3 duty (bench limits ±5% of the respective nominal values) | Independent envelope and carrier decoder with complement checks and cycle differential |
| `manchester_tx` | 26 | TX0 with idle pull-down. TX one byte, MSB first after a zero start cell | 1 Mbit/s, 500 ns per half-cell. IEEE 802.3 polarity gives a rising midpoint for one and a falling midpoint for zero | Wire edge grid and midpoint decoder against both payloads and cycle differential |

The 1-Wire transaction stops after the first byte of the 64-bit ROM response.
The WS2812B example targets the original timing table. NEC sends a single
initial frame. Manchester implements a one-byte framing convention for this
demo. See [firmware extension evidence](research/protocol_firmware_extensions.md)
for specifications, arithmetic, scope and replay commands.

## Compatibility with L1 (early fetch)

L1 (early fetch) changes ordinary-instruction cadence. The table covers the
unchanged images in `programs/` using the cycle model and digital wire checks
at 40 MHz. “Safe” means the stated scenarios met their existing digital
contract. Leave L1 (early fetch) off for any program marked unsafe.

| Program | Safe with L1 on | Cycle-model result |
|---|---|---|
| `uart_rx` | Yes | All 256 bytes decoded. The alternate peer rates, bad stop and false start checks passed. |
| `uart_tx`, `uart_echo`, `uart_echo_service`, `uart_transform`, `uart_addressed` | No | The first post-start transition is one clock late relative to the exact 347-clock grid. For example, `uart_transform` with request `0x00` drove the start at cycle 3541 and the next edge at 3889. The existing check requires 3888. |
| `pulse_uart_heldout` | No | All 768 replies violated the exact 80-clock UART grid. All nine timeouts passed. Reply starts ranged from 37.24 to 60.88 clocks after the last request fall and the latest fault-and-release was 465.88 clocks. For byte `0x00` at 3 ns phase, the first two reply edges were 81 clocks apart. |
| `spi_mode0` through `spi_mode3` | Yes | Eight patterns per mode passed with a reactive full-duplex peer. |
| `i2c_write_100k`, `i2c_read_100k`, `i2c_write_400k`, `i2c_read_400k` | Yes | The device with L1 off ACKed writes and returned data on repeated-START reads. Each controller met its clock and data-setup limits. |
| `i2c_device`, device with L1 on and 400 kHz controllers with L1 off | Yes | Reads and writes passed. Maximum SDA response was 13 clocks after SCL fell. |
| `i2c_device`, device with L1 on and 400 kHz controllers with L1 on | Yes | Reads and writes passed, with the same 13-clock maximum. The L1-on device also passed checks with a randomized external controller and interrupted writes. The two-engine test also passed in whole-chip RTL simulation with L1 on in both engines. |
| `onewire_read_byte` | Yes | Nominal and boundary presence cases passed. Reset low was 499.975 µs. |
| `ws2812b_tx` | Yes | Both pixels decoded. Cells measured 1,225 ns and the latch low lasted 300.175 µs. |
| `nec_tx` | Yes | Both bytes and their complements decoded. Leader and carrier timing stayed within the monitor limits. |
| `manchester_tx` | No | The first half-cell measured 475 ns against the exact 500 ns grid. The driven idle tail also ended before the monitor's 1 µs requirement. |
| `usb_ls_data0_tx` | Yes, with Shifter (USB and Ethernet send) enabled | DATA0, payload, CRC16 and three stuffed bits decoded with 675 ns cells. |
| `eth10_tx_frame` | Yes, with Shifter (USB and Ethernet send) enabled | Preamble, 64-byte frame and FCS decoded with 50 ns half-cells and a 300 ns positive end hold. |

Run `PYTHONPATH=tools python3 verification/l1_programs.py` to reproduce the
table, source hashes and first held-out failure trace in
`build/verification/l1-programs.json`. The whole-chip regression of the
withheld program gave the same L1 (early fetch) result and passed all 777 cases
with both options off and with the Shifter on. Its
[report](../evidence/functional/heldout-candidate/report.json) lists all three.

“No” is a strict verdict. The UART programs miss an exact clock grid by one
clock in a 347-clock bit, which is about 0.3% of a bit. Their digital check
requires the exact grid, so the table does not call them safe.

The named firmware examples include CAN, SWD, JTAG, PS/2, SPI device and additional signalling protocols. The protocol table lists the pin setup, host preparation and bounded evidence for each example. [Protocol firmware table](protocols.md)

## Firmware waveform proofs

Run `python3 tools/plprove.py programs/uart_tx.plasm contracts/uart_tx.json`
to check the exact digital waveform, receive pushes and terminal fault
behavior for the contract's complete input set. The [firmware proof
guide](firmware-proof.md) describes inputs, replays and limits.

## Running the existing images at 36 MHz

Unchanged SPI and I²C clock rates scale to about 900 kHz and 90/360 kHz
respectively. These are usable with peers that support the slower clock.
The nominal 1-Wire read sample moves from 12 to 13.33 µs, within the 15 µs
window. WS2812B moves to a 1.389 µs cell, within the original 1.25 ± 0.15 µs
window, with its high and low pulse widths also within the original limits.
These are timing calculations for the existing examples. Peer and board
behavior at 36 MHz is PENDING.

Unchanged UART and Manchester require peers retuned to about 103.75 kbaud and
900 kbit/s. NEC falls to a 34.19 kHz carrier and exceeds the existing ±5%
limit. The Ethernet image falls to 9 Mbit/s and needs a 40 MHz clock to meet
its 10BASE-T bit rate. For low-speed USB use the new 24-clock image at
36 MHz. [USB firmware and replay commands](usb-device.md)

The two-engine low-speed USB example uses a timed SPI management host
for endpoint-zero enumeration. See [USB firmware and replay](usb-device.md)
for the supported request sequences and limits.

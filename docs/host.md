# Host protocol v1

The host uses SPI mode 0, MSB first, with exactly 64 bits per active-low chip-select interval. Pins are ui0 = CS_n, ui1 = SCLK, ui2 = MOSI and uo0 = MISO.

## Timing and framing

The conservative digital contract requires:

- Each SCLK half-period lasts at least eight core clocks.
- MOSI is stable at least eight core clocks before a rising SCLK edge.
- CS setup, hold and the inactive gap each last at least eight core clocks.
- CS changes while SCLK is low.

These limits require physical validation; they are not measured pad specifications. Separate synchronizers do not provide an atomic sample of the clock, data and select signals.

A command commits only when synchronized CS rises after exactly 64 sampled bits. Short or long frames have no command side effects and set the sticky host framing error. The response shifted out belongs to the preceding transaction. Send PING to retrieve the final response of a sequence. Numeric 32-bit instruction words are serialized big endian within the frame.

| Frame | Fields |
|---|---|
| Command | opcode[63:56], engine[55:48], address[47:32], payload[31:0] |
| Response | magic A5[63:56], status[55:48], info[47:32], data[31:0] |

Engine is 0 or 1 in the default build. Response status is 00 accepted, 01 engine busy, 02 bad opcode/argument, 03 address outside store, 04 pin conflict, 05 RX empty, 06 TX full, 07 uninitialized instruction, or 08 no trace. An accepted START does not imply successful completion; inspect engine status.

## Commands

| Opcode | Action |
|---|---|
| 00 | PING returns 0x504c0001; info high byte is engine count and low byte is program capacity in words. A zero capacity byte means 256 words. The default info value is 0x0200. |
| 01 | Write instruction at address while stopped. |
| 02 | Read instruction while stopped; an unloaded word returns status 07. |
| 03 | Configure owner mask in payload[7:0] and open-drain subset in [15:8] while stopped. Other bits must be zero. Ownership overlap is rejected. |
| 04 | Start at PC 0, clearing engine registers/fault and preserving FIFOs. |
| 05 | Stop, cancel pending actions and release driven pins. |
| 06 | Read status selected by address, as described below. |
| 07 | Push the payload's low byte to the TX FIFO. |
| 08 | Pop RX; return the PUSH-cycle timestamp in [31:8] and byte in [7:0]. |
| 09 | Clear the host framing error. |
| 0A | Flush TX, RX, trace and loss indication while stopped. |
| 0B | Pop a trace record into a stable snapshot and return its low 32 bits. |
| 0C | Return the snapshot's high 32 bits without popping. |
| 0D | Invalidate all program words while stopped, before loading a new image. |
| 0E | Configure stopped-lane execution modes. Address and payload[31:3] must be zero. Payload bits 0, 1 and 2 enable L1 (early fetch), Shifter (USB and Ethernet send) and Receiver respectively. Unsupported requested bits return status 02. Running or START-pending lanes return status 01. |

Status address 0 returns fault[31:24], RX level[23:16], TX level[15:8] and flags[7:0]. Other addresses return: 1, cycle counter; 2, open-drain mask[15:8] and owner mask[7:0]; 3, architectural PC; 4, trace level; 5, capability bits; 6, the addressed lane's configured mode bits. Selector 5 reports support for L1, Shifter and Receiver in bits 0, 1 and 2. Selector 6 uses the same bit positions for configured modes. Bits [31:3] return zero in both selectors. Original v1 devices return status 02 for these selectors. PING is unchanged.

Flag bits are 0 running, 1 RX available, 2 TX full, 3 trace full, 4 trace loss and 5 host framing error. Other bits are zero. The host error is readable over SPI as well as uo7. Dedicated outputs uo1/2 indicate running engines 0/1, uo3/4 indicate their nonzero faults, and uo5/6 indicate their available RX data.

## Capture and bandwidth

Each engine has eight TX bytes, eight timestamped RX bytes and four trace records. The trace record layout is timestamp[63:40], kind[39:36], flags[35:32], physical values[31:24], OE[23:16], event data[15:8] and reserved[7:0]. Flag bit 0 marks earlier capture loss.

Full capture drops incoming events and sets sticky loss; it never stalls execution. This is a bounded event recorder. WAIT event data contains sampled inputs. RX timestamps identify PUSH, not the original external edge. Reading the low half pops exactly one record into a snapshot; subsequent high-half reads refer to that snapshot even while new events arrive.

At 40 MHz with eight-clock half-periods, the digital sampling contract permits at most 2.5 MHz SCLK: 39,062 transactions per second before CS overhead. Two-part trace retrieval consumes two commands. Payload and trace share this bandwidth; finite FIFOs cannot sustain indefinitely faster traffic. Preloaded bursts and sustained streaming are distinct operating modes. The conservative example host adapter uses 1 MHz and software-imposed gaps, so its achievable service rate is lower.

## Reading a Receiver capture

Check capability bit 2, load a Receiver program and enable mode bit 2 while
stopped. Combine it with any desired L1 and Shifter bits in the same command.
Configure ownership of pin A and, for SE0, pin B. The program must leave
these pins undriven at capture start. The lane is busy during acquisition,
capture and program execution. READ, WRITE, INVALIDATE and mode changes return
status 01 for that lane while it runs. The other lane retains its own store.

Receiver writes into the program's reserved window and sets validity as each
word commits. After the program halts, use READ for those addresses and use
READ_RX if the program publishes its ISR with PUSH. The examples push one
status byte. X/Y contain the bit count in the lane, and the host protocol
has no general register-read command. A program that needs to return a
variable-length count to the host must publish it explicitly. A host reading
an example with a known frame length should read only the corresponding
words. Unwritten words can contain data from prior captures. The assembled
example windows are padded with zeros for image loading, and the host can
leave those addresses invalid until the Receiver writes them.

USB captures match an expected PID before writing the body. The default
image jumps to the OUT token entry. Patch word 0 to `JMP data` or `JMP ack`
using the listing's address before loading to select DATA0 or ACK. The lane
must arm while the bus is idle in the configured polarity. Set pins 0 and 1
to D+ and D−, respectively, for the low-speed example.

## Loading and recovery

Use STOP, FLUSH, INVALIDATE, WRITE every word, READBACK and compare, CONFIG, optionally configure execution modes, preload TX, START, then poll and drain results. HALT, STOP and faults release outputs; external bias is required where an inactive high level must persist. Reset invalidates programs and configuration. Inspect faults before restarting, and retain trace-loss indications when interpreting incomplete captures.

Both modes are off after reset and are sampled on accepted START. STOP leaves the lane configuration available for subsequent runs. Write payload 2 to enable symbol TX with legacy fetch timing or payload 3 to enable both modes. Legacy programs can retain the reset default.

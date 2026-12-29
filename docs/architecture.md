# Protocol Lab architecture contract, ISA v0

Status: implementation contract, not a claim of ASIC sign-off. The top contains two replicated engines with 256 x 32-bit synchronous SRAM stores. One-engine builds use the identical engine. The engine library retains a configurable address width; its default is six bits, while the top selects eight. Earlier area comparisons used 64-word register stores; compare equal capacities when interpreting lane overhead. The SRAM candidate changes both useful capacity and memory backend.

## Engine boundary

`pl_engine #(IMEM_AW=6, L1_SUPPORTED=0, SHIFTER_SUPPORTED=0)` has the following ports. All inputs and handshakes are synchronous to `clk`; `pins_i` must already be synchronized by the top level.

| Direction | Port | Meaning |
|---|---|---|
| in | `clk`, `rst_n` | Clock; synchronous active-low reset |
| in | `start_i`, `stop_i` | One-cycle commands; stop wins over start and execution |
| in | `start_pc_i[IMEM_AW-1:0]` | Initial word address |
| in | `owner_i[7:0]`, `open_drain_i[7:0]` | Snapshotted on accepted start; top level rejects overlapping owners |
| in | `l1_i` | Fetch-cadence configuration, sampled at accepted START when the engine is elaborated with L1 support |
| in | `shifter_i` | Symbol TX configuration, sampled at accepted START when the engine is elaborated with shifter support |
| in | `time_i[23:0]` | Shared counter, increments by exactly one every clock, including waits |
| in | `pins_i[7:0]` | Sampled protocol pins |
| out | `pc_o[IMEM_AW-1:0]` | Architectural PC, including for host status |
| out | `imem_addr_o[IMEM_AW-1:0]` | Synchronous store request address |
| in | `imem_data_i[31:0]`, `imem_valid_i` | Data and loaded-word validity from the same one-clock synchronous read |
| in | `tx_valid_i`, `tx_data_i[7:0]` | Host-to-engine FIFO head |
| out | `tx_pop_o` | Acceptance pulse, asserted only when valid data is consumed |
| in | `rx_full_i` | Engine-to-host FIFO cannot accept a byte |
| out | `rx_push_o`, `rx_data_o[7:0]` | Accepted receive byte pulse; never asserted when full |
| out | `pins_o[7:0]`, `oe_o[7:0]` | Registered physical output values and enables |
| out | `running_o`, `done_o`, `fault_o[7:0]` | Running state, one-cycle normal HALT pulse, sticky fault until next accepted start/reset |
| out | `event_valid_o`, `event_kind_o[3:0]`, `event_data_o[7:0]`, `event_time_o[23:0]` | Nonblocking trace event; no backpressure input |

Both memory backends have one synchronous read port. A write suppresses read validity for that cycle; active execution and host writes are exclusive. Invalid outputs are masked to zero. Storage contents need not reset. The store's validity bits reset to zero, are set only by complete host writes, and travel through the same read latency as data. Program writes are forbidden while that engine runs. An invalid fetch faults before decoding unknown data. Address arithmetic does not wrap. At the final physical address, only HALT or a taken JMP may execute. Every other valid instruction faults2 before any effect: no pin update, FIFO transfer, register change, wait arming or stage/commit action occurs. A conditional JMP that would fall through faults before decrementing X/Y. A taken branch may retire and then fault on a later invalid loaded-word fetch. Validity and encoding checks precede this final-address check; reset and STOP retain highest priority.

## Clock-edge semantics

Let E be the rising edge accepting START. It clears fault, shifters, counter, output enables and staged state, snapshots pin configuration, and sets the PC and time anchor. E+1 is FETCH, allowing the synchronous store to register data/valid. E+2 executes the first instruction. In reset-default legacy mode, ordinary instructions and branches thereafter execute every two global clocks (FETCH, EXEC). The store may read continuously. The engine consumes responses only in EXEC.

With L1 enabled for the lane, EXEC requests PC+1 from the registered PC, phase and mode. The request parks at PC in the last physical slot. A successful ordinary fall-through, including a not-taken JMP, authorizes the same-edge SRAM request and executes the successor one clock later. The response must be eligible, have a tag equal to the architectural PC, and pass store-valid, encoding and final-slot checks. The instruction update and the EXEC-side FIFO pulses share these checks. A taken JMP always refetches, even when its target equals PC+1. DELAY, WAIT, PULL, WAIT_AT and COMMIT_AT use the existing fetch route after completion, including immediate matches. HALT, STOP, reset, faults and a repeated engine START discard the response. A missing speculative word faults only when its address becomes the next architectural instruction.

The assembler accepts identical encodings in either mode. The timing checker's `--l1` option accounts for the selected cadence. The host opt-in is described in the [host protocol](host.md).

A waiting instruction is armed on its EXEC edge E and is checked on every following global edge, not only every second edge. Completion at T enters FETCH; the next instruction executes at T+2. DELAY n completes at E+n. A level WAIT may also succeed immediately on E. An edge WAIT snapshots the selected pin at E, ignores pre-arm history, and can first succeed on E+1. A matching input or arriving FIFO byte wins over timeout on the exact expiration edge. No wait has an implicit infinite mode.

Priority is reset, STOP, START, current-state execution. START while running faults rather than silently restarting. STOP/HALT/fault cancels staged and waiting actions and releases all eight enables; it does not promise a driven idle level. UART idle and inactive SPI chip select therefore require documented external bias if they must persist after stopping.

## Architectural state and encoding

There are separate 8-bit output and input shift registers (OSR/ISR), two 8-bit loop counters X/Y, a 24-bit time anchor, and at most one staged masked pin update. Separate shifters are necessary for full-duplex SPI. Y permits a byte loop around a bit loop: the first three-byte I2C implementation otherwise exceeded the 64-word store. Words are 32 bits; bits 31:28 are the opcode. Unspecified bits must be zero and malformed encodings fault. The management frame transports the numeric 32-bit word most-significant byte first; textual hex program files show the same numeric word.

| Hex | Instruction | Remaining bits | EXEC effect |
|---|---|---|---|
| 0 | HALT | all zero | Stop, cancel pending action, release OE, pulse done |
| 1 | PINS | mask23:16, value15:8, enable7:0 | Atomically update masked outputs and OE |
| 2 | LDI | register25:24 (0 OSR,1 X,2 ISR,3 Y), value7:0 | Load selected byte register |
| 3 | OUT | MSB-first27, pin2:0 | Drive OSR bit7 or bit0, enable selected pin, then shift OSR toward that end with zero fill |
| 4 | IN | MSB-first27, pin2:0 | MSB-first: ISR=(ISR<<1)|pin; LSB-first: ISR=(ISR>>1)|(pin<<7) |
| 5 | JMP | condition27:24, pin23:21, address[IMEM_AW-1:0] | Conditions 0 always;1 LOOP X;2 pin low;3 pin high;4 ISR zero;5 ISR nonzero;6 LOOP Y |
| 6 | DELAY | ticks22:0 | Wait that many clocks from EXEC; zero illegal |
| 7 | WAIT | mode27:26 (0 low,1 high,2 rising,3 falling), pin25:23, timeout22:0 | Wait for pin condition; zero timeout illegal; success captures observation time as anchor |
| 8 | PUSH | all zero | Push ISR, then clear it; full RX FIFO faults immediately |
| 9 | PULL | timeout22:0 | Pop TX into OSR immediately if available; otherwise wait with finite timeout |
| A | MARK | all zero | Set anchor to the current global time |
| B | WAIT_AT | delta22:0 | Wait until anchor+delta; advance anchor only on successful completion |
| C | STAGE | mask23:16, value15:8, enable7:0 | Store one pending pin update; double STAGE faults |
| D | COMMIT_AT | delta22:0 | Commit staged update exactly at anchor+delta, clear staged state and advance anchor |
| E | SAMPLE | all zero | Copy all eight sampled pins to ISR |
| F/0 | NOP | subop27:24=0, remaining24 bits zero (`F0000000`) | No state change other than advancing PC |
| F/1 | MOV OSR, ISR | subop27:24=1, remaining24 bits zero (`F1000000`) | Copy ISR into OSR; preserve ISR |
| F/2 | XOR ISR, immediate | subop27:24=2, bits23:8 zero, immediate7:0 (`F20000ii`) | ISR=ISR XOR immediate; preserve OSR |

LOOP branches and decrements the selected counter when it is greater than one; otherwise it clears that counter and falls through. Loading X=8 before a loop body therefore executes the body exactly eight times. Y has identical semantics for outer loops. The pin field in JMP must be zero except for conditions2/3. JMP conditions7..15 are illegal.

Opcode F suboperations 9..15 and any nonzero reserved fields are illegal. Suboperations 3..8 require the lane's shifter mode. MOV and XOR use the same fetch cadence as NOP, emit no trace event of their own, and obey the same final-physical-address pre-execution fault rule. They enable a program to receive data, transform or compare it using XOR plus the existing ISR-zero branch, and return data without host intervention. They add no flags, general ALU, implicit FIFO access, or pin side effects.

PINS/STAGE must not include bits outside the snapshotted ownership mask, even when their enable is zero. OUT likewise requires ownership. On an open-drain pin a requested high is converted to output value zero with OE zero; a requested low is output value zero with the requested OE. Unmasked pins retain their state. Top-level merging must not introduce priority between conflicting owners: overlap is rejected before start.

### Packed symbol TX

| High byte | Instruction | Fields and effects |
|---|---|---|
| F3–F6 | `SYMCFG index, mask, value, enable` | One entry per high byte, for indexes 0–3. The three low bytes carry mask, value and enable. Value and enable must be subsets of mask. An unowned mask faults with code 3. |
| F7 | `SYMDIV ticks` | Ticks occupy bits [15:0] and must be positive. Bits [23:16] are reserved. |
| F8 | `SYMOUT count` | Count occupies bits [11:0] and must be positive. Bits [23:12] are reserved. Following words store 16 two-bit symbols each, least-significant first. The last word's unused symbols are ignored. |

Accepted START clears all symbol entries to zero masks and sets the divider to one. A symbol applies its selected entry through the same pin and OE rules as PINS. Both L1 settings support the same playback rate. With the shifter disabled, F3–F8 fault with code 1.

**D** For a SYMOUT executing at edge E, the first symbol drives at E+2. The SRAM response for the next word is buffered while the current word plays, so even with divider one the word boundary uses the normal symbol spacing. The resume address is `pc + 1 + ceil(count/16)`. An out-of-store resume faults with code 2 before playback. An unloaded data word faults with code 2 on the edge when its first symbol would drive. The stream holds the store port until completion, then clears response eligibility and enters FETCH. At E+2+`count × ticks` the final symbol's hold completes. The resume instruction executes two edges later.

The entire stream emits one kind-1 trace event at completion, with the final physical pins and OE and the physical pin byte as event data. Symbol transitions emit no intermediate events. STOP and reset abort immediately. An engine START during playback faults with code 10. All aborts release OE, with a trace event only for a fault.

## Time and failure rules

DELAY, WAIT, PULL, WAIT_AT and COMMIT_AT accept intervals1..0x7fffff. Timed arithmetic wraps modulo2^24. An anchor is valid for less than half a counter revolution. Hardware watches anchor age every clock and permanently invalidates it when age reaches0x800000, until MARK, successful WAIT, successful scheduled completion or a new START establishes a fresh anchor. This sticky invalidation prevents an ancient anchor becoming valid again after a complete counter wrap.

WAIT_AT/COMMIT_AT arriving exactly at their target complete on the EXEC edge. Arriving after the target faults; they do not emit a late waveform. A future target enters a waiting state checked every global clock. COMMIT_AT without STAGE faults. STAGE alone does not drive pins. HALT/reset/STOP/fault clears it, preventing an old event firing after reload.

| Fault | Meaning |
|---|---|
| 1 | Illegal opcode encoding or zero/out-of-range interval |
| 2 | Invalid loaded word, or nonterminal/fallthrough instruction at final physical PC |
| 3 | Unauthorized pin write |
| 4 | Pin WAIT timeout |
| 5 | RX PUSH overflow |
| 6 | TX PULL timeout |
| 7 | Scheduled deadline already missed |
| 8 | COMMIT_AT without staged data |
| 9 | STAGE while another update is staged |
| 10 | START while running |
| 11 | Expired anchor used by scheduled operation |

Events are kind1 output update (data=physical output byte), kind2 successful WAIT (data=sampled pins), kind3 RX byte, kind4 TX byte, kind5 normal HALT, kind15 fault (data=fault code). Their time is the edge's `time_i`. The root recorder must either accept or explicitly drop each event; trace cannot stall execution. STOP does not emit an event.

## FIFO primitive

`pl_fifo #(WIDTH=8, DEPTH=8)` is a single-clock ready/valid FIFO with synchronous reset/clear. Ports: `clk,rst_n,clear_i,push_i,data_i,pop_i,data_o,empty_o,full_o,level_o`. The front data is combinational and meaningful only when nonempty. Operations are accepted from pre-edge state: push if not full, pop if not empty. At full with simultaneous requests, pop succeeds and push is rejected (no speculative replacement); at empty, push succeeds and pop is rejected (no combinational bypass). Simultaneous accepted push/pop preserves occupancy and order. Data RAM itself need not reset.

## Mandatory comparisons and falsification

Use identical UART/SPI/I2C programs and memory capacity when comparing one lane and two replicated lanes. A fixed-slot shared datapath must be separately implemented or clearly labeled an analytic/model result; no fabricated PPA result is permitted. Record per-channel reaction latency separately from aggregate throughput. Early host bandwidth calculation must include framing overhead, full-duplex payload, trace, and maximum host pause. No finite FIFO compensates for a sustained arrival rate exceeding drain.

The initial timing checker is bounded control-flow analysis, not a C compiler. Pin/FIFO waits need explicit assumptions or an unproved boundary. Required boundary tests include every fault above, min/max intervals, a full counter wrap after anchor expiry, exact deadline hit and one-cycle miss, match/timeout collision, FIFO collision states, uninitialized memory, halt/reset during pending commit, and unrelated-lane interference.

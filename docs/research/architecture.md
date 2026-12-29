# Research-to-architecture decisions

This records selected-section readings and falsifiable choices. It does not claim a novel ISA or reproduce reported results. Firmware, timing, area and physical closure must be measured on our implementation.

| Source inspected | Decision | Test that could falsify the decision |
|---|---|---|
| [Ip and Edwards, EUC2006](https://www.cs.columbia.edu/~sedwards/papers/ip2006processor.pdf), timer semantics and UART example | Distinguish delay from a deadline; late scheduled output faults instead of silently slipping | Schedule an output exactly on time and one clock late; only the former may drive |
| [Lickly et al., CASES2008](https://ptolemy.berkeley.edu/projects/chess/pubs/475/cases025-lickly.pdf), thread replay and scratchpad design | Explicit synchronous fetch; waiting lane cannot stall an unrelated replicated lane | Hold lane A stimulus fixed, stress lane B/host/trace, compare A's timestamped outputs |
| [Liu et al., ICCD2012](https://liu.diva-portal.org/smash/get/diva2:624064/FULLTEXT01.pdf), pipeline and instruction-latency table | Compare per-lane latency as well as throughput before sharing execution slots | Equal-workload shared/replicated comparison must expose scheduling delay |
| [Zimmer et al., RTAS2014](https://ptolemy.berkeley.edu/projects/chess/pubs/1048/zimmer-et-al-2014-flexpret.pdf), scheduling and timer-cost discussion | Use a24-bit cycle timebase; enforce a half-range horizon and sticky anchor expiration | Run over half-range and a complete wrap; an old anchor must never become usable again |
| [Natarajan and Broman, RTAS2018](https://people.kth.se/~dbro/papers/natarajan-broman-2018-timed-c.pdf), timing points and drift | Anchored schedule points advance from the previous event, not the variable completion of intervening work | Vary bounded computation between events and compare scheduled edge spacing |
| [Mæhlum et al., NG-RES2025](https://drops.dagstuhl.de/entities/document/10.4230/OASIcs.NG-RES.2025.1), benchmark setup and synchronization bottleneck | Loaded and unloaded tests use the same input trace; no shared runtime lock | Concurrent event storms must not alter lane-local guaranteed timing |

The [RP2040 datasheet](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf), sections3.2.4,3.4.6–7,3.5.1 and3.5.6, was revisited for stall, side-set, FIFO and synchronizer behavior. These details show why a familiar instruction name does not specify pin timing. Our first version has explicit atomic pin/OE updates and finite FIFO waits. It does not claim PIO's one-clock instruction issue or its fast side-set path. Test each version's actual waveform and code size. Separate input/output shifters preserve full-duplex transfers.

The public [Rishadd protocol emulator](https://github.com/Rishadd/protocol_emulator) README was inspected as a comparable implementation, including its listed memory organization, host management, concurrency and reported regression qualifications. It demonstrates that a two-engine PIO-like chip, CRC, line coding and trace capture are already competition territory. We use no RTL from it. Our first slice therefore omits accelerators and concentrates on a small cycle contract and observable failure modes. Those choices must earn their area and programmability claims through measurements.

Limitations remain explicit: synchronized input observation is not an exact external timestamp; small pulses can be invisible; output release requires external bias where an idle level matters; full/empty FIFO conditions constrain sustained rates; and flop-store area is not a surrogate for macro integration. The first physical result is a baseline, not final tapeout evidence.

## Measured loop-counter tradeoff

The toolchain's initial three-byte I2C write, including bounded stretching, ACK handling and STOP, exceeded64 words with only one loop counter. We added the generic Y counter so a byte loop can enclose a bit loop. This is a firmware-driven change before ISA freeze.

Using Yosys0.71+211, commit bc7e35f27, with `read_verilog; synth -top pl_engine; check; stat`, the X-only engine mapped to3396 generic cells including192 flip-flops; the X/Y version mapped to3538 including200 flip-flops. The incremental count was142 cells (4.18%) and8 flip-flops. Both passed `check`. These are generic Boolean cell counts, not IHP area, power or post-route timing. Actual assembled program sizes and mapped IHP results must decide whether the tradeoff remains worthwhile.

The reverse patch [y_counter_baseline.patch](y_counter_baseline.patch) reconstructs the measured X-only source from the initial X/Y source. Apply it only in a scratch checkout for the comparison. Later unrelated engine changes require regenerating the baseline and rerunning both variants rather than reusing these numbers.

Raw generic synthesis statistics and the X-only source are preserved under [evidence/architecture](../../evidence/architecture/). The baseline is an experimental artifact and is not included in the chip source manifest. Measured SHA-256 values were `295856a028d0221573f443db9849d0c842cbaf6a5456edfb51ef99ac3e691865` (X-only) and `ad76e650b7af7664b07810a79df921052ea173bc4e2dda42c6937f2acb902488` (X/Y). A directed simulation also checked that an outer Y=3 loop and inner X=2 loop produced exactly six pin updates.

## Closing the autonomous-response gap

Review identified a material limitation: separate ISR and OSR preserved full-duplex traffic, but there was no path from received data to transmitted data without involving the host. The initial instruction set therefore could not express a simple UART echo. We added only two generic byte operations: `F1000000` copies ISR to OSR, and `F20000ii` XORs ISR with an immediate byte. The existing zero branch then supports comparison against a fixed request value; MOV supports returning the received or transformed byte. Neither operation adds registers, flags or a general ALU. These are deliberate architecture-development examples, not held-out demonstrations.

The same generic synthesis flow was run on three preserved sources after the last-address atomicity fix:

| Variant | Generic cells | Flip-flops | Increment |
|---|---:|---:|---|
| Before byte operations | 3482 | 200 | Baseline |
| MOV only | 3518 | 200 | +36 cells (1.03%) |
| MOV and XOR immediate | 3613 | 200 | +95 over MOV (2.70%); +131 over baseline (3.76%) |

All three passed synthesis `check`. [comparison.json](../../evidence/architecture/byte_ops/comparison.json) records the tool, exact source hashes and command, alongside raw statistics and source snapshots. Generic synthesis can restructure unrelated logic, so these deltas are observed mapping results rather than a transistor-level additive cost model. IHP timing and area still require the actual target flow.

The independent core suite passed311 cases and3833 checks with this extension. It checked all256 input bytes with XOR0x5A, MOV, eight serial OUT operations and a PUSH that confirms ISR is preserved by MOV/OUT. Reserved-field and unknown-suboperation encodings fault, as do MOV/XOR at the final physical slot. Model/RTL differential coverage and actual autonomous protocol programs are separate follow-up evidence requirements; this instruction test alone does not establish them.

## Packed symbol TX

The Core D proposal's SRAM schedule and the RP2040 PIO shifter's separation of
instruction work from pin cadence inform the packed-word playback. Refill the
next synchronous word during the active word's hold intervals and discard
instruction-read eligibility across the stream. The architecture uses bounded
preloaded data. Continuous host-fed TX would add arbitration and service
dependencies. The divide-by-one test alternates pin states across a partial
second word. Delaying prefetch until the boundary must shift an observed edge.

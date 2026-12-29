# Toolchain specialist research and decisions

This onboarding studied the agreed ISA and research dossier, revisited primary sources, inspected official PIO examples and the I2C specification, and compared a public competition design. No competitor source code was copied. The tools and firmware were authored from this project's instruction contract.

| Source | Adopted lesson | Rejected extrapolation | Concrete artifact |
|---|---|---|---|
| [Ip and Edwards, cycle-accurate software](https://www.cs.columbia.edu/~sedwards/papers/ip2006processor.pdf) | Timers simplify regular pin schedules, but minimum waiting time is not an upper-bound proof | A deadline instruction alone establishes correctness | Anchored UART/SPI firmware plus late-path rejection |
| [Timed C](https://people.kth.se/~dbro/papers/natarajan-broman-2018-timed-c.pdf) | Make deadlines and violations visible in programming semantics | Implement a full C compiler or analyze arbitrary programs | Small assembler and bounded timing checker with explicit unproven outcomes |
| [ILA](https://cse.iitk.ac.in/users/spramod/papers/toades18.pdf) | Specify state transitions independently of implementation | Final register equality suffices for timed I/O | Independent cycle interpreter with pin/OE/timestamp events |
| [RP2040 PIO manual](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf) and [official SPI examples](https://github.com/raspberrypi/pico-examples/blob/master/pio/spi/spi.pio) | Shift direction, clock phase and simultaneous action semantics matter to short programs | Copy PIO timings into a two-cycle-fetch architecture | Four independently generated SPI mode programs with explicit cycle budget |
| [NXP UM10204](https://www.nxp.com/docs/en/user-guide/UM10204.pdf) | Treat ACK, repeated START, clock stretching, STOP and timing windows as separate obligations | Nominal baud or valid byte decode establishes compliance | Stretch-aware I2C programs; explicit NACK-to-STOP path and rate/phase checks |
| [Rishadd/protocol_emulator](https://github.com/Rishadd/protocol_emulator) | Existing designs already advertise multiple engines and rich protocol features | Claim those features as unique or copy their ISA blindly | Focus on compact reusable programs, clear restrictions and independently tested outcomes |

The first firmware exercise exposed a real ISA tradeoff: one loop counter forces repeated I2C byte-loop bodies. The second generic Y counter supports nested byte/bit loops; it is encoded in previously reserved LDI/JMP fields. This was proposed to the architecture agent and review lead before RTL adoption. Physical cost belongs in measured synthesis evidence, not an estimate derived from register count.

The first waveform review also caught a useful error: using only the I2C minimum high and low durations could still make total period too short. The generator now budgets an entire nominal period before overhead. This illustrates why compiler/model tests and independent protocol monitors are both required.

Current study depth: relevant paper mechanisms and documented semantics, not reproduction of the published systems. The PTIO paper remains abstract-level in the team's dossier and is not used to justify an implementation algorithm here. All timing-analysis results are conditional on explicit environmental assumptions; no analog or silicon claim is made by the toolchain.

After `rtl-freeze-1`, the reviewer disclosed a different request encoding: pulse widths on the input and transformed UART on the output. The implementation specialist had not received this challenge before freeze. Existing edge anchors, sampling, finite waits, XOR/MOV and timed output were sufficient for a 20-word program, without changing the hardware or acceptance monitor. The complete 777-case whole-chip test passed; its first run had exceeded the simulator wall-time budget, and the identical firmware passed with a longer wall allowance. This provides a bounded example of protocol retargeting rather than evidence that all protocols fit. The separate 23-word continuous UART echo exercise demonstrates how omitting diagnostic PUSH operations avoids making successful repeated service depend on host FIFO draining.

## Packed symbol TX

The proposal's USB 2.0 and IEEE 802.3 fixtures separate instruction-form encoding
from line encoding. The program generator reuses those encoders and packs line
commands into ordinary store words. **D** The USB image takes 11 words and the
minimum Ethernet image takes 79 words with the packet and terminal states.
The timing model counts the full final hold followed by FETCH. An instruction
after a partial data word provides a check against a wrong skip or cadence.

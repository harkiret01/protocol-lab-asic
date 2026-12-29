# Firmware waveform proofs

Run the checker from the repository root.

```sh
python3 tools/plprove.py programs/uart_tx.plasm contracts/uart_tx.json
```

Each contract specifies an input set, the digital pin and output-enable behavior
it requires, and any expected receive pushes or terminal faults. The command
returns nonzero for a counterexample, an invalid contract or an unfinished
search. Use `--json` for the input set, path counts, clocks and replay record.

## What the checker does

The checker runs the assembled program through the same cycle interpreter as
`plmodel.py`. It represents each input bit with a Boolean variable. A reduced
ordered binary decision diagram represents each resulting Boolean function
canonically, so the checker can decide whether the actual and required values
can differ. A branch splits the current input set only when both outcomes are
possible. Identical machine, peer and judge states at the same next clock
can rejoin. Before declaring success the checker verifies that the union of
completed paths covers the original input set.

The judge sees the digital pins, output enables, pushes and terminal status.
It checks their obligations at each possible change, including the contract's
own deadlines. A span with no possible change counts as checked clocks.
Open-drain buses model digital release and pull-up. The pin reserved as
internal readback in Manchester, WS2812B and NEC can carry either value while
its output enable is checked. The reports count terminal path classes after
joins and checked clocks across the retained paths.

## UART example

With a preloaded byte, the UART TX contract expects one low start cell, eight
least-significant-bit-first data cells, and one high stop cell, all exactly
347 core clocks long. It also checks that an empty FIFO times out with fault 6
and released pins. Change `OUT LSB, 0` to `OUT MSB, 0` in a scratch copy of
the program. The timing checker still accepts it under the same service
assumptions. With input `0x80`, the first data cell should be low. At clock
357 the changed program drives pin 0 high with its enable asserted. The
checker reproduces that observation using ordinary `plmodel.py`. The mutation
runner creates this scratch case automatically.

## Coverage

The default mode proves the twelve terminating contracts. The payload space
includes all 48 WS2812B bits, both NEC bytes, and all 65,536 SPI byte pairs in
each mode. SPI covers independent 0–4 clock target response delays at each
launch. Fast-mode I2C controller cases include every permitted byte, each first
NACK position and all-ACK cases, independent target SDA delays, and one SCL
stretch setting per transaction. UART RX covers each digital waveform from
a real bit length of 340–354 clocks and any sub-clock phase over the
stated launch range. The held-out proof covers its pulse train and three
timeout cases at the stated sampled launch clocks.

I2C device scripts exercised 320 terminal observations. Its open-ended
controller verdict remains UNKNOWN. L1 (early fetch) fails the exact waveform
contracts for UART TX, Manchester TX and the held-out response. Shifter
(USB and Ethernet send) was included in the interpreter differential, and
those two transmit protocols are outside this waveform proof set.

## Trust and limits

```sh
python3 verification/firmware_proof_differential.py
python3 verification/firmware_proof_cases.py
```

The differential compares symbolic values under a concrete assignment against
the ordinary interpreter. It checks registers, timing state, pins, FIFOs and
events each clock across every checked-in assembly program, directed cases
and random legal instruction streams with all four option combinations.
Long-running examples receive finite differential stimuli. Additional checks
test silent clock spans and branch coverage. The mutation run rejects each
of 27 defects and rejects an impossible assumption for every contract.

The previous RTL runner supplied already-synchronized stimuli to an engine
bench and compared cycle-tagged pins, enables, status and event/FIFO outputs.
Its older archived 88-case report covers 131,280 clocks and earlier sources.
The current runner compared 200 cases over 273,488 clocks without a difference,
and all five recorded source hashes match this checkout. That links the
interpreter to the engine RTL by simulation, not by proof. The Python results
establish behavior of
the executable cycle model on the declared inputs. Pad voltages, synchronizer
metastability, analog timing, host transport, arbitrary bus peers and silicon
operation are outside that scope.

[Proof and mutation results](../evidence/firmware-proof/proofs.json) ·
[Differential results](../evidence/firmware-proof/differential.json) ·
[RTL and model comparison](../evidence/firmware-proof/rtl-differential.json)

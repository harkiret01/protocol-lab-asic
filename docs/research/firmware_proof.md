# Firmware proof research record

- The existing ISA model and engine contract guided reuse of the cycle
  engine with Boolean byte operations. The RTL's pad synchronizer and
  open-drain drive logic provided the digital feedback boundary. The
  differential suite checks independent concrete assignments and checks
  that delaying observation across silent clock spans preserves the state
  and events. [Architecture](../architecture.md) · [RTL](../../src/project.v)
- The project protocol references identify the published Manchester,
  WS2812B and NEC sources. The new judges use wire polarity, bit order,
  pulse widths, carrier limits and frame shape. Firmware instruction
  addresses and internal branch choices cannot satisfy a pin obligation.
  For example, reversing the Manchester or WS2812B shift direction keeps
  the code's structure and fails the required waveform. [Protocol sources](protocol_firmware_extensions.md)
- NXP UM10204 Fast-mode requirements guided SCL low, high and period
  limits, SDA setup, START/STOP and ACK phases. The SPI judge anchors the
  fixed half-periods to the first SCLK edge, with a separate CS setup
  window. An additional CS-to-SCLK exact-20-clock probe fails in every
  mode because the first edge follows CS by 22 clocks in the default
  mode. The project's published 20-clock profile applies to SCLK
  half-periods. [Protocol profiles](../examples.md)
- The locked held-out contract supplies the pulse widths, transform,
  response grid and timeout bounds. A wrong XOR immediate produces a
  concrete replay. UART sub-clock phase coverage comes from enumerating
  all sampling schedules induced by the continuous phase and period
  ranges. The order of the phase thresholds changes only at periods where
  a difference of two bit indices times the period is integral. [Held-out contract](../review/HELDOUT_CONTRACT.md)
- A terminal-condition union checks for silent loss of branches. A
  deliberate mutant that drops a branch reaches some halts but cannot
  satisfy the coverage check. An impossible input predicate is rejected
  even when the firmware would halt. The retained RTL differential is
  simulation evidence for its recorded hashes and trace ports. It gives
  no source-matched guarantee for this checkout. [RTL archive](../../evidence/functional/differential/report.json)

## RTL evidence boundary

`tools/differential.py` generates instruction, validity and clock-stimulus
images for `verification/tb_model_trace.sv`. The bench instantiates the
engine with a synchronous testbench instruction memory. It drives sampled
pin values, START/STOP/reset, TX validity/data, RX full and a 24-bit time.
The comparison uses the pin and enable outputs, fault/running/done, event
valid/kind/data/time and FIFO handshakes/data. It does not observe the
engine's internal registers. The bench bypasses the top-level host,
synchronizer, SRAM macro and FIFO implementation. Reproducing the RTL
link for this source requires the current runner with Icarus Verilog and
its newly generated source-hash report.

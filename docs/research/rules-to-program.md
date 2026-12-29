# Rules-to-program research record

- Timed C motivated explicit deadlines and timing-failure reporting. Here
  waits and commits are emitted directly for a fixed ISA and a finite frame.
  General scheduling and compiler completeness are outside this experiment.
  A one-clock-per-phase control exhausts the selected structures without a
  proof. [Timed C and toolchain notes](toolchain.md)
- ILA motivated retaining independent instruction and observable behavior
  models. The rules judge consumes pin level, output enable and completion.
  The synthesis backend can change control flow and opcode choice without
  changing that judgment. The independent decoder recovers bytes from ordinary
  model traces. A shift-direction mutant and an exact-grid timing mutant
  separately challenge these checks. [ILA and verification notes](verification.md)
- Protocol timing follows the cited serial framing and published waveform
  rules, with the project's digital framing and tolerances. WS2812B checks
  the last low phase as well as quiet time. The NEC envelope can be checked
  independently of a carrier generated on a second pin. A carrier-only
  mutation and a shortened final low expose the difference in coverage.
  [Project protocol source references](protocol_firmware_extensions.md)
- The scheduler follows the documented legacy FETCH/EXEC cadence and the
  source's two synchronizer flops. Feedback sees a driven line after three
  sampled model clocks, including the edge ordering between drive and sample.
  A proof assumes exclusive pin ownership and this digital feedback latency.
  [Architecture contract](../architecture.md) · [Top-level RTL](../../src/project.v)

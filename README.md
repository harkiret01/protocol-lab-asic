# Protocol Lab ASIC

A firmware-programmable digital protocol instrument for the Jane Street / Tiny Tapeout CMOS5L competition. Two small engines share a timebase and operate independently on configured pins. Instructions express pin changes, sampling, shifting, loops, bounded waits and scheduled updates. UART, SPI and I2C are programs.

**Status: independent digital functional acceptance passed; physical sign-off is in progress.** RTL simulation, model comparisons, scoped FIFO proofs, mutation tests and technology-mapped area estimates are available. Routing, physical checks, gate-level verification and final release review remain open. No fabricated-silicon measurements or guaranteed protocol maximums are claimed.

## Architecture

- Two engines, each with a synchronous 256×32-bit SRAM program store, separate 8-bit input/output shifters, two loop counters and bounded timing operations.
- Ordinary instructions take two core clocks. Waiting instructions observe their conditions on every clock. Scheduled changes use a shared 24-bit cycle timebase with explicit wrap/expiry rules.
- Static output ownership, open-drain enforcement, cancellation on reset/stop/fault, and rejection of uninitialized instructions.
- Per-engine TX/RX buffering and a small nonblocking event recorder. Overflow is visible; recording does not stall execution.
- Sampled SPI management interface for loading, readback, configuration, start/stop and data/capture retrieval.

```mermaid
flowchart LR
    H["SPI management host"] --> M0["256 × 32 SRAM + validity"]
    H --> M1["256 × 32 SRAM + validity"]
    M0 --> E0["Engine 0"]
    M1 --> E1["Engine 1"]
    T["Shared 24-bit timebase"] --> E0
    T --> E1
    I["8 synchronized pin inputs"] --> E0
    I --> E1
    E0 --> O["Owned outputs + open-drain enforcement"]
    E1 --> O
    O --> P["8 bidirectional protocol pins"]
    P --> I
    E0 <--> Q0["Lane 0 TX / RX / trace queues"]
    E1 <--> Q1["Lane 1 TX / RX / trace queues"]
    H <--> Q0
    H <--> Q1
```

| Loaded firmware | Demonstrated scope |
|---|---|
| UART | Transmit/receive, autonomous echo and XOR response, addressed response, repeated half-duplex service |
| SPI | Controller, modes 0–3, full-duplex byte transfers |
| I2C | Controller write and repeated-START read, ACK/NACK, bounded stretching, Standard/Fast-mode timing profiles |
| Withheld extension | Pulse-width request to transformed UART response; 20 instructions on frozen hardware |

These are the tested digital subsets. [Examples](docs/examples.md) specify rates,
transaction lengths and assumptions; [operating limits](docs/OPERATING_ENVELOPE.md)
cover synchronization, external bias and queue service.

See [instruction semantics](docs/architecture.md), [host interface](docs/host.md), [operating limits](docs/OPERATING_ENVELOPE.md), and [physical implementation](physical/README.md). The physical configuration selects the IHP 256×32 SRAM macro. Portable RTL tests also exercise a register-memory backend with the same single-port validity contract; dedicated SRAM tests use the unmodified, checksum-pinned PDK model.

## Reproduce

With Python 3.11+ and Icarus Verilog on PATH (see [runtime requirements](docs/toolchain.md#runtime-requirements-and-a-fresh-checkout)):

```sh
python physical/fetch_sram_views.py --models-only
python verification/run.py --suite all --timeout 300
python tools/differential.py
python tools/plasm.py asm programs/uart_tx.plasm -o build/uart_tx.hex
```

The runner supports `--tool-dir /path/to/oss-cad-suite`. Independent benches check instruction semantics, FIFO boundaries, protocol wires and the host-facing top. Results contain source/program hashes and tool output. They are simulation evidence, not analog timing proof.

See [all verification commands and evidence scopes](verification/README.md),
including the [withheld workload reproduction](docs/review/HELDOUT_CONTRACT.md).

Historical 64-word flip-flop-store synthesis screening requires Yosys and PyYAML:

```sh
python physical/run_synthesis.py --engines 2 --imem-aw 6
```

For the selected 256-word SRAM implementation and technology-mapped comparisons,
use the explicit macro/library configuration in [the physical guide](physical/README.md)
and consult [the matched area experiments](physical/ppa_results.md).

The manually dispatched `gds` workflow runs the pinned official Tiny Tapeout implementation, precheck and gate-level flow. A configured workflow is not evidence that those stages passed; consult actual run artifacts.

## Evidence and review

See [the recorded protocol demonstration](docs/DEMONSTRATION.md) for the
software-only extension, response window and bounded timeout waveforms.

Each specialist records the papers/projects studied and which ideas were adopted or rejected in [research notes](docs/research/). This is source-grounded preparation for the agents, not model-weight training. The independent reviewer owns [release gates](docs/review/REVIEW_GATES.md) and records unresolved findings. Evidence is scoped to exact revisions; reports from a previous source revision are not final sign-off.

The [18-paper annotated reading set](docs/research/BIBLIOGRAPHY.md) and
[original stage-based project plan](docs/PROJECT_PLAN.md) preserve the research,
alternatives and decision gates behind the implementation. The plan is a proposal
record; the architecture documents and acceptance reports describe what was built.

The withheld workload passed 777 whole-chip cases using a 20-instruction pulse-to-UART response program without changing the frozen RTL. Separate tests cover concurrent-engine isolation and repeated UART service without host or FIFO traffic. See [the independent acceptance review](docs/review/FUNCTIONAL_ACCEPTANCE.md) and [archived reports and raw challenge trace](evidence/functional/README.md) for exact scopes and limitations. The first challenge simulation timed out; its failure is preserved alongside the later complete run of identical instructions.

The first routed netlist passed 614 public-pin checks with functional cell and
SRAM models. The [checkpoint archive](evidence/checkpoint/README.md) and
[release review](docs/review/RELEASE_READINESS.md) record the evidence and
remaining physical work.

## Attribution and license

Based on the official [Tiny Tapeout IHP Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template), with its history and Apache-2.0 license retained. SRAM power-grid integration retains its [upstream attribution](physical/variants/ihp_sram/NOTICE.md). Research references are linked in the decision notes. The design and tooling are developed with AI specialist agents and independent AI review; simulations, proofs and physical checks—not agreement between agents—determine acceptance. Course materials informed original explanations and are not redistributed.

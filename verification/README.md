# Reproducible verification

Run these commands from the repository root with Python 3, Icarus Verilog and Yosys available. Native scripts use only Python's standard library. On Windows, `--tool-dir` can identify an OSS CAD Suite installation; `run.py` also discovers the workspace's `work/tools/oss-cad-suite`. This checkout's portable tool setup required its runtime DLLs to be accessible beside executables/plugins.

```sh
python physical/fetch_sram_views.py --models-only
python verification/run.py --suite all --timeout 300
python tools/differential.py
python verification/mutate.py --timeout 300
python verification/reviewer_mutations.py
python verification/service.py
python verification/formal.py
python verification/formal_control.py
python verification/reviewer_heldout.py programs/pulse_uart_heldout.hex --timeout 600 --build-dir build/heldout-complete
python verification/evidence_index.py
```

`--suite core`, `core256`, `fifo`, `protocols`, `top`, `top_sram`, or `timer` selects one native testbench. `core` uses 64 instruction words; `core256` repeats the same boundary/semantic checks at the final 256-word capacity. `top_sram` uses the real IHP functional model with `SIM`, `FUNCTIONAL` and `PL_USE_IHP_SRAM`, not the synthesis black box. Supply `--pdk-model-dir` containing `RM_IHPSG13_1P_256x32_c2_bm_bist.v` and `RM_IHPSG13_1P_core_behavioral_bm_bist.v`; the runner also discovers `build/pdk/sram` or the workspace's `work/pdk/sram`.

The timer test advances through more than 16 million real clock edges; it does not force internal registers or jump the time input. Run it after the final relevant RTL change rather than repeating it during every small edit.

The scripts write commands, exit codes, tool versions and SHA-256 source/program hashes under `build/`. A report applies only to the hashed sources. CI should upload these artifacts even on failure. New RTL or firmware makes affected older reports historical evidence rather than current qualification.

## Independent observations

| Bench | Observations and boundaries |
|---|---|
| `tb_core.sv` | Literal instruction words, exact execution/wait/deadline cycles, unauthorized drive, separate shifters, nested loops, malformed encodings, final-slot fault before side effects, FIFO acceptance, reset/STOP priority and pending-action cancellation |
| `tb_fifo.sv` | Empty/full requests, simultaneous push/pop under pre-state semantics, ordering through pointer wrap and clear priority |
| `tb_protocols.sv` | Real assembled firmware against independent wire decoders and peers; resolved open-drain bus and two-stage synchronized inputs |
| `tb_top.sv` | Public-pin management framing and phase offsets, load/readback/invalidation, pin conflicts, concurrent lanes, host FIFO limits, trace contents/loss/snapshot, safe stop and reset |
| `tb_timer.sv` | Sticky anchor invalidation remains effective after a complete counter revolution |
| `tb_model_trace.sv` | An interpreter-free adapter emits pre-edge FIFO acceptance and post-edge public state/event traces for `tools/differential.py` |
| `tb_uart_service.sv` | Continuous autonomous UART echo with independent input peer/output decoder, no host traffic, empty TX FIFO and full RX FIFO |

Protocol tests include every UART transmit byte and exact transition boundaries; receive patterns at multiple phases and peer bit periods, false start and invalid stop; eight representative SPI bytes in each mode with an independent full-duplex peer; I2C Standard/Fast-mode timing limits, target stretching, NACK at each written byte, combined-format read with repeated START, final controller NACK and explicit STOP, and a stuck-clock timeout. UART peer periods of 340, 347 and 354 core clocks are tested against the example's 347-clock nominal bit period. These finite tested points are not a claim of an exhaustive analog operating envelope.

The autonomous UART examples are checked with all 256 payloads for echo, XOR transformation and addressed response. An independent decoder observes the output pin while a separate peer drives the input pin; the management host supplies no transaction data and the TX FIFO remains empty. Additional cases exercise peer-rate and input-phase variation, rejected addresses, false starts, invalid stop bits, missing requests and a missing second byte. Wire responses and RX status records are both checked. These tests cover the declared one-request programs; they do not imply an indefinite service loop or arbitrary protocol support.

The separate `service.py` experiment tests `uart_echo_service.hex` for 256 consecutive requests covering every byte, followed by STOP, reset and two more exchanges after restart. It also observes 400,100 idle clocks before the first request. The checker supplies no TX data and keeps RX full throughout, so any FIFO dependency would prevent successful service. It checks response bit boundaries, continued execution, no FIFO operations and output release on STOP/reset. Requests begin at least 32 clocks after START and at least 100 clocks after the preceding response's complete stop interval. Only valid half-duplex frames are in scope. The bench contains the engine, input synchronizer and synchronous behavioral store; actual-SRAM whole-top testing remains the separate `top_sram` suite. The finite sequence does not prove behavior for all indefinitely long histories.

## Formal scope

`formal.py` proves bounded occupancy, boundary behavior, data stability and watched-item ordering for FIFO depths 1, 3, 4 and 8 with unrestricted eight-bit payloads. The default bound is 20 modeled edges. Reset is required on the first edge; subsequent reset/clear/push/pop/data/select inputs are unrestricted. There is no blanket zero-initialization assumption. A separate satisfiable trace selects and later pops a watched item, establishing that the ordering check can activate. Logs preserve that witness.

`formal_control.py` proves occupancy bounds, flag consistency, reset/clear behavior and accepted-operation count updates by temporal induction for those depths. Its data input is tied to zero because it concerns control only. It is not an unbounded payload-ordering proof. Neither script proves the whole ASIC, asynchronous input behavior, clock timing or metastability resolution.

## Mutation evidence

`mutate.py` writes mutated copies under `build/mutations` and leaves production RTL untouched. It checks a passing baseline before injecting defects in delays, timeout precedence, fetch validity, ownership, STOP handling, input selection, open-drain output, clock stretching and FIFO behavior. Each result retains the actual failing checker message. Compilation failures, runtime infrastructure failures and timeouts are separate from functional detection. The current fault set was chosen by the verification author, not withheld by an independent reviewer; its detection rate does not establish completeness.

`reviewer_mutations.py` separately implements two fault concepts selected by the independent review workstream after the top-level tests existed: reading live trace data instead of the latched high-word snapshot, and retaining instruction-valid bits across invalidation. The validity fault is applied to both the fallback store and actual-SRAM wrapper. The first execution used the unchanged `tb_top.sv`; all three injected instances produced a functional checker failure, with passing unmodified baselines. `build/reviewer-mutations/first-run.json` preserves that original experiment and `report.json` records the latest rerun. This finite set is stronger evidence of test independence than the author-selected set alone, but it still does not establish completeness.

## A defect the independent monitor found

The initial I2C example satisfied individual low/high timing minima but exceeded the maximum clock frequency: the minima do not necessarily sum to a complete legal clock period. A new rise-to-rise period assertion failed that firmware. The revised examples budget a full 400-cycle or 100-cycle period at 40 MHz before adding instruction/synchronization overhead. The same monitor then passed the corrected examples. This is why the wire checker has its own protocol requirements instead of merely agreeing with an instruction interpreter.

The original Tiny Tapeout cocotb harness remains under `test/`, with its license attribution retained. Gate-level and physical-flow evidence are separate from these RTL/formal results.

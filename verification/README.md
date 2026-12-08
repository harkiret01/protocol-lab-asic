# Reproducible verification

Run these commands from the repository root with Python 3, Icarus Verilog and Yosys available. Native scripts use only Python's standard library. On Windows, `--tool-dir` can identify an OSS CAD Suite installation; `run.py` also discovers the workspace's `work/tools/oss-cad-suite`. This checkout's portable tool setup required its runtime DLLs to be accessible beside executables/plugins.

```sh
python verification/run.py --suite all --timeout 300
python tools/differential.py
python verification/mutate.py
python verification/formal.py
python verification/formal_control.py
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

Protocol tests include every UART transmit byte and exact transition boundaries; receive patterns at multiple phases and peer bit periods, false start and invalid stop; eight representative SPI bytes in each mode with an independent full-duplex peer; I2C Standard/Fast-mode timing limits, target stretching, NACK at each written byte, combined-format read with repeated START, final controller NACK and explicit STOP, and a stuck-clock timeout. UART peer periods of 340, 347 and 354 core clocks are tested against the example's 347-clock nominal bit period. These finite tested points are not a claim of an exhaustive analog operating envelope.

## Formal scope

`formal.py` proves bounded occupancy, boundary behavior, data stability and watched-item ordering for FIFO depths 1, 3, 4 and 8 with unrestricted eight-bit payloads. The default bound is 20 modeled edges. Reset is required on the first edge; subsequent reset/clear/push/pop/data/select inputs are unrestricted. There is no blanket zero-initialization assumption. A separate satisfiable trace selects and later pops a watched item, establishing that the ordering check can activate. Logs preserve that witness.

`formal_control.py` proves occupancy bounds, flag consistency, reset/clear behavior and accepted-operation count updates by temporal induction for those depths. Its data input is tied to zero because it concerns control only. It is not an unbounded payload-ordering proof. Neither script proves the whole ASIC, asynchronous input behavior, clock timing or metastability resolution.

## Mutation evidence

`mutate.py` writes mutated copies under `build/mutations` and leaves production RTL untouched. It checks a passing baseline before injecting defects in delays, timeout precedence, fetch validity, ownership, STOP handling, input selection, open-drain output, clock stretching and FIFO behavior. Each result retains the actual failing checker message. Compilation failures, runtime infrastructure failures and timeouts are separate from functional detection. The current fault set was chosen by the verification author, not withheld by an independent reviewer; its detection rate does not establish completeness.

## A defect the independent monitor found

The initial I2C example satisfied individual low/high timing minima but exceeded the maximum clock frequency: the minima do not necessarily sum to a complete legal clock period. A new rise-to-rise period assertion failed that firmware. The revised examples budget a full 400-cycle or 100-cycle period at 40 MHz before adding instruction/synchronization overhead. The same monitor then passed the corrected examples. This is why the wire checker has its own protocol requirements instead of merely agreeing with an instruction interpreter.

The original Tiny Tapeout cocotb harness remains under `test/`, with its license attribution retained. Gate-level and physical-flow evidence are separate from these RTL/formal results.

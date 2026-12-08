# Measured architecture and memory screening

These are native Yosys/ABC synthesis results using the pinned IHP SG13CMOS5L
typical 1.20 V/25°C standard-cell library. The SRAM cases include the real
macro's Liberty area. They are not routed area or achieved frequency, and
no timing target was passed to this screening ABC invocation.

| Design | Total instruction words | Generic cells | Mapped cells | Mapped area (µm²) |
|---|---:|---:|---:|---:|
| One engine, 128-word flop store |128|17,386|23,033|449,055.0414|
| Two engines, 64-word flop stores |128|22,901|27,751|530,471.0628|
| Two engines, 64 logical words per SRAM |128|12,445|12,234|304,006.5420|
| Two engines, 256 logical words per SRAM |512|14,677|13,833|338,072.7336|

Cell counts exclude Yosys `$scopeinfo` metadata cells. Each SRAM is one
opaque cell in both counts, so the generic counts cannot be used as a memory
area comparison. Mapped area includes both SRAMs, each 49,488.4992 µm².

At equal total 128-word flop capacity, two engines cost 18.13% more area than
one engine. They provide independent timing and pin programs; this table
does not prove that their additional capability improves every workload.
Replacing the two 64-word stores with SRAM reduces mapped whole-chip area
42.69% at equal logical capacity. Exposing all 256 words of each macro still
reduces area 36.27% versus the two 64-word flop baseline while quadrupling
total program capacity. SRAM adds physical integration and single-port
arbitration obligations, so this result alone cannot approve the candidate.

All four cases use identical Verilog file hashes and the same mapping recipe.
Their combined HDL SHA256 is
`796690cebc8db5f41ad782dd7bd5737d642935280fe2ea8399e54e0bf4e0de71`.
The full source-manifest hash differs because non-RTL integration configuration
changed between runs; that configuration is not consumed by this local mapping.
`evidence/ppa/comparison.json` records per-file hashes, defines, parameters,
libraries and individual manifest paths. Each experiment directory contains
generic and mapped statistics plus its raw script/log/netlist locally. Large
raw files are not committed; the source-bound scripts reproduce them.

Reproduce a candidate using `physical/run_synthesis.py --engines 2 --imem-aw 8`
and the standard-cell `--liberty`,
the SRAM `--macro-liberty`, and `--define PL_USE_IHP_SRAM --define SIM`.
The two flop cases omit the macro library and defines. Use separate `--output`
directories, and rerun all relevant cases when the Verilog changes.

Standalone actual-model tests in `evidence/memory_v2` passed 325 checks at
64 words and 1285 at 256 words. These verify functional memory behavior,
not timing, analog memory stability or physical power delivery. Integrated
host/engine tests and the official SRAM GDS run are separate acceptance gates.

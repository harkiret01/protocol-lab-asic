# Physical implementation

The target is 40 MHz, 8x4 tiles, IHP SG13CMOS5L. The current physical candidate uses two supported 256x32 IHP SRAM macros with separate validity bits. A single-port-compatible flip-flop backend remains available for ordinary native simulation. The original physical experiment used two 64-word flop stores. Both versions still require their own source-bound post-route and precheck evidence; no configuration file establishes sign-off.

## Fast screening

Install the small Python dependency with `python -m pip install -r physical/requirements.txt`. With Yosys on PATH, run:

```text
python physical/run_synthesis.py --engines 2 --imem-aw 6
```

This explicit command screens the historical 64-word flop configuration. Use `--yosys PATH` for a portable executable. The script stores a log, netlist, generic cell statistics and a source-hashed manifest under `evidence/synthesis`. Generic cell counts are not IHP area. `--liberty PATH` enables a characterized-library mapping experiment, which still is not placement/routing or sign-off. The integrated SRAM candidate requires `--imem-aw 8 --define PL_USE_IHP_SRAM --define SIM` and its actual `--macro-liberty` in addition to the standard-cell library. See `ppa_results.md` for matched comparisons.

## Official implementation and precheck

The `gds` workflow is manually dispatched after the vertical slice passes RTL tests. It retains the official GDS, precheck and gate-level simulation actions. It does not publish a Pages viewer. `physical/toolchain.lock.json` records the observed official release and dependency revisions. Update pins deliberately when the shuttle flow changes.

The action runs LibreLane 3.1.0.dev8 with the pinned Tiny Tapeout support tools. It emits `tt_submission/pdk.json`, which identifies the PDK actually used. The precheck action selects a revision independently; compare it to the build record instead of assuming two expected identifiers prove a match. Retain the original GDS logs, precheck reports, gate-level results and physical provenance artifact from the same run.

The equivalent Linux preparation follows the [official local-hardening guide](https://tinytapeout.com/guides/local-hardening/): obtain the pinned support-tools checkout as `tt/`, install its requirements and the pinned LibreLane release in an isolated Python environment, and provide a functioning Docker engine. Then run from the project root:

```text
python tt/tt_tool.py --create-user-config --pdk ihp-sg13cmos5l
python tt/tt_tool.py --harden --pdk ihp-sg13cmos5l
python tt/tt_tool.py --create-tt-submission --pdk ihp-sg13cmos5l
python physical/manifest.py
```

These hardening commands do not replace the separately required official precheck and gate-level tests. The pinned GitHub workflow provides those steps.

## Acceptance record

Record each result separately with its source hash:

| Check | Evidence needed |
|---|---|
| Synthesis | Actual flow log, no unresolved cells, no unintended latches/multiple drivers, measured mapped area |
| Setup | Post-route setup slack and constrained paths at the declared clock |
| Hold | Post-route hold slack; slowing the clock is not a general hold repair |
| Constraint coverage | Clock definitions, input/output constraints and reviewed exceptions; investigate unconstrained endpoints |
| Connectivity and layout | LVS and all required Tiny Tapeout precheck results from the exact GDS |
| Gate-level behavior | Reset/reload, fetch, host exchange, output enables and representative protocol traces |
| Provenance | Source/tool/PDK/program hashes and CI run identity |

The default template constraints remain in use until a justified replacement is reviewed. A custom SDC replaces the defaults, so it must constrain the full interface. SDC does not establish external SPI pulse widths, pin synchronizer assumptions, pad timing or board loading. Keep those runtime/electrical contracts explicit and separate.

The manual `physical-tools-smoke` workflow first checks the pinned OpenROAD
container's Python interfaces, geometry units and the audit's failure paths using
synthetic databases. Its result is tool validation only. After a real GDS job
finishes, dispatch `physical-audit` with that GDS run ID. It reads the original
final ODB and records all 12 synchronizer chains, intervening gate inputs and
cell-center distances, with source/ODB/script hashes and the container digest.
Review this alongside routed timing and reset behavior; a topology pass or a
short distance does not establish analog metastability performance. Diagnostic
inspection of a failed GDS job does not change that job's failed conclusion.

For a machine with limited free disk, `fetch_gds_evidence.py --run RUN_ID --output
DIRECTORY` inventories the original `GDS_logs` ZIP using HTTP byte ranges. Add
explicit repeatable `--include REGEX` arguments and `--extract` to retrieve only
selected reports or final views. The tool verifies free disk before extraction
and records extracted hashes and the source commit. It preserves the canonical
full archive on GitHub and refuses servers that ignore range requests. An
authenticated `gh` CLI is required; supply `--gh PATH` for a portable install.

## SRAM decision gate

The current candidate instantiates `RM_IHPSG13_1P_256x32_c2_bm_bist` explicitly, using the [official SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example) for its PDN integration. The example's 16-bit macro was not substituted with an invented LEF. Actual 32-bit GDS, LEF, all three timing libraries and both functional-model files are checksum pinned in `sram_views.lock.json`.

The real PDK functional model passed the 64-word and 256-word memory-interface tests. The integrated candidate has mapped-area evidence in `evidence/ppa`; see `ppa_results.md` for its exact scope. Physical power connectivity, LVS, timing and precheck remain independent gates. The variant's `acceptance.md` explains each inherited intermediate checker exception. The added `Project.AuditSramPower` runs fatal power-grid checks on the routed database, after final timing analysis, and verifies both SRAM supply rails plus ground. The separate official precheck must pass full KLayout DRC on the exact final GDS.

Fetch checksum-pinned models with `python physical/fetch_sram_views.py --models-only`.
For native real-macro testing compile with `SIM`, `FUNCTIONAL` and
`PL_USE_IHP_SRAM`, including both downloaded model files. A synthesis blackbox
is never an acceptable simulation model. `physical/memory_experiment.py` reruns
the standalone tests and area comparisons with explicit local PDK views.

## Initial local environment findings

On 2026-12-08, WSL was installed with no Linux distribution and Docker CLI was installed without an available engine. ModelSim 10.6e compiled a probe but could not check out a simulation license. These findings explain the portable-tool/official-CI route; they are not design failures. No claim of completed GDS or precheck is made by this configuration file.

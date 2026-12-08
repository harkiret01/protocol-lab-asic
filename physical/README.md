# Physical implementation

The initial target is 40 MHz, 8x4 tiles, IHP SG13CMOS5L. The initial program stores are two synchronous-read 64x32 flip-flop arrays. These are design choices awaiting measured area and post-route timing, not completed sign-off.

## Fast screening

Install the small Python dependency with `python -m pip install -r physical/requirements.txt`. With Yosys on PATH, run:

```text
python physical/run_synthesis.py
```

Use `--yosys PATH` for a portable executable. The script stores a log, netlist, generic cell statistics and a source-hashed manifest under `evidence/synthesis`. Generic cell counts are not IHP area. `--liberty PATH` enables a characterized-library mapping experiment, which still is not placement/routing or sign-off.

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

## SRAM decision gate

The [official SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example) is a reference, not an instantiated part of this baseline. Its macro is `RM_IHPSG13_1P_256x16_c2_bm_bist`. A 32-bit store needs an appropriate supported macro or multiple instances; no automatic array inference is assumed.

Before adding SRAM, obtain its actual Verilog, Liberty, LEF and GDS views; verify read/write polarity and latency, byte masks, `A_DLY`, inactive BIST pins, host-versus-fetch exclusion and validity after reset. The example requires both supply rails, matching physical views and its `ExtendPowerStripes` integration step. Do not copy macro-specific DRC/PDN exceptions into the flip-flop baseline. A macro-backed candidate must independently pass power connectivity, LVS, timing and precheck.

## Initial local environment findings

On 2026-12-08, WSL was installed with no Linux distribution and Docker CLI was installed without an available engine. ModelSim 10.6e compiled a probe but could not check out a simulation license. These findings explain the portable-tool/official-CI route; they are not design failures. No claim of completed GDS or precheck is made by this configuration file.

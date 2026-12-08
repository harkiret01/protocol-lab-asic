# Integrated IHP SRAM candidate: physical acceptance pending

`src/pl_ihp_sram.v` uses the actual `RM_IHPSG13_1P_256x32_c2_bm_bist`
single-port macro. AW=6 and AW=8 have been tested against the unmodified PDK
functional model. The top now defaults to AW=8, and `pl_store` selects this
wrapper under `PL_USE_IHP_SRAM`; the compatible flop backend remains available.

Integration contract: under `PL_USE_IHP_SRAM`, `pl_store` instantiates
`pl_ihp_sram #(.AW(AW)) impl` with its existing interface. Its `valid_o`
must become a wire in that branch. A write consumes the port and suppresses
read validity; host loading is permitted only while the engine is stopped.
Reset and invalidation clear validity, not SRAM contents. Neither memory
backend promises a usable fetch concurrent with a write. The macro output
is masked while invalid. Define `SIM` and compile the two exact PDK Verilog
files with `FUNCTIONAL` for functional testing; the synthesis blackbox is
not a functional RAM model.

The integration has applied these steps; retain them when reproducing it:

1. Add `pl_ihp_sram.v` to `info.yaml` source_files.
2. Merge `config.overlay.json` into `src/config.json`.
3. Copy this directory's `librelane_plugin_sram_pdn.py` and `odb_stripes.py`
   into the repository root, and `pdn_cfg.tcl` into `src/`.
4. Check the synthesized macro instances are exactly
   `lanes[0].present.store.impl.sram` and `lanes[1].present.store.impl.sram`;
   regenerate placement names if hierarchy changes.
5. Run a fresh official GDS workflow and bind all results to that commit.
   The original flop-store run is not evidence for this variant.

The 8×4 tile is 1724.16×710.64 µm. The actual 256×32 LEF is
416.64×118.78 µm. Two placements at (3.36,3.78) and (452.96,3.78), FS,
fit geometrically with 32.96 µm horizontal separation and signal pins
facing the logic. Geometric fit alone does not establish routability.

Actual 256×32 LEF supply geometry: VDD! has 36 Metal4 rectangles,
VDDARRAY! has 32, VSS! has 36. All are 2.81 µm wide. The first VDD!
column is x=4.26..7.07 (center 5.665); the first VSS! column is
x=9.88..12.69 (center 11.285). Their separation is 5.62 µm; regular
array pitch is 11.24 µm, but the central logic-band columns differ.
Placement x=3.36 puts the first supply center at 9.025 µm; the second
macro is shifted by ten 44.96 µm grid pitches. The upstream algorithm
reads transformed pin rectangles and adapts stripes to both arrays and
the central logic band. This is essential: a uniform-grid-only assumption
would miss those central power columns. Both VDD! and VDDARRAY! connect
to VPWR; VSS! connects to VGND. Full-height Metal4 stripes must connect
these supplies without overlapping signal pins or creating new shorts.

The three inherited checker settings need explicit interpretation:
`ERROR_ON_PDN_VIOLATIONS=0` permits the intermediate pdngen stage before
the custom connection step; it does not prove final power connectivity.
`RUN_MAGIC_DRC=0` avoids known macro-internal Magic-deck incompatibilities;
the final Tiny Tapeout KLayout DRC must pass. `ERROR_ON_ILLEGAL_OVERLAPS=0`
permits LEF obstruction overlap by the supply extension; final extracted
LVS and actual-GDS DRC must pass. A green workflow that omits these final
checks is insufficient. Report setup and hold separately at all required
corners, macro-pin power connectivity and unconstrained endpoints.

The final `Project.AuditSramPower` step verifies both SRAMs' supply-net
assignments and runs fatal OpenROAD power-grid connectivity checks using the
routed database. See acceptance.md for each inherited checker's rationale.

AW=8 adds validity/decode logic and uses a zero capacity byte to encode 256
words in the unreleased host protocol. All 256 addresses must pass through
the actual host-load/readback/execute path in addition to wrapper tests.

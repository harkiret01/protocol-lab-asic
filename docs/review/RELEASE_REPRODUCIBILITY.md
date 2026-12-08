# Release documentation and reproducibility audit

This audit was performed by the toolchain specialist. It checks release packaging and instructions; it is not the independent review lead's final approval. Functional RTL still matches `rtl-freeze-1` in all six files, allowing only line-ending normalization. Physical repair, replay, precheck and gate-level acceptance remain separate open work. No physical-pass claim is made here.

## Findings and corrections

| Finding | Resolution |
|---|---|
| The README's synthesis command implicitly selected the script's historical AW6 default, although the selected design uses AW8 SRAM. | The integrator labeled it explicitly as historical 64-word flip-flop-store screening, supplied `--imem-aw 6`, and linked the selected macro/library flow and measured comparisons. |
| The original gated project plan existed beside the repository, so a GitHub checkout did not deliver it. | The integrator added [PROJECT_PLAN.md](../PROJECT_PLAN.md), corrected its local links, and linked it and the [18-paper bibliography](../research/BIBLIOGRAPHY.md) from the README. Its introduction clearly distinguishes original proposals from the implemented design. |
| The toolchain guide called all tools standard-library-only, overlooking optional figure generation. | The guide now distinguishes the core software from Matplotlib plotting, HDL tools, proof tools, cocotb, synthesis dependencies and the MicroPython board runtime. |
| A new reader could miss Git/tag, simulator-runtime and SRAM-model prerequisites. | [Runtime requirements](../toolchain.md) now specify CPython 3.11+, Icarus `iverilog`/`vvp`, the frozen tag, checksum-pinned model fetch, Windows DLL search paths and task-specific dependencies. A ZIP without Git history cannot perform the frozen-tag challenge check. |
| Instructions cited local `build/` evidence that is intentionally not committed. | Toolchain and example guides now link the committed acceptance, service and preserved-timeout archives; they explain where fresh runs write their reports. Original absolute runner paths are provenance, not installation requirements. |
| Toolchain example output paths polluted the repository root and lacked an explicit output-directory step. | The example now creates `build/toolchain` and writes the HEX/listing there. Generator instructions explain that regeneration rewrites tracked program files and that default AW8 restores outputs after an AW6 fixture run. |
| The short datasheet had cramped pin/frequency notation and did not point to the short-timeout START exception. | [info.md](../info.md) now has readable pin mappings, links to exact contracts, conditional preload wording and the START-without-PING requirement. |

None of these corrections changes RTL, ISA, firmware words or acceptance monitors.

## Dependency and isolated-software check

The relevant requirements are checked in: [cocotb/pytest](../../test/requirements.txt), [PyYAML for synthesis tools](../../physical/requirements.txt), and [Matplotlib for figures](../../tools/plot-requirements.txt). The core assembler, model, analyzer and CPython host codec require none of those packages. SRAM downloads use Python's standard-library HTTPS client and the repository's pinned checksum manifest. GNU Make is additionally required for the cocotb harness. The RP2350 transport requires a board-side MicroPython runtime with `machine` and `sleep_us`; importing it under ordinary CPython is not the host-library setup path.

A targeted smoke check copied only the assembler, model, analyzer, host codec and UART source into an isolated scratch directory. It used CPython 3.13.7 with `-S`, disabling third-party site packages. These five checks returned exit code zero with empty stderr:

1. Assemble UART into a 256-word padded image and JSON listing.
2. Disassemble all 256 words.
3. Analyze UART timing with owner mask 1 and the explicit ready-TX assumption.
4. Execute one UART byte in the independent model and require clean completion.
5. Check host frame endianness and decode the 256-word identity response.

This is a narrow software-dependency/path check, not a new full clone/HDL/physical qualification. Accepted broad functional suites were not rerun for documentation edits. CI uses Python 3.11; exact tool versions for the accepted runs remain in their archived reports.

## File and reference checks

Before adding this audit, a path check covered 35 authored Markdown documents in the root, docs, physical, verification and test trees, plus the functional-archive README. All 49 relative Markdown targets existed. This included the new plan, bibliography, waveform images and committed report links. Generated logs, report-internal absolute paths and downloaded third-party trees were excluded. The links added by this report were checked separately.

All 52 unique external URLs found in that document set were attempted through the browsing tool. It returned document content for 42. Ten direct endpoints were not retrievable by that tool; that result alone does not establish a broken URL or HTTP 404. Browser results can use cached content and do not guarantee future availability.

| Direct endpoint exception | Cross-check or limitation |
|---|---|
| [PTIO DOI](https://doi.org/10.1145/2928275.2928283) | The linked [official conference program](https://www.systor.org/2016/program.html) is accessible; the bibliography correctly labels this entry abstract/metadata-only. |
| [ILA DOI](https://doi.org/10.1145/3282444) | Its author manuscript and institutional metadata links both returned content. |
| [Timed-automata DOI](https://doi.org/10.1016/0304-3975(94)90010-8) | The bibliography's university-hosted full text returned content. |
| [Pinned OpenROAD short-report source](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_short.cpp), [solver source](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_solver.cpp), and [current Tcl wrapper](https://github.com/The-OpenROAD-Project/OpenROAD/blob/master/src/psm/src/pdnsim.tcl) | Browser and raw-file retries could not retrieve them. Existing source hashes in the physical review preserve what that reviewer inspected; this audit does not re-certify those source contents. |
| [Pinned SRAM-example tree](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/tree/15ac9bc8560384d1ca7b24e5df0b7b82357d98db) | The exact commit's [raw README](https://raw.githubusercontent.com/TinyTapeout/ttihp-cmos5l-sram-example/15ac9bc8560384d1ca7b24e5df0b7b82357d98db/README.md) returned content, corroborating the retained provenance. |
| [Pinned LibreLane classic flow](https://github.com/librelane/librelane/blob/3.1.0.dev8/librelane/flows/classic.py) | Direct and raw-file browser retrieval were unavailable; use the pinned implementation environment and its recorded artifacts. |
| [Original private Actions run](https://github.com/harkiret01/protocol-lab-asic/actions/runs/48033322639) | Anonymous browser retrieval cannot establish availability of a private run. The repository retains its diagnosis and archived evidence independently. |
| [Long TI PRU-report URL](https://www.ti.com/lit/an/sprace8a/sprace8a.pdf) | The canonical [SPRACE8 endpoint](https://www.ti.com/lit/pdf/sprace8) returned the same SPRACE8A report; the integrator was asked to use that endpoint in the mirrored plan. |

The accessible sources include the 17 full-text research entries, the PTIO conference abstract, competition rules, protocol manuals, and the public comparison projects. This availability audit does not add papers to the count, upgrade the abstract-only reading, or claim that external projects' results were reproduced.

## Attribution inventory and remaining release work

The repository retains the [Apache-2.0 license](../../LICENSE), Tiny Tapeout template attribution in the README, and the SRAM example's [NOTICE](../../physical/variants/ihp_sram/NOTICE.md) and [upstream license](../../physical/variants/ihp_sram/LICENSE.upstream). The notice identifies the source commit, Ken Pettit's stripe work, LibreLane and Efabless credits. Research papers and course-derived decisions are cited; paper PDFs, private course decks and portable tool bundles are not redistributed as project source. PDK views are fetched unmodified and checksum-verified. This is an attribution-file inventory, not a legal opinion on third-party materials.

The final release must include these documentation changes and the mirrored plan. The physical lead and independent reviewer still own successful final power-connectivity/routing checks, precheck and gate-level evidence. Public submission also requires the repository's authorized publication step. Documentation fixes and the existing 777-case digital pass do not close those gates.

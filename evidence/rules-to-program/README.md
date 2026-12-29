# Rules-to-program evidence

All proof and concrete-model results here ran on Python 3.9.6. The held-out
synthesis and decoder source was committed at `a9d58f685793b875fa20afdf323c01c255f66516`
before the run. [Source and report hashes](manifest.json)

## Published profiles

| Profile | Preloaded domain | Words | Rules / existing terminal classes | Decoded inputs |
|---|---:|---:|---:|---:|
| UART 8N1 | 256 | 17 | 1 / 2 | 16 |
| Manchester | 256 | 28 | 1 / 1 | 16 |
| WS2812B, two GRB pixels | 281,474,976,710,656 | 96 | 2 / 2 | 16 |
| NEC address and command | 65,536 | 134 | 1 / 1 | 16 |

Both judges returned `PROVED` for each generated program. The existing
UART judge also checked an empty FIFO. The rules judge accepted the four
original senders and the existing even-parity fixture. It rejected 11
program defects, four changed launch rules, and four changed timing rules.
Five new unit tests, 21 existing toolchain unit tests, and 27 existing proof
mutations passed. [Compatibility report](compatibility.json)

The shortened WS2812B waveform reaches the existing judge's reset threshold
but fails the rules judge's combined final data-low and quiet requirement.
The overlong NEC carrier pulse preserves the envelope and passes the rules
judge but fails the existing judge. The existing judges also impose profile
specific helper-pin enable and maximum tail conditions. The new judge
requires the protocol pin to be driven through the frame and checks minimum
quiet. The NEC generator takes a separate carrier configuration.

```sh
python3 -m unittest discover -s verification -p test_rules_to_program.py
python3 -m unittest discover -s tools -p test_toolchain.py
python3 verification/firmware_proof_cases.py --mutants-only
python3 verification/rules_compatibility.py
mkdir -p build/rules
python3 verification/rules_examples.py uart_tx build/rules/uart_tx.json
python3 verification/rules_examples.py manchester_tx build/rules/manchester_tx.json
python3 verification/rules_examples.py ws2812b_tx build/rules/ws2812b_tx.json
python3 verification/rules_examples.py nec_tx build/rules/nec_tx-a.json --last-vector 8
python3 verification/rules_examples.py nec_tx build/rules/nec_tx-b.json --first-vector 8
```

## Held-out seed 2202

One run over 100 inputs returned 40 `PROVED`, 47 `NONE FOUND`, and 13
`UNKNOWN`. All 640 concrete traces from proved programs decoded correctly.
Search visited 14,263 parameter tuples, eliminated 712 via counterexample
replay, and called the full prover 263 times. The grid, proof counts,
unresolved limits and rules hash appear on each row of the results file.
The record IDs below account for every non-proved case. [All 100 results](heldout-seed-2202.jsonl)

| Result and cause within the selected search | Cases |
|---|---|
| `NONE FOUND`, emitted code exceeds 256 words or cannot schedule a legal offset for the large-frame family | 002, 005, 009, 016, 017, 023, 024, 028, 029, 033, 034, 037, 038, 039, 055, 062, 067, 068, 072, 089, 096 |
| `NONE FOUND`, one-clock phases leave no legal scheduled offsets in either structure | 003, 011, 021, 025, 032, 040, 049, 053, 059, 061, 064, 065, 078, 092, 093, 097 |
| `NONE FOUND`, offsets or replayed wrong grid phases | 014, 042, 045, 079, 094 |
| `NONE FOUND`, offsets, replayed wrong phases, or missed timer deadlines (fault 7) | 047, 052, 057, 084, 088 |
| `UNKNOWN`, 3,000 state steps per proof and 12 full proofs per file | 006, 019, 022, 027, 030, 044, 051, 071, 073, 075, 085, 091 |
| `UNKNOWN`, 12 full proofs per file | 069 |

```sh
python3 verification/rules_experiment.py --seed 2202 --count 100 \
  --rules-dir build/rules/heldout --output build/rules/heldout-seed-2202.jsonl
```

## Coordinator RTL runs

PENDING. Compile the existing engine fixture at legacy cadence and use the
four stored reports. The runner compares cycle-tagged RTL and ordinary model
observations, checks FIFO pops and HALT, independently decodes pin 0, and
applies the existing protocol pin monitors where available. Run the existing
firmware RTL suite as a separate regression.

```sh
mkdir -p build/rules/rtl
iverilog -g2012 -s tb_firmware_protocols -o build/rules/firmware.vvp \
  src/pl_engine.v verification/tb_firmware_protocols.sv
for profile in uart_tx manchester_tx ws2812b_tx nec_tx; do
  case "$profile" in
    uart_tx|manchester_tx) set -- 00 ff 96 69 ;;
    ws2812b_tx) set -- 000000000000 ffffffffffff 966900ff8142 6996ff004281 ;;
    nec_tx) set -- 0000 ffff 2792 92a7 ;;
  esac
  python3 verification/rules_rtl.py "rules/$profile.json" \
    "evidence/rules-to-program/$profile.json" --rtl build/rules/firmware.vvp \
    --build-dir build/rules/rtl --vector "$1" --vector "$2" --vector "$3" --vector "$4"
done
python3 verification/run.py --suite firmware
```

The fixture instantiates the engine, synchronous test memory and pad
synchronizer. Whole-chip host loading and SRAM behavior would require a
separate top-level run. Independent review of the frozen source is pending.

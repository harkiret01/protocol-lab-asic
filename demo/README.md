# Protocol Lab prover demo

Build and serve the static files from the repository root.

```sh
python3 -B demo/build.py
python3 -m http.server 8000 --directory demo/build
```

Open http://localhost:8000/. The browser downloads Pyodide 0.27.7 from
jsDelivr on the first proof. The programs, Python modules and contracts
come from the generated site. The worker runs the repository assembler,
cycle model and prover locally in the browser. The build requires only
Python's standard library and records the SHA-256 of each copied file.

Choose a program, select a broken version or edit the text, and select
**Prove**. The waveform shows one concrete input. For a failure, it
replays the prover's witness and overlays the original program on the
same input. It marks the clock where the prover first finds an unmet
rule. A protocol can allow more than one valid waveform, so the original
trace illustrates one permitted behavior. The contract sets the bounds.

The timing-only comparison runs the same proof engine and input set with
separate judges. It checks frame structure and timing without requiring
each bit to encode the input payload. In every example, reversing bit
order preserves those timing checks and fails the full contract. Tests
also check two other defects per protocol, a malformed source and a
program that reaches the proof's clock limit.

Run the browser-free checks with `python3 -B demo/test_demo.py`.

# Frozen-hardware challenge: pulse request to transformed UART response

Status: monitor was published before firmware acceptance; the subsequent 777-case pass is audited in [functional acceptance](FUNCTIONAL_ACCEPTANCE.md).

The review lead selected this challenge privately and informed the coordinating root agent before hardware freeze. It was withheld from the implementation specialists until `rtl-freeze-1` was pushed. The reviewer then implemented and falsified the external-pin monitor before publishing this contract. This is a withheld workload, not a claim that its first selection occurred after freeze or that the coordinator was blind to it. No challenge firmware was written by the reviewer.

## Locked interface and behavior

Use engine 0, own only pin 1, and configure no open-drain outputs. Pin 0 is the request input, externally biased low; pin 1 is the response output, externally biased high. The core clock is 40 MHz (25 ns). All remaining pins are unowned. The challenge uses the complete top level and the actual unmodified IHP SRAM functional models. Load and read back the image through the documented SPI host; do not write DUT internals.

Each valid request consists of eight pulses, most-significant bit first. A high pulse of 40 core clocks encodes zero; a high pulse of 80 clocks encodes one. Consecutive pulses are separated by 40 clocks low. Request launch phases are 3, 11 and 19 ns after a core rising edge. Test every possible request byte at every phase: 768 normal exchanges.

After the last request falling edge, transmit `request XOR 0xA5` on pin 1 as UART 8N1, least-significant bit first, with exactly 80 core clocks per bit. The UART start falling edge must occur 20 through 128 core clocks after that final input falling edge. No earlier low pulse is permitted. Check every observable transition against the expected start, eight data cells and stop cell; adjacent equal bits naturally have no transition. Keep the physical stop level high for its full 80 clocks. External pull-up bias may maintain high after output release. Require a completed engine with no fault and all OE bits released after the response, and no extra response during the monitored quiet tail.

No host activity is permitted between START commitment and the end of request/response observation. The monitor returns from its START frame at physical CS deassertion and launches the request approximately 32 clocks later; it does **not** send a PING first. A normal two-frame request helper would spend longer than the input timeout retrieving the START reply and is unsuitable here.

Test these three failure cases at each phase, for nine additional cases:

- No first request edge after START.
- Three valid pulses from request 0x5A, followed by no next edge.
- The first request rising edge remains high indefinitely.

Each failure must report WAIT timeout fault 4, release all output enables within 512 clocks of the last external request transition (or physical START CS deassertion for the missing-first-edge case), and produce no response or stale TX pulse through another 1,024 clocks. Read the exact fault code through the host only after observation. Between cases, STOP and FLUSH precede a new START. Repeated requests therefore test authorized restart and recovery; this challenge does not claim indefinite service without restarting.

## Independent acceptance machinery

`verification/tb_heldout.sv` contains a host transport, physical-pin peer and external-state recorder. It never references a DUT internal signal. It loads and checks the actual SRAM through SPI, records pin/OE/status-output changes and input transitions, and reads completion/fault status after the exchange. `verification/reviewer_heldout.py` independently checks these traces without invoking the assembler, instruction model or firmware generator.

The runner verifies that all six RTL source files match `rtl-freeze-1`, allowing only CRLF/LF normalization. Any functional RTL change fails this gate and requires a new declared freeze. It records source, SRAM-model, runner, program and trace hashes; exact commands; simulator versions; return codes; and per-case errors. Simulator compilation failure or timeout is a failure, never successful detection of a functional defect.

Run the complete acceptance after the implementation agent supplies a hex image:

```text
python verification/reviewer_heldout.py programs/pulse_uart_heldout.hex --timeout 600 --build-dir build/heldout-complete
```

The default is all 777 cases. `--limit 1` is a diagnostic and cannot close acceptance. The required macro models must already exist in `build/pdk/sram` (fetch with `python physical/fetch_sram_views.py --models-only`). Native tooling can also use the workspace OSS CAD Suite. The command above writes `build/heldout-complete/report.json`, with the external trace and compilation/simulation logs beside it. Use the explicit 600-second wall timeout: the original local run exceeded the runner's 180-second default, and its failure remains preserved at `build/heldout/report.json`. A longer wall timeout does not relax any simulated deadline or waveform check.

The actual response-start delay is measured from an asynchronous input edge to a synchronous output edge; it need not be an integer number of clocks. Subsequent UART transition separations must be exact multiples of 80 clocks. The checker permits 0.01 ns numerical/recorder tolerance, not a clock of implementation slack.

## Falsification completed before firmware disclosure

- A real top-level run with a valid one-word HALT image compiled and completed recording, then failed because its response was missing.
- A real top-level run with every program word invalid compiled and completed recording, then failed on fault status and missing response.
- Synthetic checker tests accepted all 256 correct transformed UART waveforms and a valid timeout trace. They rejected wrong-byte, missing-response, one-clock-boundary, late-timeout and post-timeout-stale-output traces.

The negative reports are `build/heldout-negative-halt/report.json` and `build/heldout-negative-missing/report.json`; their preserved failure is the expected result. These checks demonstrate specific monitor sensitivities. They did not establish that challenge firmware worked at publication; the subsequent complete 777-case run is reviewed separately in the functional acceptance document.

This evidence is whole-chip digital RTL simulation with real macro functional models. It does not establish analog pulse-width limits, metastability behavior, timing-annotated performance, physical power integrity, FPGA measurements or fabricated-silicon behavior. Pulses outside the stated encoding are not certified by this challenge.

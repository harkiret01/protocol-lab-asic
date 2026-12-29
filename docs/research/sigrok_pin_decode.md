# Independent sigrok pin decoding

The runner applies Ubuntu's packaged sigrok decoders to 43 selected digital RTL captures across 18 protocol families. Each capture also has a derived VCD with one selected probe line held at its previous level from a fixed numbered transition through the observation end. The transition number comes from the fixture definition. The good capture must pass every selected annotation stream. At least one stream must reject the damaged capture. A decoder execution failure fails the case regardless of which capture triggered it.

`--list` is the manifest of exact case names, program names, fixture IDs and configured decoder stacks. The accepted annotations are defined from the fixture inputs and protocol fields in [sigrok_vectors.py](../../verification/sigrok_vectors.py). They compare expected values and ordering. The published rules and links behind the field selection are in the [named-protocol notes](named_protocols.md), [firmware extensions](protocol_firmware_extensions.md), and [architecture contract](../architecture.md). Additional references include the [I²C specification](https://www.nxp.com/docs/en/user-guide/UM10204.pdf), [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification), and the [sigrok protocol-decoder catalog](https://sigrok.org/wiki/Protocol_decoders).

## Scope

| Family | Selected input |
| --- | --- |
| UART | TX, echo and continuous echo use `96`. RX uses `99` at the nominal peer rate. Transform and addressed use `96` and return `33`. The held-out pulse request is `00` with a UART response of `A5`. The probe is on the reply for the bidirectional programs. |
| SPI | All four modes in each role. Each controller sends `A6` with peer reply `9A`. Each device receives `96` and sends `69` with a six-core-clock half-period, cycle 16 select and 1 ns peer phase. |
| I²C | 100 and 400 kHz writes and combined reads at address `50` with pointer `10`, controller write value `A5` and peer read value `5A`. The 400 kHz two-engine fixture writes `9C`, reads it twice, then addresses `51` and observes NACK. |
| 1-Wire, WS2812B, NEC | Read ROM `33` and first reply byte `28` with 30 µs presence wait and 120 µs presence low. The two captures use 15 µs and 60 µs device read-zero holds measured from slot start. The link-layer comparison checks reset, presence and all 16 bits. Two GRB pixels `96 69 00 FF 81 42`. NEC envelope address `27`, command `92`. |
| CAN | One acknowledged base frame in each role at 125 and 500 kbit/s, ID `123`, data `00 FF` and zero peer skew. Decode transceiver RXD where the fixture combines the dominant drivers. |
| JTAG and SWD | JTAG starts from reset with IDCODE `12345679`, IR input `2` and capture `5`, and DR input `A5` and capture `3C`. The initial IDCODE scan sends 32 zero bits. SWD reads DPIDR `2BA01477` and writes SELECT `01000000`. Both use the zero-lag peer. |
| PS/2 | Device-to-host only. Host receives `96` and keyboard transmits `1C`. Each comparison requires all 11 sampled bits and the decoded byte and parity. The packaged decoder reports a frame at the following falling clock edge, so the runner appends one synthetic start bit 50 µs after each PS/2 capture. That edge is not RTL output, and `synthetic_next_start_ns` records it in the report. |
| I²S and MIDI | Stereo samples left `96A5`, right `6996`. MIDI Note On on channel 1, key 60 and velocity 64. |
| DMX512, LIN, Modbus | DMX start code `00`, slots `96 69`. LIN identifier `12`, data `00 FF`. Modbus RTU address 17, function 3, starting register 107 and quantity 3. |
| Wiegand and DALI | Wiegand facility `12`, card `3456`, and both parity bits. DALI forward bytes `01 20` on active-low logic. |
| Low-speed USB | DATA0 payload `FF 7E` at 40 MHz and 36 MHz with Shifter. The 36 MHz RX run also sees a peer ACK and checks the RTL FIFO. The 36 MHz NAK run sees an IN token for address 42 and observes the RTL reply. L1 is enabled for RX and L1 plus Shifter for NAK. |

The packaged PS/2 decoder does not support host-to-device frames. The host `F4` transmit fixture and the keyboard command fixture, including its `FA` response in the mixed-direction capture, are excluded. The installed package has no SENT decoder, so the SENT fast-channel fixture is excluded. The 1-Wire vector ends after the first ROM byte. Full ROM, ROM CRC and device commands beyond Read ROM are outside this comparison.

The other excluded checked-in program images are `dshot600`, `eth10_tx_frame`, `hc595_chain`, `hd44780_write`, `manchester_tx` and `servo_pwm`. These are outside the specified decoder set. A generic bit, pulse-width or Manchester annotation alone would leave the Ethernet frame, shift-register latch, LCD transfer, Manchester framing or servo command uninterpreted. The installed package's support for additional device-specific decoders is unverified. The comparison also covers only the UART side of the held-out pulse-request fixture.

## Capture and interpretation

The legacy and service observers record the benches' resolved tri-state nets and exact capture bounds while running the existing bench checks. The firmware bench supplies the resolved 1-Wire, LED and NEC traces. For the named protocols, the existing runner replays peer drives and logs the RTL-resolved bus. Its model provides stimulus timing only. The two-lane I²C capture uses the existing cocotb wired-bus helper's resolved SDA and SCL. The USB top-level captures combine pad output enables and peer input. UART, SPI-device, and other receiver comparisons cover what crossed the probed wire. They use the existing RTL fixtures for internal behavior.

The VCD records single-bit signals on a 10 ns grid using only states observed in RTL simulation. Half-tick ties round forward and simultaneous changes are coalesced. Decoders see the signal time span including observed idle at both ends. The clock-based named and firmware cases use 40 MHz and ordinary fetch. The held-out case uses the existing top-level bench with behavioral instruction memory. These captures do not measure programmable pad or transceiver behavior.

The runner preserves the baseline and damaged VCD, stdout, stderr, decoder help, versions and source hashes. SPI makes two decoder calls per capture to select `mosi-data` and `miso-data` separately, each with `warnings`. The direction-specific output files retain the annotation selection in their names. DMX512 decodes the logic line directly. LIN selects its own annotations from the UART stack because the intentional BREAK exceeds UART framing. Warnings and errors in the selected annotations or on stderr fail a baseline.

## First-run diagnosis and local checks

The saved run used sigrok-cli 0.7.2 and libsigrokdecode 0.5.3 at source revision `2b46cb23faeed0b759aed2d29e9023420ae555b6`. The package's recorded help defines the command-line interface. The upstream reference decoders help predict text and explain state transitions. The upstream DMX512 source describes a different UART-stacked interface, so its annotation text cannot qualify the packaged logic decoder.

| Family | Change and falsification |
| --- | --- |
| SPI | Both unlabeled byte streams are compared independently in every mode and role. Swapping the two streams or adding a warning fails. |
| CAN | Map `can_rx` and set `nominal_bitrate`. Compare base identifier, IDE, DLC, both ordered data bytes, ACK, and EOF. The stuck-RXD waveform rejects in all four reference replays. The selected annotations do not establish CRC conformance. |
| JTAG | Compare ordered IR and DR summaries in both directions, including binary value and scan length. Saved TDO freeze rejects. |
| PS/2 | The traces each have 11 falling edges. The final rising clock edge is at 730.00 µs for host RX and 930.35 µs for keyboard TX. Capture ends at 730.18 and 980.45 µs respectively. The upstream reference uses the final rise and decodes both saved pairs with their clock freezes rejected. A falling-edge-only variant that waits for a twelfth falling edge reproduced the saved annotation text exactly across both directions and the command capture. This points to the installed decoder waiting for another falling edge, which cannot arrive during idle. The runner now appends the start bit of a following frame to an idle bus, and both packaged decodes pass. |
| DMX512 | The package maps `dmx` directly. The selected data and error classes must yield exactly the null start code and two channel values. Independent 8N2 sampling gives `00 96 69` on the saved baseline and `00 FE` before the damaged trace stops yielding complete slots. The package prints each value as decimal and hex, and the comparison requires that exact text. |
| LIN | At 19.2 kbit/s the upper decoder waits for two UART idle events before emitting Sync, PID, data and checksum. The final stop interval ends near 3838.16 µs and the first capture ends at 3838.20 µs. The bench observes another 1.1 ms after halt. Replay of the saved pin levels with that idle tail emits the protected ID and checksum and rejects the frozen line. |
| Modbus | Use UART TX with `parity=even` for the client request. The decoder's 28-bit grouping threshold sits between the RTU intra-frame and inter-frame limits. The saved trace has 2005.63 µs of initial idle and about 2005.28 µs of final idle on either side of the 8E1 request, above the 3.5-character minimum of about 2005.21 µs at 19.2 kbit/s. Reference replay reports function 3, starting address 107, quantity 3 and a correct CRC, and rejects the frozen line. |
| Wiegand | The package's 4 ms timeout must expire to emit the final bit and state. The last pulse starts at 12950.10 µs and the first capture ends at 13000.15 µs. The bench observes another 4 ms after halt. The 26-bit sequence includes both parity bits, and flipping either one or removing the final bit fails comparison. |
| DALI | Map `dali` with active-low polarity. The first start-bit half is low at 2416.83 µs on the saved capture, with a rise at 2833.50 µs. Compare the two forward bytes from the raw decoder annotations. The frozen DALI input rejects in reference replay. |
| 1-Wire | The old simulated device introduced a release at 1567.40 µs and a second falling edge at 1569.40 µs in the first read-zero slot, causing the short-slot diagnostic. The simulated device now overlaps the master's initial low for one continuous pulse ending at 15 or 60 µs. The model still rejects the existing late-sample mutation at the 15 µs endpoint. |

Local Python 3.9 checks compare 22 saved CLI output pairs (21 previously passing cases plus JTAG), independently sample all 8 SPI waveform pairs and the DMX512 pair, and replay 12 pairs through upstream reference decoder classes. The latter cover four CAN, two PS/2, LIN, Modbus, Wiegand and DALI on saved waveforms and two 1-Wire model-generated VCD pairs. The LIN and Wiegand saved-waveform replays use constant idle after the saved endpoint to predict the new bench behavior. The firmware model suite covers 13 fixtures, including both 1-Wire read-zero endpoints and the existing absence and late-sampling defects. These observations cover the listed vectors.

## Result

All 43 captures pass with the packaged decoders, sigrok-cli 0.7.2 and libsigrokdecode 0.5.3, on RTL traces from Icarus Verilog. Each good waveform matches its expected fields and each damaged one is rejected. The decoders found no fault in a program. They did find that the simulated 1-Wire device released the line in the middle of a read slot, which our own checks had accepted. The `Sigrok pin decode` workflow repeats the run.

## Replay

On Ubuntu with `iverilog`, `sigrok-cli` and its `libsigrokdecode` package available, use the existing top-level test dependencies and the new standalone tests.

```sh
python -m pip install -r test/requirements.txt
python -m unittest discover -s verification -p 'test_sigrok*.py' -v
python verification/sigrok_check.py --list
python verification/sigrok_check.py --case uart
python verification/sigrok_check.py
git diff --exit-code 3687630 HEAD -- src info.yaml .github/workflows/gds.yaml
```

The manual workflow accepts the same case filter. Run the full suite for release evidence and request independent review of the annotations and resolved waveforms after the source freezes.

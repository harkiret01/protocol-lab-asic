# Independent sigrok pin decoding

The runner applies Ubuntu's packaged sigrok decoders to 45 selected digital RTL captures across 19 protocol families. Each capture also has a derived VCD with one selected probe line held at its previous level from a fixed numbered transition through the observation end. The transition number comes from the fixture definition. The decoder must lose, change or flag an expected annotation in the damaged capture.

`--list` is the manifest of exact case names, program names, fixture IDs and configured decoder stacks. The accepted annotations are defined from the fixture inputs and protocol fields in [sigrok_vectors.py](../../verification/sigrok_vectors.py). They compare expected values and ordering. The published rules and links behind the field selection are in the [named-protocol notes](named_protocols.md), [firmware extensions](protocol_firmware_extensions.md), and [architecture contract](../architecture.md). Additional references include the [I²C specification](https://www.nxp.com/docs/en/user-guide/UM10204.pdf), [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification), and the [sigrok protocol-decoder catalog](https://sigrok.org/wiki/Protocol_decoders).

## Scope

| Family | Selected input |
| --- | --- |
| UART | TX, echo and continuous echo use `96`. RX uses `99` at the nominal peer rate. Transform and addressed use `96` and return `33`. The held-out pulse request is `00` with a UART response of `A5`. The probe is on the reply for the bidirectional programs. |
| SPI | All four modes in each role. Each controller sends `A6` with peer reply `9A`. Each device receives `96` and sends `69` with a six-core-clock half-period, cycle 16 select and 1 ns peer phase. |
| I²C | 100 and 400 kHz writes and combined reads at address `50` with pointer `10`, controller write value `A5` and peer read value `5A`. The 400 kHz two-engine fixture writes `9C`, reads it twice, then addresses `51` and observes NACK. |
| 1-Wire, WS2812B, NEC | Read ROM `33` and first reply byte `28` with 30 µs presence wait and 120 µs presence low. Two GRB pixels `96 69 00 FF 81 42`. NEC envelope address `27`, command `92`. |
| CAN | One acknowledged base frame in each role at 125 and 500 kbit/s, ID `123`, data `00 FF` and zero peer skew. Decode transceiver RXD where the fixture combines the dominant drivers. |
| JTAG and SWD | JTAG starts from reset with IDCODE `12345679`, IR input `2` and DR input `A5`. SWD reads DPIDR `2BA01477` and writes SELECT `01000000`. Both use the zero-lag peer. |
| PS/2 | Host receives `96`, host transmits `F4`, keyboard transmits `1C`, and keyboard command `F4` returns `FA`. |
| I²S and MIDI | Stereo samples left `96A5`, right `6996`. MIDI Note On on channel 1, key 60 and velocity 64. |
| DMX512, LIN, Modbus | DMX start code `00`, slots `96 69`. LIN identifier `12`, data `00 FF`. Modbus RTU address 17, function 3, starting register 107 and quantity 3. |
| Wiegand, DALI, SENT | Wiegand facility `12`, card `3456`. DALI forward bytes `01 20`. SENT status 0, data nibbles 1 through 6, nominal tick 3 µs. |
| Low-speed USB | DATA0 payload `FF 7E` at 40 MHz and 36 MHz with Shifter. The 36 MHz RX run also sees a peer ACK and checks the RTL FIFO. The 36 MHz NAK run sees an IN token for address 42 and observes the RTL reply. L1 is enabled for RX and L1 plus Shifter for NAK. |

The excluded checked-in program images are `dshot600`, `eth10_tx_frame`, `hc595_chain`, `hd44780_write`, `manchester_tx` and `servo_pwm`. These are outside the specified decoder set. A generic bit, pulse-width or Manchester annotation alone would leave the Ethernet frame, shift-register latch, LCD transfer, Manchester framing or servo command uninterpreted. The installed package's support for additional device-specific decoders is unverified. The comparison also covers only the UART side of the held-out pulse-request fixture.

## Capture and interpretation

The legacy and service observers record the benches' resolved tri-state nets and exact capture bounds while running the existing bench checks. The firmware bench supplies the resolved 1-Wire, LED and NEC traces. For the named protocols, the existing runner replays peer drives and logs the RTL-resolved bus. Its model provides stimulus timing only. The two-lane I²C capture uses the existing cocotb wired-bus helper's resolved SDA and SCL. The USB top-level captures combine pad output enables and peer input. UART, SPI-device, and other receiver comparisons cover what crossed the probed wire. They use the existing RTL fixtures for internal behavior.

The VCD records single-bit signals on a 10 ns grid using only states observed in RTL simulation. Half-tick ties round forward and simultaneous changes are coalesced. Decoders see the signal time span including observed idle at both ends. The clock-based named and firmware cases use 40 MHz and ordinary fetch. The held-out case uses the existing top-level bench with behavioral instruction memory. These captures do not measure programmable pad or transceiver behavior.

The runner preserves the baseline and damaged VCD, stdout, stderr, decoder help, versions and source hashes. Tool failure, missing support, and timeout fail the job. The UART layer of LIN and DMX512 supplies BREAK events to the upper decoder. Application-level annotations are selected for those two stacks because BREAK deliberately violates UART framing. Warnings and errors in the selected annotations or sigrok's stderr fail a baseline. First qualify the Ubuntu decoder metadata and exact annotation text. If an actual waveform interpretation disagrees, retain the raw annotation and resolve it against the published rules before changing the expectation.

The primary text layout and channel names are version-dependent. Confidence refers to the configured decoder ID and interface hypothesis. Every Ubuntu package run, annotation layout, waveform result, and runtime remains PENDING.

## Replay

On Ubuntu with `iverilog`, `sigrok-cli` and its `libsigrokdecode` package available, use the existing top-level test dependencies and the new standalone tests.

```sh
python -m pip install -r test/requirements.txt
python -m unittest discover -s verification -p test_sigrok_check.py -v
python verification/sigrok_check.py --list
python verification/sigrok_check.py --case uart
python verification/sigrok_check.py
git diff --exit-code 3687630 HEAD -- src info.yaml .github/workflows/gds.yaml
```

The manual workflow accepts the same case filter. Run the full suite for release evidence and request independent review of the annotations and resolved waveforms after the source freezes.

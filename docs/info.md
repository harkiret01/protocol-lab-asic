## How it works

Protocol Lab has two independently programmable timing engines. Each fetches 32-bit instructions from its own 256-word SRAM, loaded over the dedicated management SPI port. Both engines can read all eight synchronized protocol pins. Each driven pin has one configured owner, so the engines can run different programs on separate outputs.

Firmware defines when to sample, drive or release pins, how to interpret a request and what reply to send. The engines use a shared cycle counter to schedule pin changes and timestamp received bytes. Loading a different program changes the wire protocol. The supplied examples implement UART, SPI (modes 0–3), I2C, 1-Wire, WS2812B LED data, NEC infrared and Manchester encoding on the same engines, with no change to the hardware.

| Pins | Function |
| --- | --- |
| `clk`, `rst_n`, `ena` | Core clock, active-low reset, project enable |
| `ui[0]`, `ui[1]`, `ui[2]` | Management SPI CS_n, SCLK, MOSI |
| `uo[0]` | Management SPI MISO |
| `uo[1]`, `uo[2]` | Engines 0 and 1 running |
| `uo[3]`, `uo[4]` | Engines 0 and 1 fault |
| `uo[5]`, `uo[6]` | Engines 0 and 1 RX data available |
| `uo[7]` | Sticky management SPI framing error |
| `uio[0]`–`uio[7]` | Bidirectional protocol pins PROTO_0 through PROTO_7 |

L1 (early fetch) allows eligible sequential instructions to execute one clock apart. The external-pin RTL benchmark took 35 clocks with L1 (early fetch) and 67 with both options off. Check the [example compatibility table](examples.md#compatibility-with-l1-early-fetch) before enabling it.

The Shifter (USB and Ethernet send) plays packed symbols from program memory at a fixed rate. RTL pin tests decoded a low-speed USB DATA0 packet and a 10BASE-T frame with valid checksums. Both are send-only examples. At 40 MHz, USB sends 1.23% slow against a ±1.5% allowance, and the demo board's clock accuracy is unconfirmed. Ethernet requires an external line driver and transformer.

The formal gate covers 14 engine properties and three two-lane properties, including ownership and safe release. It passed on archived source-matching digital models. The official Tiny Tapeout build, precheck and all 12 gate-level tests passed on this hardware in [run `52413754861`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/52413754861), with post-route timing closed at 40 MHz in three corners. Nothing has been measured on silicon. [Write-up and evidence](submission/WRITEUP.md)

## How to test

Select the project, keep `ena` asserted and supply a stable core clock while holding `rst_n` low. Keep CS high and SCLK low during reset, then release reset before sending commands.

Use SPI mode 0, MSB first, with exactly 64 bits per active-low CS interval. Allow at least eight core clocks for each SCLK half-period, MOSI setup before each rising SCLK edge, and CS setup, hold and inactive gap. Change CS while SCLK is low.

| Frame | Fields in wire order |
| --- | --- |
| MOSI command | opcode [63:56], engine [55:48], address [47:32], payload [31:0] |
| MISO reply | magic `A5` [63:56], status [55:48], info [47:32], data [31:0] |

Use engine `00` or `01`. A valid command commits when the chip observes CS rise. The MISO frame carries the previous command's reply, so send PING (`00`) to retrieve the last reply in a batch. Check magic `A5` and status `00` for acceptance. Short or long frames set `uo[7]` and have no command side effects. The [host reference](host.md) lists all status codes and command fields.

1. Send STOP (`05`), FLUSH (`0A`) and INVALIDATE (`0D`) for the selected engine.
2. Send WRITE (`01`) for each instruction word, then READ (`02`) at each written address and compare the reply data with the image.
3. Send CONFIG (`03`) with the owner mask in payload [7:0] and the open-drain mask in [15:8]. Keep the upper payload bits zero. Use TX PUSH (`07`) to preload bytes if the program needs them.
4. Send START (`04`) to run from address zero. Use the running, fault and RX-ready pins above or send STATUS (`06`) at address zero. Its reply data contains fault [31:24], RX level [23:16], TX level [15:8] and flags [7:0]. Use RX POP (`08`) to collect received bytes. The data field holds the PUSH timestamp [31:8] and byte [7:0].

To enable either optional mode, send command `0E` before START with address zero
and payload bit 0 for L1 (early fetch) or bit 1 for the Shifter (USB and Ethernet
send). Read back STATUS address 6 to confirm the settings. Use both options off
for the unchanged UART echo sequence below.

### UART echo example

Connect the UART peer's TX to `uio[0]` and its RX to `uio[1]`. Keep the incoming line idle high and pull the outgoing line high when the chip releases it. Use nominal 115,200 baud, 8N1, with a 40 MHz core clock. The program uses 347 core clocks per bit.

Send these MOSI frames in order. The spaces separate the four hexadecimal fields and are omitted on the wire.

| Operation | Frame |
| --- | --- |
| STOP, FLUSH, INVALIDATE engine 0 | `05 00 0000 00000000`, `0A 00 0000 00000000`, `0D 00 0000 00000000` |
| WRITE every line of `programs/uart_echo.hex` into consecutive addresses | `01 00 0000 7C061A80` for the first line through `01 00 00FF 00000000` for the last |
| READ every written address and match the words | `02 00 0000 00000000` through `02 00 00FF 00000000` |
| CONFIG to own only TX on `uio[1]`, push-pull | `03 00 0000 00000002` |
| PING to retrieve CONFIG acceptance | `00 00 0000 00000000` |
| START, with no TX preload | `04 00 0000 00000000` |

After START, wait for `uo[1]` to go high and send UART byte `0x5A` promptly on `uio[0]`. The first falling edge must arrive before the program's 400,000-clock wait expires. Expect `0x5A` back on `uio[1]`. The engine halts after the reply. Wait for `uo[1]` to go low, then send STATUS (`06 00 0000 00000000`) to clock out START acceptance. Then send RX POP (`08 00 0000 00000000`) twice, followed by PING (`00 00 0000 00000000`). The first POP shifts out the STATUS reply, whose fault field should be zero. The POP replies arrive during the second POP and the PING. Expect `A5 00 0000 TTTTTT5A` followed by `A5 00 0000 TTTTTT00`, where each `TTTTTT` is its own PUSH timestamp. The bytes are the echo and the firmware success code. A false start or bad stop bit queues `0xE2` alone and sends no UART reply.

**Fault recovery.** HALT, STOP and faults release the engine's outputs. Read STATUS before restarting to retain the fault code. Correct the cause, then STOP and FLUSH. Invalidate, reload and read back if the program needs repair. START clears the engine fault. If `uo[7]` is high, correct the SPI framing and send CLEAR HOST ERROR (`09`). After a chip reset, reload programs and restore pin configuration.

## External hardware

Use a common ground and match the management SPI and protocol signals to the board's I/O voltage and the peer's logic thresholds. Use level translation or a transceiver when the connected device requires it.

For I2C, configure both SCL and SDA as open drain and fit a pull-up on each line to a rail compatible with every connected device. Choose pull-ups for the bus capacitance and required rise time. Use external bias wherever an idle level must persist while the chip releases its pins, including the UART TX line in the example.

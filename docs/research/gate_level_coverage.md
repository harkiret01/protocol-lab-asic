# SPI and I²C coverage in the Tiny Tapeout testbench

The cocotb tests use the top-level pins and the existing program images at
base `4336fe9`. The host writes the unpadded words from each HEX image, uses
the pin masks from its JSON manifest, preloads TX, and starts engine 0.
The tests check the status and RX FIFO over the host pins after completion.
The original `test_project` host, UART, HALT and reset checks share the same
host frame helper.

| Test | Image | Pin and host checks |
| --- | --- | --- |
| `test_spi_mode0` | `spi_mode0.hex` (18 words) | Idle-low SCLK, active-low CS, 16 clock edges, MOSI `A6` sampled MSB first on rising leading edges. The target sets up MISO `96` at select and on falling trailing edges. The controller releases its outputs and returns `96` in RX. |
| `test_spi_mode3` | `spi_mode3.hex` (18 words) | Idle-high SCLK, active-low CS, 16 clock edges, MOSI `A6` sampled on rising trailing edges. The target sets up MISO `96` on falling leading edges. The controller releases its outputs and returns `96` in RX. |
| `test_i2c_write` | `i2c_write_400k.hex` (37 words) | START, address `50` with write bit, register `10`, data `A5`, target ACK after each byte, STOP, and host RX `[00]`. |
| `test_i2c_read` | `i2c_read_400k.hex` (64 words) | START, address `50` with write bit, register `10`, repeated START, and address `50` with read bit, with target ACKs. The target sends `96` MSB first. The controller NACKs the only read byte, generates STOP, and returns RX `[96, 00]`. |
| `test_i2c_controller_and_device` | `i2c_device.hex` (84 words) in lane 1 with `i2c_write_400k.hex`, then `i2c_read_400k.hex`, in lane 0 | The bench joins SDA pins 1 and 2 and decodes the wires. Lane 0 writes `9C`, reads it back twice, and gets a NACK from the unowned address `51`. Every ACK is attributed to the engine that pulled SDA low. The device keeps running without a fault and releases SDA on host STOP. |

The SPI and I²C monitors derive wire expectations from the program manifests
and protocol references. The non-palindromic response byte `96` makes bit
reversal visible at RX. Both I²C tests resolve SDA and SCL as a wired AND
with pull-ups and fail if either line has its output enable and output value
high at any sample. The target only pulls SDA low, releasing it for a high
bit. [SPI mode table](https://onlinedocs.microchip.com/oxy/GUID-80B1922D-872B-40C8-A8A5-0CBE009FD908-en-US-3/GUID-FE267563-79CA-426B-AEE6-6D520EFE3C4E.html)
· [NXP UM10204 Rev. 7.0, §3.1](https://www.nxp.com/docs/en/user-guide/UM10204.pdf)
· [Independent observation and falsification](verification.md#independent-observations)

## Timing and scope

The core clock period is 25 ns. Host frames follow the eight-core-cycle
half-period and CS gaps in the [host protocol](../host.md). Pipelining the
previous response into the next command reduces simulated clock cycles.
The monitors run from before START is sent. They sample at 1 ns after each
rising core edge and drive their response before the next core edge. The
SPI images schedule 20-cycle half-periods, and the I²C images use 60-cycle
low and 40-cycle high delays plus instruction overhead. The tests use these
intervals for digital sampling and synchronization margin. They cover one
transfer per image with digital pull-ups and no target clock stretching.
Electrical compliance, sub-cycle transients, and speed qualification are
outside this test's scope.

The earlier routed baseline at `debabd0` ran only `test_project` and reported
2,774,051 ns of simulated time and 118.09 s of wall time with Icarus Verilog
13.0 and cocotb 2.1.0. The extended suite's routed-netlist validation and
wall time remain pending the reviewer's `gds` run and its `gl_test` job.
[Routed baseline run 50132740761](https://github.com/wandrew002/protocol-lab-asic/actions/runs/50132740761/job/154627852301)

## Falsification in RTL CI

Commit `d29ea6a` changed four expectations while leaving the transmitted
data and slave responses intact. The [falsification run 50153044167](https://github.com/wandrew002/protocol-lab-asic/actions/runs/50153044167)
logged `TESTS=5 PASS=1 FAIL=4 SKIP=0` with cocotb 2.1.0 and Icarus Verilog 12.0.
The smoke test passed, and all four new tests reached the intended checks.

| Test | Incorrect expectation | Observed assertion |
| --- | --- | --- |
| `test_spi_mode0` | MOSI `A7` | Pin decoder received `A6`. |
| `test_spi_mode3` | Host RX `[97]` | Host returned `[96]`. |
| `test_i2c_write` | Write data `A4` | Pin decoder received `A5`. |
| `test_i2c_read` | Host RX `[97, 00]` | Host returned `[96, 00]`. |

Commit `9749624` restored all four expectations.

The restored tests at `d4e1581` logged `TESTS=5 PASS=5 FAIL=0 SKIP=0` in
7,483,005 ns of simulated time with the same RTL simulator and cocotb
versions. [Passing RTL run 50153386107](https://github.com/wandrew002/protocol-lab-asic/actions/runs/50153386107)

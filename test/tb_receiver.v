// SPDX-License-Identifier: Apache-2.0
`timescale 1ns / 1ps
`default_nettype none
module tb_receiver;
    reg clk, rst_n, ena;
    reg [7:0] ui_in, uio_in;
    wire [7:0] uo_out, uio_out, uio_oe;
    tt_um_harkiret_protocol_lab chip (
        .clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui_in), .uio_in(uio_in),
        .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe)
    );

    // Observation only. All control, data, and results use the public pins.
    wire start_lane = chip.start_cmd[0];
    wire stop_lane = chip.stop_cmd[0];
    wire lane_reset_n = chip.core_rst_n;
    wire active = chip.lanes[0].present.receiving;
    wire write_word = chip.lanes[0].present.capture_write;
    wire [7:0] write_address = chip.lanes[0].present.capture_addr;
    wire [31:0] write_data = chip.lanes[0].present.capture_data;
    wire [7:0] fault = chip.faults[0];
    wire [7:0] pc = chip.pc[0];
    wire [7:0] isr = chip.lanes[0].present.engine.isr;
    wire [7:0] x = chip.lanes[0].present.engine.loop_count;
    wire [7:0] y = chip.lanes[0].present.engine.loop_count_y;
    wire finished = chip.done[0];
`ifdef PL_USE_IHP_SRAM
    wire sram_macro = 1'b1;
`else
    wire sram_macro = 1'b0;
`endif
endmodule
`default_nettype wire

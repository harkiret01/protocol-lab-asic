// SPDX-License-Identifier: Apache-2.0
// IHP single-port instruction store. A write consumes the read port: valid_o
// is low for that cycle. Fetch and host write must therefore be exclusive.
// Reset/invalidate clear validity only; SRAM contents are never reset.
`default_nettype none
module pl_ihp_sram_port #(parameter integer AW = 6, parameter RX_PORT = 0) (
    input wire clk, input wire rst_n, input wire invalidate_i,
    input wire [AW-1:0] addr_i,
    output wire [31:0] data_o, output reg valid_o,
    input wire read_disable_i,
    input wire write_i, input wire [AW-1:0] write_addr_i,
    input wire [31:0] write_data_i
);
    localparam integer DEPTH = 1 << AW;
    reg [DEPTH-1:0] valid;
    wire [31:0] raw_data;
    wire read_enable = !RX_PORT || !read_disable_i;
    wire enabled = rst_n && !invalidate_i && (read_enable || write_i);
    wire [7:0] macro_addr = {{(8-AW){1'b0}}, write_i ? write_addr_i : addr_i};

    always @(posedge clk) begin
        if (!rst_n || invalidate_i) begin
            valid <= 0;
            valid_o <= 0;
        end else begin
            valid_o <= read_enable && !write_i && valid[addr_i];
            if (write_i) valid[write_addr_i] <= 1'b1;
        end
    end
    assign data_o = valid_o ? raw_data : 32'b0;

    RM_IHPSG13_1P_256x32_c2_bm_bist sram (
        .A_CLK(clk), .A_MEN(enabled), .A_WEN(write_i), .A_REN(read_enable && !write_i),
        .A_ADDR(macro_addr), .A_DIN(write_data_i), .A_DLY(1'b1),
        .A_DOUT(raw_data), .A_BM(32'hffffffff),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0),
        .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'b0),
        .A_BIST_DIN(32'b0), .A_BIST_BM(32'b0)
    );
endmodule

// Keep the original positional interface for the standalone SRAM bench.
module pl_ihp_sram #(parameter integer AW = 6) (
    input wire clk, rst_n, invalidate_i,
    input wire [AW-1:0] addr_i,
    output wire [31:0] data_o,
    output wire valid_o,
    input wire write_i,
    input wire [AW-1:0] write_addr_i,
    input wire [31:0] write_data_i
);
    pl_ihp_sram_port #(.AW(AW)) impl (
        .clk(clk), .rst_n(rst_n), .invalidate_i(invalidate_i),
        .addr_i(addr_i), .data_o(data_o), .valid_o(valid_o), .read_disable_i(1'b0),
        .write_i(write_i), .write_addr_i(write_addr_i), .write_data_i(write_data_i)
    );
endmodule

// PDK supplies physical/timing views. Functional simulation must define SIM
// and compile the unmodified PDK Verilog model with FUNCTIONAL, never this stub.
`ifndef SIM
/* verilator lint_off UNDRIVEN */
/* verilator lint_off UNUSEDSIGNAL */
(* blackbox *)
module RM_IHPSG13_1P_256x32_c2_bm_bist (
    input wire A_CLK, A_MEN, A_WEN, A_REN,
    input wire [7:0] A_ADDR, input wire [31:0] A_DIN,
    input wire A_DLY, output wire [31:0] A_DOUT,
    input wire [31:0] A_BM,
    input wire A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
    input wire [7:0] A_BIST_ADDR,
    input wire [31:0] A_BIST_DIN, A_BIST_BM
);
endmodule
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNDRIVEN */
`endif
`default_nettype wire

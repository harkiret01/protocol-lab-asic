// SPDX-License-Identifier: Apache-2.0
// Single-clock FIFO. Acceptance uses pre-edge occupancy; no bypass/replacement.
`default_nettype none
module pl_fifo #(
    parameter integer WIDTH = 8,
    parameter integer DEPTH = 8
) (
    input  wire clk,
    input  wire rst_n,
    input  wire clear_i,
    input  wire push_i,
    input  wire [WIDTH-1:0] data_i,
    input  wire pop_i,
    output wire [WIDTH-1:0] data_o,
    output wire empty_o,
    output wire full_o,
    output wire [$clog2(DEPTH+1)-1:0] level_o
);
    localparam integer PTR_W = (DEPTH > 1) ? $clog2(DEPTH) : 1;
    localparam integer LEVEL_W = $clog2(DEPTH+1);
    reg [WIDTH-1:0] storage [0:DEPTH-1];
    reg [PTR_W-1:0] rd_ptr, wr_ptr;
    reg [LEVEL_W-1:0] level;
    wire push_ok = push_i && !full_o;
    wire pop_ok = pop_i && !empty_o;

    assign empty_o = (level == 0);
    assign full_o = (level == DEPTH);
    assign level_o = level;
    assign data_o = empty_o ? {WIDTH{1'b0}} : storage[rd_ptr];

    always @(posedge clk) begin
        if (!rst_n || clear_i) begin
            rd_ptr <= 0;
            wr_ptr <= 0;
            level <= 0;
        end else begin
            if (push_ok) begin
                storage[wr_ptr] <= data_i;
                wr_ptr <= (wr_ptr == DEPTH-1) ? 0 : wr_ptr + 1'b1;
            end
            if (pop_ok)
                rd_ptr <= (rd_ptr == DEPTH-1) ? 0 : rd_ptr + 1'b1;
            case ({push_ok,pop_ok})
                2'b10: level <= level + 1'b1;
                2'b01: level <= level - 1'b1;
                default: level <= level;
            endcase
        end
    end
endmodule
`default_nettype wire

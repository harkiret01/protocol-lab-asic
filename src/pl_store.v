// SPDX-License-Identifier: Apache-2.0
// Synchronous register-store baseline. Data intentionally has no reset.
`default_nettype none
module pl_store #(parameter AW=6) (
 input wire clk, input wire rst_n, input wire invalidate_i,
 input wire [AW-1:0] addr_i, output reg [31:0] data_o, output reg valid_o,
 input wire write_i, input wire [AW-1:0] write_addr_i,
 input wire [31:0] write_data_i
);
 localparam DEPTH=(1<<AW);
 reg [31:0] mem[0:DEPTH-1];
 reg [DEPTH-1:0] valid;
 always @(posedge clk) begin
  if (!rst_n) begin valid<=0; data_o<=0; valid_o<=0; end
  else begin
   data_o<=mem[addr_i]; valid_o<=valid[addr_i];
   if (invalidate_i) begin valid<=0; valid_o<=0; end
   else if (write_i) begin mem[write_addr_i]<=write_data_i; valid[write_addr_i]<=1; end
  end
 end
endmodule
`default_nettype wire

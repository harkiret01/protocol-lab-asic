// SPDX-License-Identifier: Apache-2.0
// Single-port synchronous instruction store. Data intentionally has no reset.
`default_nettype none
module pl_store #(parameter AW=6, RX_PORT=0) (
 input wire clk, input wire rst_n, input wire invalidate_i,
 input wire [AW-1:0] addr_i, output wire [31:0] data_o, output wire valid_o,
 input wire read_disable_i, input wire write_i, input wire [AW-1:0] write_addr_i,
 input wire [31:0] write_data_i
);
`ifdef PL_USE_IHP_SRAM
 pl_ihp_sram_port #(.AW(AW),.RX_PORT(RX_PORT)) impl (
  .clk(clk), .rst_n(rst_n), .invalidate_i(invalidate_i),
  .addr_i(addr_i), .data_o(data_o), .valid_o(valid_o),
  .read_disable_i(read_disable_i),.write_i(write_i), .write_addr_i(write_addr_i), .write_data_i(write_data_i)
 );
`else
 wire read_enable = !RX_PORT || !read_disable_i;
 localparam DEPTH=(1<<AW);
 reg [31:0] mem[0:DEPTH-1];
 reg [DEPTH-1:0] valid;
 reg [31:0] read_data;
 reg read_valid;
 assign data_o=read_valid ? read_data : 32'b0;
 assign valid_o=read_valid;
 always @(posedge clk) begin
  if (!rst_n) begin valid<=0; read_data<=0; read_valid<=0; end
  else begin
   if (read_enable) read_data<=mem[addr_i];
   read_valid<=read_enable && !write_i && valid[addr_i];
   if (invalidate_i) begin valid<=0; read_valid<=0; end
   else if (write_i) begin mem[write_addr_i]<=write_data_i; valid[write_addr_i]<=1; end
  end
 end
`endif
endmodule
`default_nettype wire

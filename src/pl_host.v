// SPDX-License-Identifier: Apache-2.0
// Sampled mode-0 SPI. Commit only after exactly 64 bits and CS release.
`default_nettype none
module pl_host (
 input wire clk, input wire rst_n, input wire cs_n_i,
 input wire sclk_i, input wire mosi_i, input wire [63:0] response_i,
 output wire miso_o, output reg command_valid_o,
 output reg [63:0] command_o, output reg frame_error_o
);
 (* async_reg = "true" *) reg [2:0] meta, sync;
 reg cs_prev, sclk_prev;
 reg [63:0] rx_shift, tx_shift;
 reg [6:0] bit_count;
 reg active, excessive;
 wire cs=sync[2], sclk=sync[1], mosi=sync[0];
 assign miso_o=active ? tx_shift[63] : 1'b0;
 always @(posedge clk) begin
  if (!rst_n) begin
   meta<=3'b100; sync<=3'b100; cs_prev<=1; sclk_prev<=0;
   rx_shift<=0; tx_shift<=0; bit_count<=0; active<=0; excessive<=0;
   command_valid_o<=0; command_o<=0; frame_error_o<=0;
  end else begin
   meta<={cs_n_i,sclk_i,mosi_i}; sync<=meta;
   cs_prev<=cs; sclk_prev<=sclk;
   command_valid_o<=0; frame_error_o<=0;
   if (cs_prev && !cs) begin
    active<=1; bit_count<=0; excessive<=0; rx_shift<=0; tx_shift<=response_i;
    if (sclk) begin excessive<=1; frame_error_o<=1; end
   end else if (!cs_prev && cs) begin
    active<=0;
    if (active && bit_count==64 && !excessive && !sclk) begin
     command_o<=rx_shift; command_valid_o<=1;
    end else frame_error_o<=1;
   end else if (active && !cs) begin
    if (!sclk_prev && sclk) begin
     if (bit_count<64) begin
      rx_shift<={rx_shift[62:0],mosi}; bit_count<=bit_count+1'b1;
     end else excessive<=1;
    end
    if (sclk_prev && !sclk) tx_shift<={tx_shift[62:0],1'b0};
   end
  end
 end
endmodule
`default_nettype wire

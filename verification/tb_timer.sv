// SPDX-License-Identifier: Apache-2.0
// A real full counter revolution: no forced internal state or jumping time input.
`timescale 1ns/1ps
`default_nettype none
module tb_timer;
  reg clk=0;always #5 clk=~clk;
  reg rst_n=0,start=0;reg [23:0] now=0;
  wire [5:0] addr;reg [31:0] memory[0:63],data=0;
  wire running;wire [7:0] fault,pins,oe;wire ev;wire[3:0]kind;wire[23:0]stamp;
  integer i,cycles=0;
  pl_engine dut(.clk(clk),.rst_n(rst_n),.start_i(start),.stop_i(1'b0),.start_pc_i(6'd0),.owner_i(8'hff),.open_drain_i(8'd0),
    .time_i(now),.pins_i(8'd0),.imem_addr_o(addr),.imem_data_i(data),.imem_valid_i(1'b1),
    .tx_valid_i(1'b0),.tx_data_i(8'd0),.tx_pop_o(),.rx_full_i(1'b0),.rx_push_o(),.rx_data_o(),
    .pins_o(pins),.oe_o(oe),.running_o(running),.done_o(),.fault_o(fault),.event_valid_o(ev),.event_kind_o(kind),.event_data_o(),.event_time_o(stamp));
  always @(posedge clk)begin if(!rst_n)now<=0;else now<=now+1'b1;data<=memory[addr];end
  initial begin
    for(i=0;i<64;i=i+1)memory[i]=0;
    memory[0]=32'ha0000000;memory[1]=32'h607fffff;memory[2]=32'h607fffff;memory[3]=32'hb0000100;
    repeat(3)@(negedge clk);rst_n=1;start=1;@(negedge clk);start=0;
    while(running && cycles<17000000)begin @(posedge clk);#1;cycles=cycles+1;end
    if(cycles<16777216 || running || fault!=11 || !ev || kind!=15 || oe!=0)
      $fatal(1,"sticky anchor expiry failed cycles=%0d running=%0d fault=%0d event=%0d kind=%0d time=%0d",cycles,running,fault,ev,kind,now);
    $display("PASS tb_timer continuous_cycles=%0d fault=%0d wrapped_time=%0d",cycles,fault,stamp);$finish;
  end
endmodule
`default_nettype wire

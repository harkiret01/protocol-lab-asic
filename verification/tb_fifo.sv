// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none
module tb_fifo;
  reg clk=0; always #5 clk=~clk;
  reg rst_n=0, clear=0, push=0, pop=0;
  reg [7:0] din=0; wire [7:0] dout; wire empty,full; wire [3:0] level;
  integer checks=0,i;
  pl_fifo #(.WIDTH(8),.DEPTH(8)) dut(.clk(clk),.rst_n(rst_n),.clear_i(clear),.push_i(push),.data_i(din),.pop_i(pop),.data_o(dout),.empty_o(empty),.full_o(full),.level_o(level));
  task step; begin @(posedge clk); #1; end endtask
  task check(input c,input [8*100-1:0] m); begin checks=checks+1;if(c!==1'b1)$fatal(1,"FIFO: %0s level=%0d",m,level);end endtask
  task drive(input p,input q,input [7:0] d); begin @(negedge clk);push=p;pop=q;din=d;step();end endtask
  initial begin
    repeat(2)step();@(negedge clk);rst_n=1;
    check(empty && !full && level==0,"reset empty");
    drive(0,1,0);check(empty && level==0,"empty pop rejected");
    drive(1,1,8'h42);check(level==1 && dout==8'h42,"empty collision accepts only push");
    drive(0,1,0);check(empty,"pop accepted");
    for(i=0;i<8;i=i+1) drive(1,0,i);
    check(full && level==8 && dout==0,"FIFO reaches full in order");
    drive(1,0,99);check(full && dout==0,"full push rejected");
    drive(1,1,99);check(level==7 && dout==1,"full collision accepts only pop");
    drive(1,1,8);check(level==7 && dout==2,"middle collision conserves count and order");
    for(i=2;i<9;i=i+1) begin check(dout==i,"data order through wrap");drive(0,1,0);end
    check(empty && level==0,"drain empty");
    drive(1,0,33);@(negedge clk);clear=1;push=1;pop=1;step();check(empty && level==0,"clear wins over requests");
    @(negedge clk);clear=0;push=0;pop=0;step();
    $display("PASS tb_fifo checks=%0d",checks);$finish;
  end
  initial begin #10000;$fatal(1,"FIFO watchdog");end
endmodule
`default_nettype wire

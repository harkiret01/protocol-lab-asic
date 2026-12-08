// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_sram64;
 parameter integer AW=6;
 localparam integer DEPTH=1<<AW;
 reg clk=0, rst_n=0, invalidate=0, write=0;
 reg [AW-1:0] addr=0, write_addr=0;
 reg [31:0] write_data=0;
 wire [31:0] data;
 wire valid;
 integer i,checks=0;
 pl_ihp_sram #(.AW(AW)) dut(clk,rst_n,invalidate,addr,data,valid,write,write_addr,write_data);
 always #12.5 clk=~clk;
 task tick; begin @(posedge clk); #1; end endtask
 task require(input condition, input [255:0] message);
  begin checks=checks+1; if(condition!==1'b1) $fatal(1,"SRAM CHECK FAILED: %0s",message); end
 endtask
 function [31:0] pattern(input integer n);
  pattern=32'h9e3779b9*n ^ 32'ha5c33c5a;
 endfunction
 initial begin
  tick; require(!valid,"reset invalidates read");
  @(negedge clk); rst_n=1;
  for(i=0;i<DEPTH;i=i+1) begin
   @(negedge clk);addr=i;tick;require(!valid,"uninitialized word invalid");
  end
  for(i=0;i<DEPTH;i=i+1) begin
   @(negedge clk);write=1;write_addr=i;write_data=pattern(i);
   tick;require(!valid,"write is not a valid read");
  end
  @(negedge clk);write=0;
  for(i=0;i<DEPTH;i=i+1) begin
   @(negedge clk);addr=i;tick;
   require(valid,"loaded read valid");require(data===pattern(i),"loaded read matches");
  end
  @(negedge clk);invalidate=1;tick;require(!valid,"invalidate cancels valid output");
  @(negedge clk);invalidate=0;
  for(i=0;i<DEPTH;i=i+1) begin
   @(negedge clk);addr=i;tick;require(!valid,"invalidation does not imply SRAM reset");
  end
  @(negedge clk);write=1;write_addr=DEPTH-1;write_data=32'h12345678;tick;
  @(negedge clk);write=0;addr=DEPTH-1;tick;
  require(valid && data===32'h12345678,"reload last word");
  @(negedge clk);rst_n=0;write=1;write_addr=0;write_data=32'hdeadbeef;tick;
  require(!valid,"reset during write invalidates");
  @(negedge clk);rst_n=1;write=0;addr=DEPTH-1;tick;require(!valid,"stale post-reset data invalid");
  $display("SRAM_INTERFACE_PASS depth=%0d checks=%0d; functional model only, no timing/PDN claim",DEPTH,checks);
  $finish;
 end
 initial begin #100000;$fatal(1,"timeout");end
endmodule

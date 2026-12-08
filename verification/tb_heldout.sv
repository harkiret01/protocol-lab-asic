// SPDX-License-Identifier: Apache-2.0
// Independent external-pin peer/recorder. No internal DUT references or ISA model.
`timescale 1ns/1ps
`default_nettype none
module tb_heldout;
 reg clk=0; always #12.5 clk=~clk;
 reg rst_n=0; reg [7:0] ui=1,peer=8'hfe;
 wire [7:0] uo,pins,oe;
 wire [7:0] wire_pins=(pins&oe)|(peer&~oe);
 tt_um_harkiret_protocol_lab dut(.clk(clk),.rst_n(rst_n),.ena(1'b1),
  .ui_in(ui),.uo_out(uo),.uio_in(wire_pins),.uio_out(pins),.uio_oe(oe));
 reg [31:0] image[0:255]; reg [63:0] response,ignored;
 reg [4095:0] image_path,trace_path;
 integer fd,words=0,no_load=0,limit=0,case_id=0,p,b,m,k;
 reg active=0; realtime start_time;
 task sample;
  begin $fdisplay(fd,"S,%0d,%0.3f,%0d,%0d,%0d",case_id,$realtime,wire_pins,oe,uo); end
 endtask
 always @(wire_pins or oe or uo[3:1]) begin #0.001; if(active)sample(); end
 task step; begin @(posedge clk); #1; end endtask
 task frame(input [63:0] packet,output [63:0] received);
  integer bitnum;
  begin
   received=0;repeat(8)step();@(negedge clk);ui[0]=0;ui[1]=0;repeat(8)step();
   for(bitnum=63;bitnum>=0;bitnum=bitnum-1)begin
    @(negedge clk);ui[2]=packet[bitnum];repeat(8)step();
    @(negedge clk);ui[1]=1;repeat(8)step();received={received[62:0],uo[0]};
    @(negedge clk);ui[1]=0;
   end
   repeat(8)step();@(negedge clk);ui[0]=1;
   // Return at CS deassertion. A second transaction would exceed short WAIT bounds.
  end
 endtask
 task command(input [7:0] op,input [15:0] address,input [31:0] data);
  begin
   frame({op,8'b0,address,data},ignored);frame(64'b0,response);
   if(response[63:48]!==16'ha500)$fatal(1,"host response failure op=%h reply=%h",op,response);
  end
 endtask
 task request_level(input value);
  begin peer[0]=value;$fdisplay(fd,"R,%0d,%0.3f,%0d",case_id,$realtime,value); end
 endtask
 task run_case(input integer mode,input integer value,input integer phase);
  integer bitnum,nbits;
  begin
   if(limit==0 || case_id<limit)begin
    command(5,0,0);command(10,0,0);peer[0]=0;
    frame({8'h04,56'b0},ignored);start_time=$realtime;active=1;
    $fdisplay(fd,"B,%0d,%0d,%0d,%0d,%0.3f",case_id,mode,value,phase,start_time);sample();
    if(mode!=1)begin
     repeat(32)@(posedge clk);#(phase);
     if(mode==3)request_level(1);
     else begin
      nbits=(mode==2)?3:8;
      for(bitnum=7;bitnum>=8-nbits;bitnum=bitnum-1)begin
       request_level(1);
       if((value>>bitnum)&1)#2000;else #1000;
       request_level(0);
       if(bitnum>8-nbits)#1000;
      end
     end
    end
    if(mode==0)#26400;else #38400;
    #0.002;sample();active=0;
    $fdisplay(fd,"E,%0d,%0.3f",case_id,$realtime);
    command(6,0,0);$fdisplay(fd,"H,%0d,%0d",case_id,response[31:0]);
    case_id=case_id+1;
   end
  end
 endtask
 initial begin
  if(!$value$plusargs("TRACE=%s",trace_path))$fatal(1,"TRACE required");
  if(!$value$plusargs("WORDS=%d",words))words=0;
  if(!$value$plusargs("NO_LOAD=%d",no_load))no_load=0;
  if(!$value$plusargs("LIMIT=%d",limit))limit=0;
  fd=$fopen(trace_path,"w");if(!fd)$fatal(1,"cannot open trace");
  if(!no_load)begin
   if(words<1 || words>256)$fatal(1,"image length outside store");
   if(!$value$plusargs("PROGRAM=%s",image_path))$fatal(1,"PROGRAM required");
   $readmemh(image_path,image,0,words-1);
  end
  repeat(8)step();@(negedge clk);rst_n=1;repeat(12)step();
  command(0,0,0);if(response[47:32]!==16'h0200 || response[31:0]!==32'h504c0001)$fatal(1,"wrong identity");
  command(13,0,0);
  if(!no_load)begin
   for(k=0;k<words;k=k+1)command(1,k,image[k]);
   for(k=0;k<words;k=k+1)begin command(2,k,0);if(response[31:0]!==image[k])$fatal(1,"readback mismatch %d",k);end
  end
  command(3,0,2);
  for(p=0;p<3;p=p+1)begin
   for(b=0;b<256;b=b+1)run_case(0,b,3+8*p);
   for(m=1;m<=3;m=m+1)run_case(m,90,3+8*p);
  end
  $fclose(fd);$display("RECORDER_COMPLETE cases=%0d",case_id);$finish;
 end
 initial begin #500000000;$fatal(1,"held-out recorder watchdog");end
endmodule
`default_nettype wire

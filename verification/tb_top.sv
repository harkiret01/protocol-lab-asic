// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none
module tb_top;
  reg clk=0;always #12.5 clk=~clk;
  reg rst_n=0,ena=1;reg [7:0] ui=1,peer=8'h5a;
  wire [7:0] uo,pins,oe;
  wire [7:0] pin_input=(pins & oe)|(peer & ~oe);
  tt_um_harkiret_protocol_lab dut(.clk(clk),.rst_n(rst_n),.ena(ena),.ui_in(ui),.uo_out(uo),.uio_in(pin_input),.uio_out(pins),.uio_oe(oe));
  reg [63:0] response,ignored;integer checks=0,k,j,host_phase=0;reg [23:0] prevstamp;reg [31:0] snapshot_high;
  reg square_monitor=0;realtime last_square_rise=0;integer square_edges=0;
  always @(posedge pin_input[0])if(square_monitor && oe[0])begin
    if(last_square_rise>0)check($realtime-last_square_rise==1250.0,"engine waveform cadence survives other-lane host traffic and trace overflow");
    last_square_rise=$realtime;square_edges=square_edges+1;
  end
  task step;begin @(posedge clk);#1;end endtask
  task check(input c,input [8*130-1:0] m);begin checks=checks+1;if(c!==1'b1)$fatal(1,"TOP: %0s reply=%016h uo=%02h oe=%02h",m,response,uo,oe);end endtask
  task frame(input [63:0] command,input integer bits,output [63:0] received);integer b;begin
    received=0;@(negedge clk);#(host_phase);ui[0]=0;ui[1]=0;repeat(8)step();
    for(b=0;b<bits;b=b+1)begin
      @(negedge clk);#(host_phase);ui[2]=command[63-(b%64)];repeat(8)step();
      @(negedge clk);#(host_phase);ui[1]=1;repeat(8)step();received={received[62:0],uo[0]};
      @(negedge clk);#(host_phase);ui[1]=0;
    end
    repeat(8)step();@(negedge clk);#(host_phase);ui[0]=1;repeat(8)step();
  end endtask
  task command(input [7:0] op,input [7:0] engine,input [15:0] addr,input [31:0] payload,input [7:0] status);begin
    frame({op,engine,addr,payload},64,ignored);frame(64'b0,64,response);
    check(response[63:56]==8'ha5,"response magic");check(response[55:48]==status,"response status");
  end endtask
  task reset_chip;begin @(negedge clk);rst_n=0;ui=1;repeat(8)step();@(negedge clk);rst_n=1;repeat(12)step();end endtask
  initial begin
    reset_chip();check(oe==0 && uo[6:1]==0,"safe chip reset");
    command(0,0,0,0,0);check(response[31:0]==32'h504c0001 && response[47:32]==16'h0200,"PING identity and capacities");
    for(k=0;k<25;k=k+3)begin host_phase=k;command(0,0,0,0,0);check(response[31:0]==32'h504c0001,"host asynchronous phase sweep");end
    host_phase=0;command(255,0,0,32'hffffffff,2);command(1,2,0,32'h10010101,2);
    command(2,0,0,0,7);
    frame({8'h01,8'h00,16'h0000,32'h10010101},63,ignored);check(uo[7],"short frame sets sticky framing error");command(2,0,0,0,7);
    command(6,0,0,0,0);check(response[5],"host framing error observable over four-wire management link");
    command(9,0,0,0,0);check(!uo[7],"clear framing error");
    frame({8'h01,8'h00,16'h0000,32'h10010101},65,ignored);check(uo[7],"long frame sets framing error");command(2,0,0,0,7);
    command(9,0,0,0,0);
    command(1,0,255,32'h2200005a,0);command(2,0,255,0,0);check(response[31:0]==32'h2200005a,"upper instruction word load/readback");
    command(1,0,0,32'h10010101,0);command(1,0,1,32'h607fffff,0);
    command(2,0,0,0,0);check(response[31:0]==32'h10010101,"instruction readback");
    command(1,0,256,0,3);command(3,0,0,1,0);command(3,1,0,1,4);command(3,1,0,2,0);
    command(4,0,0,0,0);check(uo[1] && oe==1 && pins[0],"loaded program executes actual output");
    command(11,0,0,0,0);check(response[31:0]==32'h01010100,"trace output record includes physical value, OE and event data");
    command(12,0,0,0,0);snapshot_high=response[31:0];check(snapshot_high[7:4]==1,"trace output event kind");
    command(1,0,0,0,1);command(3,0,0,0,1);
    command(1,1,0,32'h10020202,0);command(1,1,1,32'h607fffff,0);command(4,1,0,0,0);
    check(uo[2:1]==3 && oe==3 && pins[1:0]==3,"two engines execute with disjoint pins");
    command(5,0,0,0,0);command(4,0,0,0,0);command(12,0,0,0,0);
    check(response[31:0]==snapshot_high,"popped trace high snapshot stable while new records arrive");
    command(5,1,0,0,0);check(uo[1] && !uo[2] && oe==1 && pins[0],"stopping engine1 does not disturb engine0");
    command(6,0,0,0,0);check(response[0] && response[31:24]==0,"unrelated host traffic preserves engine0");
    command(5,0,0,0,0);check(oe==0,"STOP releases outputs");

    // Full/empty management FIFO boundaries and loaded-program drain.
    command(10,1,0,0,0);
    for(j=0;j<8;j=j+1)command(7,1,0,j,0);
    command(7,1,0,99,6);command(6,1,0,0,0);check(response[15:8]==8 && response[2],"TX depth and full flag");
    command(1,1,0,32'h21000008,0);command(1,1,1,32'h90000064,0);command(1,1,2,32'h51000001,0);command(1,1,3,0,0);
    command(4,1,0,0,0);command(6,1,0,0,0);check(response[15:8]==0 && !response[0] && response[31:24]==0,"program consumes all TX entries");
    check(response[4],"trace overflow is sticky and execution did not stall");
    command(11,1,0,0,0); // Make room after the four earliest TX trace records.
    command(4,1,0,0,0);  // Empty TX eventually faults; this new event carries loss.
    for(j=0;j<4;j=j+1)command(11,1,0,0,0);
    command(12,1,0,0,0);check(response[7:4]==15 && response[0],"first later accepted record identifies preceding trace loss");
    command(10,1,0,0,0);command(6,1,0,0,0);check(!response[4],"stopped flush clears loss indication");
    command(1,1,0,32'h21000008,0);command(1,1,1,32'h220000a6,0);command(1,1,2,32'h80000000,0);command(1,1,3,32'h51000001,0);command(1,1,4,0,0);
    command(4,1,0,0,0);command(6,1,0,0,0);check(response[23:16]==8 && response[31:24]==0,"RX reaches capacity without corrupting execution");
    prevstamp=0;
    for(j=0;j<8;j=j+1)begin
      command(8,1,0,0,0);check(response[7:0]==8'ha6,"RX data byte correct");
      if(j>0)check(response[31:8]>prevstamp,"RX timestamps ordered by PUSH");prevstamp=response[31:8];
    end
    command(8,1,0,0,5);
    command(1,1,0,32'h21000009,0);command(4,1,0,0,0);command(6,1,0,0,0);
    check(response[31:24]==5 && response[23:16]==8 && !response[0],"ninth PUSH faults without overwriting FIFO");

    // A periodic waveform remains cycle-exact during host reload of the other lane.
    command(10,0,0,0,0);command(1,0,0,32'h10010001,0);command(1,0,1,32'h60000014,0);
    command(1,0,2,32'h10010101,0);command(1,0,3,32'h60000014,0);command(1,0,4,32'h50000000,0);
    square_edges=0;last_square_rise=0;square_monitor=1;command(4,0,0,0,0);
    command(10,1,0,0,0);command(13,1,0,0,0);command(1,1,0,32'hf0000000,0);command(1,1,1,0,0);
    command(2,1,0,0,0);check(response[31:0]==32'hf0000000,"other lane reload/readback while waveform runs");
    command(4,1,0,0,0);command(6,0,0,0,0);check(response[0] && response[4],"trace loss is nonblocking during waveform run");
    check(square_edges>=100,"waveform continues producing edges throughout host traffic");
    square_monitor=0;command(5,0,0,0,0);

    // STOP cancels a far-future staged action, even after its old due time.
    command(10,0,0,0,0);command(1,0,0,32'hc0010101,0);command(1,0,1,32'hd00186a0,0);command(1,0,2,0,0);
    command(4,0,0,0,0);check(oe==0,"STAGE does not drive outputs before deadline");command(5,0,0,0,0);
    repeat(100100)step();check(oe==0 && !uo[1],"stopped pending commit never fires later");
    command(13,0,0,0,0);command(2,0,1,0,7);command(1,0,0,32'hf0000000,0);command(4,0,0,0,0);command(6,0,0,0,0);
    check(response[31:24]==2,"invalidated old tail cannot execute after partial reload");
    reset_chip();command(2,0,0,0,7);command(6,0,2,0,0);check(response[31:0]==0 && oe==0,"reset invalidates program and ownership");
    $display("PASS tb_top checks=%0d",checks);$finish;
  end
  initial begin #30000000;$fatal(1,"top watchdog");end
endmodule
`default_nettype wire

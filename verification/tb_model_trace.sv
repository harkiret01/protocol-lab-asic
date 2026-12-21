// SPDX-License-Identifier: Apache-2.0
// Generic cycle stimulus adapter. It contains no instruction interpreter.
`timescale 1ns/1ps
`default_nettype none
module tb_model_trace #(parameter integer IMEM_AW=8);
  localparam integer DEPTH=1<<IMEM_AW;
  reg clk=0;always #5 clk=~clk;
  reg rst_n=0,start=0,stop=0,tx_valid=0,rx_full=0,l1=0,shifter=0;
  reg [7:0] owner=255,od=0,pins_i=255,tx_data=0;
  reg [IMEM_AW-1:0] start_pc=0;
  reg [23:0] now=0;reg [31:0] mem[0:DEPTH-1],stim[0:65535],imem_data=0;
  reg loaded[0:DEPTH-1],imem_valid=0;
  wire [IMEM_AW-1:0] addr;wire [7:0] pins,oe,fault,rx_data,event_data;
  wire running,done,tx_pop,rx_push,event_valid;wire [3:0] event_kind;wire [23:0] event_time;
  string program_file,stim_file,trace_file,valid_file;
  integer cycles=0,time_base=0,owner_arg=255,od_arg=0,pc_arg=0,l1_arg=0,shifter_arg=0,c,i,f,unused;
  reg pre_pop,pre_push;reg [7:0] pre_rx;
  pl_engine #(.IMEM_AW(IMEM_AW),.L1_SUPPORTED(1),.SHIFTER_SUPPORTED(1)) dut(.clk(clk),.rst_n(rst_n),.start_i(start),.stop_i(stop),.start_pc_i(start_pc),
    .owner_i(owner),.open_drain_i(od),.l1_i(l1),.shifter_i(shifter),.time_i(now),.pins_i(pins_i),.imem_addr_o(addr),.imem_data_i(imem_data),.imem_valid_i(imem_valid),
    .tx_valid_i(tx_valid),.tx_data_i(tx_data),.tx_pop_o(tx_pop),.rx_full_i(rx_full),.rx_push_o(rx_push),.rx_data_o(rx_data),
    .pins_o(pins),.oe_o(oe),.running_o(running),.done_o(done),.fault_o(fault),.event_valid_o(event_valid),
    .event_kind_o(event_kind),.event_data_o(event_data),.event_time_o(event_time));
  always @(posedge clk)begin imem_data<=mem[addr];imem_valid<=loaded[addr];end
  initial begin
    if(!$value$plusargs("PROGRAM=%s",program_file)||!$value$plusargs("STIMULI=%s",stim_file)||!$value$plusargs("TRACE=%s",trace_file)||!$value$plusargs("CYCLES=%d",cycles))
      $fatal(1,"requires PROGRAM,STIMULI,TRACE,CYCLES plusargs");
    if(cycles<1 || cycles>65536)$fatal(1,"CYCLES range 1..65536");
    unused=$value$plusargs("TIME_BASE=%d",time_base);unused=$value$plusargs("OWNER=%d",owner_arg);
    unused=$value$plusargs("OD=%d",od_arg);unused=$value$plusargs("START_PC=%d",pc_arg);
    unused=$value$plusargs("L1=%d",l1_arg);l1=l1_arg!=0;
    unused=$value$plusargs("SHIFTER=%d",shifter_arg);shifter=shifter_arg!=0;
    owner=owner_arg;od=od_arg;start_pc=pc_arg;
    for(i=0;i<DEPTH;i=i+1)begin mem[i]=0;loaded[i]=1;end
    $readmemh(program_file,mem);$readmemh(stim_file,stim,0,cycles-1);
    if($value$plusargs("VALID=%s",valid_file))$readmemh(valid_file,loaded);
    f=$fopen(trace_file,"w");if(f==0)$fatal(1,"cannot create trace output");
    $fdisplay(f,"cycle,time,pins_in,pins,oe,fault,running,done,event_valid,event_kind,event_data,event_time,tx_pop,rx_push,rx_data");
    repeat(3)begin @(posedge clk);#1;end
    for(c=0;c<cycles;c=c+1)begin
      @(negedge clk);now=(time_base+c)&24'hffffff;
      pins_i=stim[c][31:24];tx_valid=stim[c][23];rx_full=stim[c][22];start=stim[c][21];stop=stim[c][20];rst_n=!stim[c][19];tx_data=stim[c][15:8];
      @(posedge clk);pre_pop=tx_pop;pre_push=rx_push;pre_rx=rx_data;#1;
      $fdisplay(f,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",c,now,pins_i,pins,oe,fault,running,done,event_valid,event_kind,event_data,event_time,pre_pop,pre_push,pre_rx);
    end
    $fclose(f);$display("PASS tb_model_trace cycles=%0d",cycles);$finish;
  end
endmodule
`default_nettype wire

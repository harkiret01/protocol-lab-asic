// SPDX-License-Identifier: Apache-2.0
// 40 MHz fixture for the firmware pin monitors and cycle differential.
`timescale 1ns/1ps
`default_nettype none
module tb_named_protocols;
  reg clk=0;
  always #12.5 clk=~clk;
  reg rst_n=0, start=0;
  reg [7:0] owner=0, od=0, bias=0;
  tri [7:0] bus;
  wire peer_low=1'b0;
  reg l1=0;
  reg [15:0] drive=0, next_drive;
  reg [7:0] sync1=0, sync2=0;
  reg [23:0] now=0;
  reg [31:0] mem[0:255], data=0;
  reg [7:0] tx[0:7];
  integer tx_count=0, tx_index=0;
  wire [7:0] addr, pins, oe, fault, rx_data;
  wire running, done, tx_pop, rx_push;
  wire tx_valid=(tx_index<tx_count);
  wire [7:0] tx_data=tx_valid ? tx[tx_index] : 8'b0;
  pl_engine #(.IMEM_AW(8), .L1_SUPPORTED(1)) dut(.clk(clk),.rst_n(rst_n),.start_i(start),.stop_i(1'b0),.start_pc_i(8'b0),
    .l1_i(l1),.shifter_i(1'b0),.owner_i(owner),.open_drain_i(od),.time_i(now),.pins_i(sync2),.imem_addr_o(addr),.imem_data_i(data),.imem_valid_i(rst_n),
    .tx_valid_i(tx_valid),.tx_data_i(tx_data),.tx_pop_o(tx_pop),.rx_full_i(1'b0),.rx_push_o(rx_push),.rx_data_o(rx_data),
    .pins_o(pins),.oe_o(oe),.running_o(running),.done_o(done),.fault_o(fault),
    .event_valid_o(),.event_kind_o(),.event_data_o(),.event_time_o());

  for (genvar g=0; g<8; g=g+1) begin : pads
    assign bus[g]=oe[g] ? pins[g] : 1'bz;
    assign bus[g]=drive[8+g] ? drive[g] : 1'bz;
  end
  assign (pull1, pull0) bus=bias;

  always @(posedge clk) begin
    data <= mem[addr];
    if (!rst_n) begin
      now <= 0;
      sync1 <= bias;
      sync2 <= bias;
      tx_index <= 0;
    end else begin
      now <= now+1'b1;
      sync1 <= bus;
      sync2 <= sync1;
      if (tx_pop) tx_index <= tx_index+1;
    end
  end

  string program_file, tx_file, peer_file, trace_file;
  integer cycle, limit, trace, phase_ns, stimulus, next_cycle;
  task read_peer_change;
    integer fields;
    begin
      fields=$fscanf(stimulus,"%d %h",next_cycle,next_drive);
      if (fields!=2) begin
        if (!$feof(stimulus)) $fatal(1,"invalid peer stimulus");
        next_cycle=-1;
      end
    end
  endtask

  integer idle_tail_ns=0;
  reg [7:0] pre_sync, pre_rx;
  reg pre_pop, pre_push;
  reg [52:0] sample, previous;
  initial begin
    if (!$value$plusargs("PROGRAM=%s",program_file) || !$value$plusargs("TX=%s",tx_file)
        || !$value$plusargs("PEER=%s",peer_file) || !$value$plusargs("L1=%d",l1)
        || !$value$plusargs("PHASE_NS=%d",phase_ns)
        || !$value$plusargs("TRACE=%s",trace_file) || !$value$plusargs("LIMIT=%d",limit)
        || !$value$plusargs("OWNER=%d",owner) || !$value$plusargs("OD=%d",od)
        || !$value$plusargs("BIAS=%d",bias) || !$value$plusargs("TX_COUNT=%d",tx_count))
      $fatal(1,"missing firmware fixture arguments");
    if ($value$plusargs("IDLE_TAIL_NS=%d",idle_tail_ns)) begin
      if (idle_tail_ns<0 || idle_tail_ns%25!=0) $fatal(1,"invalid idle observation length");
    end
    if (phase_ns<1 || phase_ns>24) $fatal(1,"invalid stimulus phase");
    if (limit<=0) $fatal(1,"invalid stimulus length");
    stimulus=$fopen(peer_file,"r");
    if (!stimulus) $fatal(1,"cannot open peer stimulus");
    read_peer_change();
    $readmemh(program_file,mem);
    $readmemh(tx_file,tx);
    trace=$fopen(trace_file,"w");
    if (!trace) $fatal(1,"cannot open trace");
    $fdisplay(trace,"cycle,bus,pins,oe,pins_in,peer_low,tx_pop,rx_push,rx_data,fault,running,done");
    repeat (4) @(negedge clk);
    rst_n=1;
    start=1;
    for (cycle=0; cycle<limit; cycle=cycle+1) begin
      @(posedge clk);
      pre_sync=sync2;
      pre_pop=tx_pop;
      pre_push=rx_push;
      pre_rx=rx_push ? rx_data : 8'b0;
      #(phase_ns);
      if (cycle==next_cycle) begin
        drive=next_drive;
        read_peer_change();
      end
      #0.1;
      if ((^bus)===1'bx) $fatal(1,"pin contention at cycle %0d",cycle);
      sample={bus,pins,oe,pre_sync,peer_low,pre_pop,pre_push,pre_rx,fault,running,done};
      if (cycle==0 || sample!==previous)
        $fdisplay(trace,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
          cycle,bus,pins,oe,pre_sync,peer_low,pre_pop,pre_push,pre_rx,fault,running,done);
      previous=sample;
      if (!running) begin
        if (idle_tail_ns!=0) begin
          if (next_cycle!=-1 || oe!=0 || fault!=0 || !done)
            $fatal(1,"idle observation requires halted engine and exhausted peer stimulus");
          #(idle_tail_ns);
          // done is a one-clock pulse, so it must be low again here.
          if (bus!==sample[52:45] || running || oe!=0 || fault!=0 || done!==0)
            $fatal(1,"pins or engine changed during idle observation");
          // Keep the halt status that was sampled with the done pulse.
          $fdisplay(trace,"%0d,%0d,%0d,%0d,%0d,%0d,0,0,0,%0d,%0d,%0d",
            cycle+idle_tail_ns/25,bus,pins,oe,sync2,peer_low,fault,running,sample[0]);
        end
        $fclose(trace);
        $fclose(stimulus);
        $display("PASS tb_named_protocols cycles=%0d",cycle+1);
        $finish;
      end
      start=0;
    end
    $fatal(1,"firmware watchdog after %0d clocks",limit);
  end
endmodule
`default_nettype wire

// SPDX-License-Identifier: Apache-2.0
// 40 MHz fixture for the firmware pin monitors and cycle differential.
`timescale 1ns/1ps
`default_nettype none
module tb_firmware_protocols;
  reg clk=0;
  always #12.5 clk=~clk;
  reg rst_n=0, start=0;
  reg [7:0] owner=0, od=0, bias=0;
  tri [7:0] bus;
  reg peer_low=0;
  reg [7:0] sync1=0, sync2=0;
  reg [23:0] now=0;
  reg [31:0] mem[0:255], data=0;
  reg [7:0] tx[0:7];
  integer tx_count=0, tx_index=0;
  wire [7:0] addr, pins, oe, fault, rx_data;
  wire running, done, tx_pop, rx_push;
  wire tx_valid=(tx_index<tx_count);
  wire [7:0] tx_data=tx_valid ? tx[tx_index] : 8'b0;
  pl_engine #(.IMEM_AW(8)) dut(.clk(clk),.rst_n(rst_n),.start_i(start),.stop_i(1'b0),.start_pc_i(8'b0),
    .owner_i(owner),.open_drain_i(od),.time_i(now),.pins_i(sync2),.imem_addr_o(addr),.imem_data_i(data),.imem_valid_i(rst_n),
    .tx_valid_i(tx_valid),.tx_data_i(tx_data),.tx_pop_o(tx_pop),.rx_full_i(1'b0),.rx_push_o(rx_push),.rx_data_o(rx_data),
    .pins_o(pins),.oe_o(oe),.running_o(running),.done_o(done),.fault_o(fault),
    .event_valid_o(),.event_kind_o(),.event_data_o(),.event_time_o());

  for (genvar g=0; g<8; g=g+1) begin : pads
    assign bus[g]=oe[g] ? pins[g] : 1'bz;
  end
  assign (pull1, pull0) bus=bias;
  assign bus[0]=peer_low ? 1'b0 : 1'bz;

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

  // Respond to resolved DQ edges. Sample each write at 30 us. Only a
  // successful READ ROM command makes the slave return its first byte.
  // Shift peer transitions 1 ns after the master clock edge for determinism.
  integer presence_wait=0, presence_width=0, slave_byte=0, read_zero_ns=15000;
  reg [7:0] command;
  initial begin
    @(posedge start);
    if (presence_wait!=0) begin
      @(negedge bus[0]);
      @(posedge bus[0]);
      #(presence_wait+1) peer_low=1;
      #(presence_width) peer_low=0;
      for (integer bit_index=0; bit_index<8; bit_index=bit_index+1) begin
        @(negedge bus[0]);
        #30000 command[bit_index]=bus[0];
      end
      if (command===8'h33) begin
        for (integer bit_index=0; bit_index<8; bit_index=bit_index+1) begin
          @(negedge bus[0]);
          if (!slave_byte[bit_index]) begin
            #1 peer_low=1; // Overlap the master low and preserve one DQ pulse.
            #(read_zero_ns) peer_low=0; // 1 ns after a clock edge, as above.
          end
        end
      end
    end
  end

  string program_file, tx_file, trace_file;
  integer cycle, limit, trace, unused;
  reg [7:0] pre_sync, pre_rx;
  reg pre_pop, pre_push;
  reg [52:0] sample, previous;
  initial begin
    if (!$value$plusargs("PROGRAM=%s",program_file) || !$value$plusargs("TX=%s",tx_file)
        || !$value$plusargs("TRACE=%s",trace_file) || !$value$plusargs("LIMIT=%d",limit)
        || !$value$plusargs("OWNER=%d",owner) || !$value$plusargs("OD=%d",od)
        || !$value$plusargs("BIAS=%d",bias) || !$value$plusargs("TX_COUNT=%d",tx_count))
      $fatal(1,"missing firmware fixture arguments");
    unused=$value$plusargs("PRESENCE_WAIT=%d",presence_wait);
    unused=$value$plusargs("PRESENCE_WIDTH=%d",presence_width);
    unused=$value$plusargs("SLAVE_BYTE=%d",slave_byte);
    unused=$value$plusargs("READ_ZERO_NS=%d",read_zero_ns);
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
      #2;
      if ((^bus)===1'bx) $fatal(1,"pin contention at cycle %0d",cycle);
      sample={bus,pins,oe,pre_sync,peer_low,pre_pop,pre_push,pre_rx,fault,running,done};
      if (cycle==0 || sample!==previous)
        $fdisplay(trace,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
          cycle,bus,pins,oe,pre_sync,peer_low,pre_pop,pre_push,pre_rx,fault,running,done);
      previous=sample;
      if (!running) begin
        $fclose(trace);
        $display("PASS tb_firmware_protocols cycles=%0d",cycle+1);
        $finish;
      end
      @(negedge clk);
      start=0;
    end
    $fatal(1,"firmware watchdog after %0d clocks",limit);
  end
endmodule
`default_nettype wire

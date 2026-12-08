// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none
module tb_core #(parameter integer IMEM_AW=6);
  localparam integer DEPTH=1<<IMEM_AW, LAST=DEPTH-1;
  reg clk=0; always #5 clk=~clk;
  reg rst_n=0, start=0, stop=0;
  reg [IMEM_AW-1:0] start_pc=0;
  reg [7:0] owner=8'hff, od=0, pins_i=0;
  reg [23:0] time_i=0, time_seed=0;
  wire [IMEM_AW-1:0] addr;
  reg [31:0] data=0, mem[0:DEPTH-1];
  reg valid=0, loaded[0:DEPTH-1];
  reg tx_valid=0, rx_full=0;
  reg [7:0] tx_data=0;
  wire tx_pop, rx_push, running, done, event_valid;
  wire [7:0] rx_data, pins, oe, fault, event_data;
  wire [3:0] event_kind;
  wire [23:0] event_time;
  integer checks=0, cases=0, count=0, pops=0, pushes=0;
  reg [3:0] kinds[0:255];
  reg [7:0] values[0:255], enables[0:255], received[0:255];
  reg [23:0] stamps[0:255], start_time;
  integer i, guard, sample_value, sample_bit;
  pl_engine #(.IMEM_AW(IMEM_AW)) dut(
    .clk(clk),.rst_n(rst_n),.start_i(start),.stop_i(stop),.start_pc_i(start_pc),
    .owner_i(owner),.open_drain_i(od),.time_i(time_i),.pins_i(pins_i),
    .imem_addr_o(addr),.imem_data_i(data),.imem_valid_i(valid),
    .tx_valid_i(tx_valid),.tx_data_i(tx_data),.tx_pop_o(tx_pop),
    .rx_full_i(rx_full),.rx_push_o(rx_push),.rx_data_o(rx_data),
    .pins_o(pins),.oe_o(oe),.running_o(running),.done_o(done),.fault_o(fault),
    .event_valid_o(event_valid),.event_kind_o(event_kind),.event_data_o(event_data),.event_time_o(event_time));
  always @(posedge clk) begin
    if(!rst_n) time_i<=time_seed; else time_i<=time_i+1'b1;
    data<=mem[addr]; valid<=loaded[addr];
    if(rst_n) begin
      if(tx_pop) pops=pops+1;
      if(rx_push) begin received[pushes]=rx_data; pushes=pushes+1; end
    end
    #2;
    if(rst_n) begin
      if(event_valid) begin
        if(count>=256) $fatal(1,"test event buffer overflow");
        kinds[count]=event_kind; values[count]=event_data; enables[count]=oe; stamps[count]=event_time; count=count+1;
      end
    end
  end
  task step; begin @(posedge clk); #3; end endtask
  task check(input condition,input [8*120-1:0] label); begin
    checks=checks+1; if(condition!==1'b1) $fatal(1,"CORE: %0s (case %0d time %0d fault %0d)",label,cases,time_i,fault);
  end endtask
  task fresh(input [23:0] seed); begin
    @(negedge clk); rst_n=0; start=0; stop=0; start_pc=0; owner=8'hff; od=0; pins_i=0;
    tx_valid=0; rx_full=0; tx_data=0; time_seed=seed;
    for(i=0;i<DEPTH;i=i+1) begin mem[i]=32'hxxxxxxxx; loaded[i]=0; end
    repeat(3) step(); @(negedge clk); rst_n=1; count=0; pops=0; pushes=0; cases=cases+1;
    check(oe===0 && !running,"reset releases all pins and stops engine");
  end endtask
  task put(input integer index,input [31:0] word); begin mem[index]=word; loaded[index]=1; end endtask
  task launch; begin
    @(negedge clk); start=1; start_time=time_i; step(); @(negedge clk); start=0;
  end endtask
  task finish_run(input [7:0] expected); begin
    guard=0; while(running && guard<4000) begin step(); guard=guard+1; end
    check(!running,"bounded test program terminated"); check(fault===expected,"expected fault code"); check(oe===0,"termination releases output enables");
  end endtask
  task stop_run; begin @(negedge clk); stop=1; step(); @(negedge clk); stop=0; end endtask
  initial begin
    fresh(0); launch(); finish_run(2);
    fresh(0); put(0,32'hf0000001); launch(); finish_run(1);
    fresh(0); start_pc=LAST; put(LAST,32'hf0000000); launch(); finish_run(2);
    fresh(0); put(0,32'h50000000|LAST); launch(); finish_run(2);
    fresh(0); owner=1; put(0,32'h10020202); launch(); finish_run(3);
    fresh(0); put(0,32'h60000000); launch(); finish_run(1);
    fresh(0); put(0,32'h70000000); launch(); finish_run(1);
    fresh(0); put(0,32'h90000000); launch(); finish_run(1);
    fresh(0); put(0,32'hb0000000); launch(); finish_run(1);
    fresh(0); put(0,32'hd0000000); launch(); finish_run(1);

    fresh(0); put(0,32'h10010001); put(1,32'h60000004); put(2,32'h10010101); put(3,0);
    launch(); finish_run(0); check(count==3,"two output updates and HALT");
    check(stamps[0]==start_time+2,"first EXEC occurs two clocks after START");
    check(stamps[1]-stamps[0]==8,"DELAY4 includes exact wait and subsequent fetch");

    fresh(0); od=1; put(0,32'h10010101); put(1,32'h10010001); put(2,0);
    launch(); finish_run(0); check(values[0]==0 && enables[0]==0,"open drain high is release, not driven high");
    check(values[1]==0 && enables[1]==1,"open drain low actively drives zero");

    fresh(0); put(0,32'h20000005); put(1,32'h21000003); put(2,32'h30000000); put(3,32'h51000002); put(4,0);
    launch(); finish_run(0); check(count==4,"LOOP X=3 executes exactly three times");
    check(values[0][0] && !values[1][0] && values[2][0],"OUT is LSB-first and shifts OSR");
    fresh(0); pins_i=8'ha6; put(0,32'he0000000); put(1,32'h200000ff); put(2,32'h30000000); put(3,32'h80000000); put(4,0);
    launch(); finish_run(0); check(pushes==1 && received[0]==8'ha6,"OSR output does not corrupt independent ISR");
    fresh(0); pins_i=1; put(0,32'h40000000); put(1,32'h80000000); put(2,32'h80000000); put(3,0);
    launch(); finish_run(0); check(pushes==2 && received[0]==8'h80 && received[1]==0,"IN LSB-first and PUSH clears ISR");
    fresh(0); pins_i=1; put(0,32'h48000000); put(1,32'h80000000); put(2,0);
    launch(); finish_run(0); check(received[0]==1,"IN MSB-first appends bit at LSB");

    fresh(0); put(0,32'h74000004); put(1,0); launch();
    repeat(5) step(); @(negedge clk); pins_i=1; finish_run(0);
    check(kinds[0]==2 && stamps[0]==start_time+6,"WAIT match wins at exact timeout");
    fresh(0); pins_i=1; put(0,32'h78000004); put(1,0); launch(); finish_run(4);
    check(stamps[0]==start_time+6,"edge WAIT ignores already-high prehistory");
    fresh(0); put(0,32'h78000004); put(1,0); launch(); repeat(3) step(); @(negedge clk); pins_i=1; finish_run(0);
    check(kinds[0]==2 && stamps[0]==start_time+4,"rising edge observed after arming");
    fresh(0); pins_i=1; put(0,32'h7c000004); put(1,0); launch(); repeat(3) step(); @(negedge clk); pins_i=0; finish_run(0);
    check(kinds[0]==2 && stamps[0]==start_time+4,"falling edge observed after arming");
    fresh(0); put(0,32'h70000001); put(1,0); launch(); finish_run(0);
    check(stamps[0]==start_time+2,"level WAIT may complete on EXEC");

    fresh(0); put(0,32'h90000004); put(1,32'h30000000); put(2,0); launch();
    repeat(5) step(); @(negedge clk); tx_valid=1; tx_data=8'h01; finish_run(0);
    check(pops==1 && kinds[0]==4 && stamps[0]==start_time+6,"PULL arrival wins at timeout and consumes once");
    check(values[1][0],"PULL loads OSR");
    fresh(0); put(0,32'h90000001); launch(); finish_run(6);
    fresh(0); rx_full=1; put(0,32'h80000000); launch(); finish_run(5); check(pushes==0,"full RX never accepts a push");

    fresh(0); put(0,32'ha0000000); put(1,32'hc0010101); put(2,32'hd000000a); put(3,0);
    launch(); finish_run(0); check(kinds[0]==1 && stamps[0]==start_time+12,"STAGE waits for exact COMMIT deadline");
    fresh(24'hfffff8); put(0,32'ha0000000); put(1,32'hc0010101); put(2,32'hd0000010); put(3,0);
    launch(); finish_run(0); check(stamps[0]==((start_time+18)&24'hffffff),"COMMIT crosses counter wrap");
    fresh(0); put(0,32'ha0000000); put(1,32'hc0010101); put(2,32'hd0000004); put(3,0);
    launch(); finish_run(0); check(stamps[0]==start_time+6,"COMMIT exactly due at EXEC succeeds");
    fresh(0); put(0,32'ha0000000); put(1,32'hc0010101); put(2,32'hd0000003); launch(); finish_run(7);
    check(count==1 && kinds[0]==15,"late COMMIT never emits staged output");
    fresh(0); put(0,32'hd0000020); launch(); finish_run(8);
    fresh(0); put(0,32'hc0010101); put(1,32'hc0010001); launch(); finish_run(9);
    fresh(0); put(0,32'hc0010101); put(1,32'hd0000064); launch(); repeat(8) step(); stop_run(); repeat(110) step();
    check(!running && oe==0 && count==0,"STOP cancels a pending deadline without stale event");
    fresh(0); put(0,32'hc0010101); put(1,32'hd0000064); launch(); repeat(8) step();
    @(negedge clk); rst_n=0; repeat(3) step(); @(negedge clk); rst_n=1; repeat(110) step();
    check(!running && oe==0 && count==0,"reset cancels pending commit");
    fresh(0); put(0,32'h607fffff); launch(); repeat(8) step(); check(running && fault==0,"maximum legal interval accepted");
    @(negedge clk); start=1; step(); @(negedge clk); start=0; finish_run(10);
    fresh(0); put(0,32'ha0000000); put(1,32'hb0000008); put(2,32'h10010101); put(3,0);
    launch(); finish_run(0); check(stamps[0]==start_time+12,"WAIT_AT resumes with documented fetch cost");

    fresh(0); put(0,32'h23000002);put(1,32'h20000025);put(2,32'h21000003);
    put(3,32'h30000000);put(4,32'h51000003);put(5,32'h56000002);put(6,0);
    launch();finish_run(0);check(count==7,"independent Y outer and X inner loops produce six outputs");
    check(values[0][0] && !values[1][0] && values[2][0] && !values[3][0] && !values[4][0] && values[5][0],"nested loops preserve shifter across groups");
    fresh(0);put(0,32'h10010001);put(1,32'h60000001);put(2,32'h10010101);put(3,0);
    launch();finish_run(0);check(stamps[1]-stamps[0]==5,"DELAY1 completes after exactly one wait edge");
    fresh(0);put(0,32'hc0010101);put(1,32'hd0000014);launch();repeat(19)step();
    @(negedge clk);stop=1;step();@(negedge clk);stop=0;
    check(!running && oe==0 && count==0,"STOP wins on the exact scheduled commit edge");
    fresh(0);put(0,32'hc0010101);put(1,32'hd0000014);launch();repeat(19)step();
    @(negedge clk);rst_n=0;step();check(!running && oe==0 && count==0,"reset wins on exact scheduled commit edge");

    // A non-retiring last word faults before any instruction side effect.
    fresh(0);start_pc=LAST;put(LAST,32'h10010101);launch();finish_run(2);
    check(count==1 && kinds[0]==15 && pins==0,"last-slot PINS has no output effect");
    fresh(0);start_pc=LAST;put(LAST,32'h30000000);launch();finish_run(2);
    check(count==1 && kinds[0]==15,"last-slot OUT has no output event");
    fresh(0);start_pc=LAST;put(LAST,32'h80000000);launch();finish_run(2);check(pushes==0,"last-slot PUSH cannot consume RX capacity");
    fresh(0);start_pc=LAST;tx_valid=1;tx_data=8'hff;put(LAST,32'h90000008);launch();finish_run(2);check(pops==0,"last-slot PULL cannot consume TX data");
    fresh(0);start_pc=LAST;put(LAST,32'h70000008);launch();finish_run(2);check(count==1 && kinds[0]==15,"last-slot matched WAIT cannot emit success");
    fresh(0);start_pc=LAST;put(LAST,32'h74000008);launch();finish_run(2);check(stamps[0]==start_time+2,"last-slot unmatched WAIT does not arm");
    fresh(0);start_pc=LAST;put(LAST,32'hc0010101);launch();finish_run(2);
    fresh(0);start_pc=LAST-2;put(LAST-2,32'hc0010101);put(LAST-1,32'hf0000000);put(LAST,32'hd0000020);launch();finish_run(2);
    check(count==1 && kinds[0]==15 && oe==0,"last-slot COMMIT cannot arm staged action");
    fresh(0);start_pc=LAST;put(LAST,32'h60000008);launch();finish_run(2);check(stamps[0]==start_time+2,"last-slot DELAY does not arm");
    fresh(0);start_pc=LAST;put(LAST,32'h51000000);launch();finish_run(2);
    fresh(0);start_pc=LAST;put(LAST,32'h50000000);put(0,0);launch();finish_run(0);check(stamps[0]==start_time+4,"taken last-slot JMP is legal");
    fresh(0);start_pc=LAST;put(LAST,0);launch();finish_run(0);check(stamps[0]==start_time+2,"last-slot HALT is legal");
    for(sample_value=0;sample_value<256;sample_value=sample_value+1)begin
      fresh(0);put(0,32'h22000000|sample_value);put(1,32'hf200005a);put(2,32'hf1000000);
      put(3,32'h21000008);put(4,32'h30000000);put(5,32'h51000004);put(6,32'h80000000);put(7,0);
      launch();finish_run(0);
      check(pushes==1 && received[0]==(sample_value^8'h5a),"XOR transforms every input byte while preserving ISR for PUSH");
      check(count==10,"MOV-driven output contains eight bits, PUSH and HALT");
      for(sample_bit=0;sample_bit<8;sample_bit=sample_bit+1)
        check(values[sample_bit][0]==(((sample_value^8'h5a)>>sample_bit)&1),"MOV transfers every transformed ISR bit to OSR without destructive read");
    end
    fresh(0);put(0,32'hf1000001);launch();finish_run(1);
    fresh(0);put(0,32'hf2000100);launch();finish_run(1);
    fresh(0);put(0,32'hf3000000);launch();finish_run(1);
    fresh(0);start_pc=LAST;put(LAST,32'hf1000000);launch();finish_run(2);
    fresh(0);start_pc=LAST;put(LAST,32'hf2000001);launch();finish_run(2);
    $display("PASS tb_core cases=%0d checks=%0d",cases,checks); $finish;
  end
  initial begin #2000000; $fatal(1,"core test watchdog"); end
endmodule
`default_nettype wire

// SPDX-License-Identifier: Apache-2.0
// Independent serial peer/decoder: no assembler or interpreter in the oracle.
`timescale 1ns/1ps
`default_nettype none
module tb_uart_service;
  localparam integer BIT_TICKS=347;
  localparam real BIT_NS=BIT_TICKS*25.0;
  reg clk=0; always #12.5 clk=~clk;
  reg rst_n=0,start=0,stop=0,request_pin=1;
  reg [23:0] now=0;
  reg [7:0] sync1=8'hff,sync2=8'hff;
  wire [7:0] addr,pins,oe,fault,rx_data;
  wire tx_pop,rx_push,running,done;
  tri [7:0] bus;
  reg [31:0] memory[0:255],data=0;
  reg valid=0;
  integer checks=0,exchanges=0,j,k;
  integer tx_requests=0,rx_requests=0;
  reg check_edges=0,last_reply=1,expect_idle=0;
  realtime reply_origin=0;
  pl_engine #(.IMEM_AW(8)) dut(
    .clk(clk),.rst_n(rst_n),.start_i(start),.stop_i(stop),.start_pc_i(8'd0),
    .owner_i(8'h02),.open_drain_i(8'h00),.time_i(now),.pins_i(sync2),
    .imem_addr_o(addr),.imem_data_i(data),.imem_valid_i(valid),
    .tx_valid_i(1'b0),.tx_data_i(8'h00),.tx_pop_o(tx_pop),
    .rx_full_i(1'b1),.rx_push_o(rx_push),.rx_data_o(rx_data),
    .pins_o(pins),.oe_o(oe),.running_o(running),.done_o(done),.fault_o(fault),
    .event_valid_o(),.event_kind_o(),.event_data_o(),.event_time_o());
  assign bus[0]=request_pin;
  genvar g;generate for(g=0;g<8;g=g+1)begin: resolved_pins
    assign bus[g]=oe[g]?pins[g]:1'bz;
    pullup(bus[g]);
  end endgenerate
  always @(posedge clk)begin
    if(!rst_n)begin now<=0;sync1<=8'hff;sync2<=8'hff;end
    else begin now<=now+1'b1;sync1<=bus;sync2<=sync1;end
    data<=memory[addr];valid<=rst_n;
    if(rst_n && tx_pop)tx_requests<=tx_requests+1;
    if(rst_n && rx_push)rx_requests<=rx_requests+1;
    if(rst_n && (^bus===1'bx))$fatal(1,"SERVICE: digital bus contention");
    if(rst_n && expect_idle && bus[1]!==1'b1)$fatal(1,"SERVICE: unsolicited response during idle");
  end
  task step;begin @(posedge clk);#1;end endtask
  task check(input condition,input [8*120-1:0] message);begin
    checks=checks+1;
    if(condition!==1'b1)$fatal(1,"SERVICE: %0s exchange=%0d time=%0d fault=%0d",message,exchanges,now,fault);
  end endtask
  task launch;begin @(negedge clk);start=1;step();@(negedge clk);start=0;end endtask
  task drive_request(input [7:0] value,input integer phase_ns);integer b;begin
    repeat(24)step();#(phase_ns);request_pin=0;#(BIT_NS);
    for(b=0;b<8;b=b+1)begin request_pin=value[b];#(BIT_NS);end
    request_pin=1;#(BIT_NS);
  end endtask
  task decode_reply(input [7:0] expected);reg [7:0] decoded;integer b;begin
    @(negedge bus[1]);reply_origin=$realtime;last_reply=0;check_edges=1;
    #(BIT_NS/2.0);check(bus[1]===0,"reply start midpoint is low");
    for(b=0;b<8;b=b+1)begin #(BIT_NS);decoded[b]=bus[1];end
    #(BIT_NS);check(bus[1]===1,"reply stop midpoint is high");
    check(decoded===expected,"independent decoder observes echoed request");
    #(BIT_NS/2.0);check_edges=0;
  end endtask
  always @(bus[1])if(check_edges && bus[1]!==last_reply)begin
    check(($rtoi($realtime-reply_origin)%(BIT_TICKS*25))==0,"reply transitions lie on configured bit boundaries");
    last_reply=bus[1];
  end
  task exchange(input [7:0] value,input integer phase_ns);begin
    exchanges=exchanges+1;
    fork drive_request(value,phase_ns);decode_reply(value);join
    // The decoder has observed a complete stop interval. No new request until
    // at least 100 core clocks later; the sender adds another 24 idle clocks.
    expect_idle=1;repeat(100)step();expect_idle=0;
    check(running && !done && fault==0,"service remains active between exchanges");
    check(oe==2 && bus[1]===1,"service keeps only its idle response pin driven");
    check(tx_requests==0 && rx_requests==0,"no host payload or result FIFO operation");
  end endtask
  initial begin
    $readmemh("programs/uart_echo_service.hex",memory);
    repeat(4)step();@(negedge clk);rst_n=1;launch();
    // Exceed the finite wait used by the single-request demos. This remains a
    // finite observation, not a proof of progress over an infinite idle period.
    expect_idle=1;repeat(400100)step();expect_idle=0;
    check(running && fault==0 && tx_requests==0 && rx_requests==0,"idle service outlasts a single-request timeout");
    // A single START services all byte values with no reset, restart, FIFO
    // supply, FIFO drain, or management traffic between requests.
    for(j=0;j<256;j=j+1)exchange(j,j%25);
    @(negedge clk);stop=1;step();
    check(!running && oe==0 && fault==0,"explicit STOP cancels continuous service safely");
    @(negedge clk);stop=0;rst_n=0;step();
    check(!running && oe==0,"reset leaves output released");
    @(negedge clk);rst_n=1;launch();repeat(40)step();exchange(8'ha5,7);exchange(8'h5a,19);
    @(negedge clk);rst_n=0;step();check(!running && oe==0,"reset stops the restarted service");
    $display("PASS tb_uart_service exchanges=%0d checks=%0d",exchanges,checks);$finish;
  end
  initial begin #100000000;$fatal(1,"SERVICE: missing response or watchdog expired");end
endmodule
`default_nettype wire

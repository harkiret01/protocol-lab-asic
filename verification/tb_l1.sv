// SPDX-License-Identifier: Apache-2.0
// Exercise response authorization with a one-edge synchronous store.
`timescale 1ns/1ps
`default_nettype none
module tb_l1;
    reg clk=0;
    always #5 clk=~clk;
    reg rst_n=0, start=0, stop=0, l1_config=1;
    reg [31:0] mem[0:63], data=0;
    wire [5:0] addr, pc;
    wire tx_pop, rx_push, running, done;
    wire [7:0] fault, pins, oe;

    pl_engine #(.L1_SUPPORTED(1)) dut (
        .clk(clk), .rst_n(rst_n), .start_i(start), .stop_i(stop),
        .start_pc_i(6'd0), .owner_i(8'd1), .open_drain_i(8'd0), .l1_i(l1_config),
        .time_i(24'd0), .pins_i(8'd0),
        .imem_addr_o(addr), .pc_o(pc), .imem_data_i(data), .imem_valid_i(1'b1),
        .tx_valid_i(1'b1), .tx_data_i(8'd42), .tx_pop_o(tx_pop),
        .rx_full_i(1'b0), .rx_push_o(rx_push), .pins_o(pins), .oe_o(oe),
        .running_o(running), .done_o(done), .fault_o(fault)
    );
    always @(posedge clk) data <= mem[addr];

    task tick;
        begin @(posedge clk); #1; end
    endtask

    task boot;
        begin
            rst_n=0; start=0; stop=0; l1_config=1; tick;
            rst_n=1; start=1; tick;
            start=0; tick; // Architectural FETCH.
            if (addr !== 6'd1 || pc !== 6'd0 || !dut.read_eligible)
                $fatal(1, "initial fetch did not authorize PC 0");
        end
    endtask

    task mismatched_tag;
        input [31:0] fifo_word;
        begin
            mem[0]=32'h10010101; mem[1]=fifo_word; mem[2]=0;
            boot;
            tick;
            if (addr !== 6'd2 || pc !== 6'd1 || oe !== 8'd1 ||
                {tx_pop,rx_push} !== ((fifo_word[31:28] == 9) ? 2'b10 : 2'b01))
                $fatal(1, "matching speculative response did not commit at full rate");
            force dut.read_tag=6'd0;
            #1;
            if (tx_pop !== 1'b0 || rx_push !== 1'b0)
                $fatal(1, "L1 tag mismatch leaked a FIFO acceptance pulse");
            tick;
            release dut.read_tag;
            if (fault !== 8'd2 || running !== 1'b0 || oe !== 8'd0 || dut.read_eligible)
                $fatal(1, "L1 tag mismatch did not fault and clear");
        end
    endtask

    initial begin
        mismatched_tag(32'h90000005);
        mismatched_tag(32'h80000000);

        mem[0]=32'h50000002; mem[1]=32'h80000000; mem[2]=0;
        boot;
        tick;
        if (pc !== 6'd2 || addr !== 6'd2 || dut.read_eligible || rx_push)
            $fatal(1, "taken JMP retained the speculative response");
        tick;
        if (!running || !dut.read_eligible || fault || done)
            $fatal(1, "taken JMP skipped the redirect fetch");
        tick;
        if (!done || fault || dut.read_eligible || running)
            $fatal(1, "HALT did not discard its sequential response");

        mem[0]=32'h10010101; mem[1]=32'h80000000; mem[2]=0;
        boot;
        l1_config=0;  // An external config change cannot alter a running lane.
        tick;
        if (!rx_push || pc !== 6'd1) $fatal(1, "mode was not latched on START");
        start=1; #1;
        if (rx_push) $fatal(1, "repeated START accepted a speculative PUSH");
        tick;
        if (running || dut.read_eligible || fault !== 8'd10 || oe)
            $fatal(1, "repeated START did not clear the response and OE");

        boot;
        tick;
        stop=1; start=1; #1;
        if (rx_push) $fatal(1, "STOP accepted a speculative PUSH");
        tick;
        if (running || dut.read_eligible || fault || oe)
            $fatal(1, "STOP did not take priority and clear the response");

        boot;
        tick;
        rst_n=0; #1;
        if (rx_push) $fatal(1, "reset accepted a speculative PUSH");
        tick;
        if (running || dut.read_eligible || dut.l1 || fault || oe)
            $fatal(1, "reset did not clear the response, mode and OE");
        $display("PASS tb_l1");
        $finish;
    end
endmodule
`default_nettype wire

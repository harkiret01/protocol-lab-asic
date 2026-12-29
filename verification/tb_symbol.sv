// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
`default_nettype none
module tb_symbol;
    reg clk = 0;
    always #5 clk = ~clk;
    reg rst_n = 0, start = 0;
    wire [5:0] addr;
    reg [31:0] mem [0:7];
    reg [31:0] data;
    reg valid;
    wire [7:0] pins, oe, fault;
    wire running, done;
    pl_engine #(.IMEM_AW(6), .L1_SUPPORTED(1), .SHIFTER_SUPPORTED(1)) dut (
        .clk(clk), .rst_n(rst_n), .start_i(start), .stop_i(1'b0), .start_pc_i(6'd0),
        .owner_i(8'd3), .open_drain_i(8'd0), .l1_i(1'b1), .shifter_i(1'b1),
        .time_i(24'd0), .pins_i(8'd0), .imem_addr_o(addr),
        .imem_data_i(data), .imem_valid_i(valid),
        .tx_valid_i(1'b0), .tx_data_i(8'd0), .rx_full_i(1'b0),
        .pins_o(pins), .oe_o(oe), .fault_o(fault), .running_o(running), .done_o(done)
    );
    always @(posedge clk) begin
        data <= mem[addr[2:0]];
        valid <= addr < 8;
    end

    task tick;
        begin @(posedge clk); #1; end
    endtask

    task begin_run;
        begin
            start = 1;
            tick;
            start = 0;
        end
    endtask

    integer index;
    initial begin
        mem[0] = 32'hf3030103;
        mem[1] = 32'hf4030203;
        mem[2] = 32'hf7000001;
        mem[3] = 32'hf8000011;
        mem[4] = 32'h44444444;
        mem[5] = 32'hfffffffc;
        mem[6] = 32'h10030303;
        mem[7] = 0;
        tick;
        rst_n = 1;
        begin_run;
        repeat (6) begin
            tick;
            if (oe !== 0) $fatal(1, "symbol drove before EXEC+2");
        end
        for (index = 0; index < 17; index = index + 1) begin
            tick;
            if (oe !== 3 || pins !== (index % 2 == 0 ? 8'd1 : 8'd2))
                $fatal(1, "divide-by-one spacing/order at symbol %0d", index);
        end
        repeat (2) begin
            tick;
            if (pins !== 1 || oe !== 3) $fatal(1, "final hold or resume fetch");
        end
        tick;
        if (pins !== 3 || oe !== 3) $fatal(1, "partial-word resume PC");
        tick;
        if (!done || oe !== 0 || fault !== 0) $fatal(1, "terminal release");

        mem[0] = 32'hf3040404;
        begin_run;
        repeat (2) tick;
        if (running || fault !== 3 || oe !== 0) $fatal(1, "symbol ownership fault");
        $display("PASS tb_symbol");
        $finish;
    end
endmodule
`default_nettype wire

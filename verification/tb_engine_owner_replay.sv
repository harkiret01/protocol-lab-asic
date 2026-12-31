// SPDX-License-Identifier: Apache-2.0
// Replay the stale-latched-owner scenario through actual SPI and the real store.
module tb_engine_owner_replay;
    reg clk = 0;
    always #5 clk = ~clk;
    reg rst_n = 0;
    reg cs_n = 1, sclk = 0, mosi = 0;
    wire [7:0] uo, pad_oe;
    tt_um_harkiret_protocol_lab dut(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in({5'b0,mosi,sclk,cs_n}),
        .uo_out(uo), .uio_in(8'b0), .uio_out(), .uio_oe(pad_oe)
    );

    always @(negedge clk) begin
        if (rst_n && (dut.pin_enables[0] & dut.pin_enables[1]) != 0)
            $fatal(1, "unexpected pad contention in the replay");
    end

    task frame(input [63:0] command, input [7:0] expected);
        integer i;
        begin
            cs_n = 0;
            repeat (8) @(negedge clk);
            for (i = 63; i >= 0; i = i - 1) begin
                mosi = command[i];
                repeat (8) @(negedge clk);
                sclk = 1;
                repeat (8) @(negedge clk);
                sclk = 0;
            end
            repeat (8) @(negedge clk);
            cs_n = 1;
            repeat (8) @(negedge clk);
            if (dut.response[55:48] !== expected)
                $fatal(1, "command %h rejected: %h", command, dut.response);
        end
    endtask

    initial begin
        repeat (5) @(negedge clk);
        rst_n = 1;
        repeat (8) @(negedge clk);
        frame(64'h0300_0000_00000001, 8'h00); // Lane 0 configures pin 0.
        frame(64'h0100_0000_10010101, 8'h00); // PINS pin 0 high and enabled.
        frame(64'h0100_0001_607fffff, 8'h00); // Long delay keeps lane 0 running.
        frame(64'h0400_0000_00000000, 8'h00);
        if (!dut.running[0] || pad_oe !== 8'h01) $fatal(1, "lane 0 did not start");
        // The running lane rejects the change. The idle peer also cannot claim
        // the pin while lane 0's configured mask reserves it.
        frame(64'h0300_0000_00000000, 8'h01);
        frame(64'h0301_0000_00000001, 8'h04);
        frame(64'h0500_0000_00000000, 8'h00);
        if (dut.running[0] || pad_oe !== 8'h00) $fatal(1, "lane 0 did not stop");
        frame(64'h0300_0000_00000000, 8'h00);
        frame(64'h0301_0000_00000001, 8'h00);
        frame(64'h0101_0000_10010001, 8'h00); // PINS pin 0 low and enabled.
        frame(64'h0101_0001_607fffff, 8'h00);
        frame(64'h0401_0000_00000000, 8'h00);
        if (dut.owners[0] !== 8'h00 || dut.owners[1] !== 8'h01 ||
            dut.lanes[0].present.engine.owner !== 8'h01 ||
            dut.lanes[1].present.engine.owner !== 8'h01 ||
            dut.running !== 2'b10 || pad_oe !== 8'h01)
            $fatal(1, "expected stale owner in the stopped lane and active owner in lane 1");
        $display("REPRODUCED stale overlap: configured=00/01 latched=01/01 running=10 OE=00/01");
        $finish;
    end
endmodule

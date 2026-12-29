// SPDX-License-Identifier: Apache-2.0
// Passive observers for the existing self-checking RTL suites.
`timescale 1ns/1ps
`default_nettype none

module sigrok_observer #(parameter SERVICE=0)(
    input wire [31:0] id,
    input wire [7:0] bus
);
    string path;
    integer fd, previous_id=0;
    reg [7:0] previous_bus;
    function automatic bit wanted(input integer index);
        if (SERVICE)
            return index==151;
        case (index)
            151,282,311,319,327,335,339,343,344,348,500,756,1012: return 1;
            default: return 0;
        endcase
    endfunction

    initial begin
        if (!$value$plusargs("TRACE=%s",path))
            $fatal(1,"TRACE is required");
        fd=$fopen(path,"w");
        if (!fd) $fatal(1,"cannot open capture");
    end

    always @(id or bus) begin
        // Resolve pull strengths and all same-time bench assignments.
        #0.001;
        if (id != previous_id && wanted(previous_id))
            $fdisplay(fd,"E,%0d,%0.3f,%0d",previous_id,$realtime,previous_bus);
        if (wanted(id) && (id != previous_id || bus !== previous_bus)) begin
            if ((^bus)===1'bx) $fatal(1,"unresolved wire in capture");
            $fdisplay(fd,"S,%0d,%0.3f,%0d",id,$realtime,bus);
        end
        previous_id=id;
        previous_bus=bus;
    end
endmodule

module tb_sigrok_legacy;
    tb_protocols fixture();
    sigrok_observer trace(fixture.cases,fixture.bus);
endmodule

module tb_sigrok_service;
    tb_uart_service fixture();
    sigrok_observer #(.SERVICE(1)) trace(fixture.exchanges,fixture.bus);
endmodule
`default_nettype wire

// SPDX-License-Identifier: Apache-2.0
// Inserted before endmodule in a build-only copy of pl_engine.v.
reg proof_past_valid = 1'b0;
reg proof_fetch_authorized;
reg [IMEM_AW-1:0] proof_previous_addr;

wire proof_accepted_start = rst_n && !stop_i && start_i && !running_o;
wire proof_cover_fetch = proof_past_valid && proof_fetch_authorized &&
    imem_addr_o != proof_previous_addr;

always @* begin
    if (!proof_past_valid) assume (!rst_n);
    if (proof_past_valid)
        assert (imem_addr_o == proof_previous_addr || proof_fetch_authorized);
end

always @(posedge clk) begin
    proof_past_valid <= 1'b1;
    proof_previous_addr <= imem_addr_o;
    proof_fetch_authorized <= running_o || proof_accepted_start;
end

// SPDX-License-Identifier: Apache-2.0
// Inserted inside the engine by formal_control.py to observe registered state.
reg l1_past_valid = 1'b0;
always @(posedge clk) begin
    l1_past_valid <= 1'b1;
    if (!l1_past_valid) assume(!rst_n);

    // Only PC, mode and phase are on the active engine's request path.
    // All decode, pin, FIFO and timing inputs are unrestricted.
    if (l1 && state == EXEC && pc != {IMEM_AW{1'b1}})
        assert(imem_addr_o == pc + {{(IMEM_AW-1){1'b0}},1'b1});
    else
        assert(imem_addr_o == pc);

    if (l1_past_valid) begin
        if (state != EXEC) assert(!read_eligible);
        if (l1 && state == EXEC) begin
            assert(read_eligible);
            assert(read_tag == pc);
        end
        if (l1 && (!read_eligible || read_tag != pc)) begin
            assert(!exec_accept);
            assert(!rx_push_o);
            if (state != WAITING_TX) assert(!tx_pop_o);
        end

        // Eligible tags always come from the request sampled on the prior edge.
        if (read_eligible) assert(read_tag == $past(imem_addr_o));
        if (!$past(rst_n) || $past(stop_i) || $past(start_i))
            assert(!read_eligible);
        else if ($past(l1 && state == EXEC)) begin
            if ($past(!exec_accept || opcode == 4'h0 || opcode == 4'h6 ||
                      opcode == 4'h7 || opcode == 4'h9 || opcode == 4'hb ||
                      opcode == 4'hd || (opcode == 4'h5 && branch_taken))) begin
                assert(!read_eligible);
                assert(state != EXEC);
            end
            if ($past(exec_accept && opcode == 4'h5 && branch_taken))
                assert(state == FETCH);
        end
    end
end

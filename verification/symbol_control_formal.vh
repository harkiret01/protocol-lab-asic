// SPDX-License-Identifier: Apache-2.0
// Inserted inside the engine by formal_control.py.
reg symbol_past_valid = 1'b0;
wire [11:0] symbols_unfetched = stream_remaining > {8'b0,stream_left} ?
                               stream_remaining - {8'b0,stream_left} : 12'd0;
wire [8:0] words_unfetched = {1'b0,symbols_unfetched[11:4]} +
                            {8'b0,|symbols_unfetched[3:0]};
wire [8:0] words_to_resume = {1'b0,stream_resume} - {1'b0,stream_addr};

always @(posedge clk) begin
    symbol_past_valid <= 1'b1;
    if (!symbol_past_valid) assume(!rst_n);
    if (symbol_past_valid) begin
        assert((oe_o & ~owner) == 0);
        if (staged_valid) assert((staged_mask & ~owner) == 0);
        // An armed staged commit cannot outlive the stage that authorized it.
        if (state == SCHEDULED && scheduled_commit) assert(staged_valid);
        assert((symbol_states[0][23:16] & ~owner) == 0);
        assert((symbol_states[1][23:16] & ~owner) == 0);
        assert((symbol_states[2][23:16] & ~owner) == 0);
        assert((symbol_states[3][23:16] & ~owner) == 0);
        assert(symbol_period != 0);

        if (state == STREAM) begin
            assert(shifter && !read_eligible);
            assert(imem_addr_o == stream_addr);
            assert(stream_wait != 0);
            assert(stream_addr <= stream_resume);
            // Each promotion consumes exactly one of the consecutive data words.
            // This ties remaining symbol work to the bounded address interval.
            assert(words_to_resume == words_unfetched);
            if (stream_first) begin
                assert(stream_left == 0 && stream_remaining != 0 && stream_wait == 1);
                assert(!stream_buffered);
            end else if (stream_addr != stream_resume && !stream_buffered) begin
                assert(stream_left >= 14);
                if (!stream_read_ready) assert(stream_left == 15);
            end
            if (!stream_first && stream_remaining != 0 && stream_left == 0)
                assert(stream_buffered);
        end

        if ($past(state != STREAM) && state == STREAM) begin
            assert(stream_addr == $past(pc) + 1'b1);
            assert(words_to_resume == $past(stream_words));
            assert(stream_remaining == $past(imem_data_i[11:0]));
        end
        if ($past(state == STREAM && rst_n && !start_i && !stop_i)) begin
            if ($past(stream_wait > 1)) begin
                assert(stream_wait == $past(stream_wait) - 1'b1);
                assert(state == STREAM);
            end else if ($past(stream_remaining == 0)) begin
                assert(state == FETCH && pc == $past(stream_resume));
            end else if ($past(stream_word_ready)) begin
                if ($past(stream_word_valid)) begin
                    assert(state == STREAM);
                    assert(stream_remaining == $past(stream_remaining) - 1'b1);
                end else begin
                    assert(state == IDLE && fault_o == 2 && oe_o == 0);
                end
            end else begin
                // The first SRAM request is the only cycle with no ready word
                // when the divider is due. Its response must be ready next.
                assert($past(stream_first && !stream_read_ready));
                assert(state == STREAM && stream_read_ready);
            end
        end
        if ($past(!rst_n || stop_i || (state == STREAM && start_i)))
            assert(state == IDLE && oe_o == 0);
    end
end

// SPDX-License-Identifier: Apache-2.0
`default_nettype none
module pl_receiver (
    input wire clk, rst_n, clear_i, arm_i, active_i,
    input wire [7:0] rise_i, fall_i,
    input wire config_i,
    input wire [2:0] select_i,
    input wire [31:0] data_i,
    output wire ready_o,
    output wire [7:0] mask_o,
    output reg done_o, write_o,
    output reg [31:0] word_o,
    output reg [7:0] status_o,
    output reg [15:0] count_o
);
    reg [1:0] code, end_mode, stuff_mode;
    reg invert, msb_pack;
    reg [2:0] pin_a, pin_b;
    reg [10:0] step;
    reg [3:0] seed, threshold;
    reg [4:0] sync_length;
    reg [1:0] gain;
    reg [15:0] sync_mask, sync_pattern;
    reg [14:0] target;
    reg [31:0] crc_mask, polynomial, initial_crc, residue;

    assign ready_o = step != 0 && sync_length != 0 && end_mode != 3 &&
                     seed <= threshold && (end_mode != 2 || pin_a != pin_b);
    assign mask_o = (8'b1 << pin_a) | (end_mode == 2 ? (8'b1 << pin_b) : 8'b0);

    // FB captures the width on the header edge and the polynomial on the
    // literal edge. Right-shift then complement forms a left-aligned mask.
    wire [31:0] width_mask = ~(32'hffffffff >> data_i[5:0]);
    wire [15:0] pattern_mask = ~(16'hffff << data_i[20:16]);
    always @(posedge clk) begin
        if (!rst_n || clear_i) begin
            code <= 0; end_mode <= 3; stuff_mode <= 0;
            invert <= 0; msb_pack <= 0; pin_a <= 0; pin_b <= 0;
            step <= 0; seed <= 0; threshold <= 0;
            sync_length <= 0; sync_mask <= 0; sync_pattern <= 0; target <= 0; gain <= 0;
            crc_mask <= 0; polynomial <= 0; initial_crc <= 0; residue <= 0;
        end else if (config_i) begin
            case (select_i)
                0: begin // F9
                    {seed, step, pin_b, pin_a, invert, code} <= data_i[23:0];
                end
                1: begin // FA
                    sync_length <= data_i[20:16];
                    gain <= data_i[22:21];
                    sync_mask <= pattern_mask;
                    sync_pattern <= data_i[15:0] & pattern_mask;
                end
                2: begin // FB header
                    crc_mask <= width_mask;
                    initial_crc <= 0;
                    residue <= 0;
                end
                3: polynomial <= data_i & crc_mask; // FB literal
                4: initial_crc <= data_i & crc_mask; // FC literal
                5: residue <= data_i & crc_mask; // FD literal
                6: {target, msb_pack, threshold, stuff_mode, end_mode} <= data_i[23:0]; // FE
                default: begin end
            endcase
        end
    end

    reg [11:0] phase;
    reg tracking, level, track_allowed;
    reg [2:0] edges;
    wire [11:0] half_step = {2'b0, step[10:1]};
    wire [11:0] center = 12'd2048 + half_step;
    // One operation per sample. Phase and error are modulo one cell.
    task recover_sample;
        input [11:0] old_phase;
        input have_edge, old_level, new_level;
        input [2:0] old_edges;
        input [10:0] increment;
        input [11:0] correction_target, decision_point;
        input [1:0] locked_gain;
        output reg [11:0] new_phase;
        output reg new_tracking, edge_seen, sample_cell;
        output reg [2:0] new_edges;
        reg signed [11:0] error_phase, correction;
        reg [1:0] gain_shift;
        reg [11:0] adjusted;
        reg [12:0] following;
        begin
            edge_seen = old_level != new_level;
            new_tracking = have_edge || edge_seen;
            new_edges = old_edges;
            if (edge_seen && have_edge && old_edges < 5)
                new_edges = old_edges + 1'b1;
            error_phase = old_phase - correction_target;
            gain_shift = locked_gain - {1'b0, new_edges < 5 && locked_gain != 0};
            correction = error_phase >>> gain_shift;
            adjusted = !edge_seen ? old_phase :
                       !have_edge ? correction_target : old_phase - correction;
            following = {1'b0, adjusted} + {2'b0, increment};
            new_phase = new_tracking ? following[11:0] : old_phase;
            sample_cell = new_tracking && adjusted <= decision_point && following > {1'b0, decision_point};
        end
    endtask

    wire rising = rise_i[pin_a], falling = fall_i[pin_a];
    reg [11:0] phase_r, phase_f;
    reg track_r, edge_r, cell_r, track_f, edge_f, cell_f;
    reg [2:0] edges_r, edges_f;
    always @* begin
        recover_sample(phase, tracking, level, rising, edges, step, half_step, center, gain,
                       phase_r, track_r, edge_r, cell_r, edges_r);
        recover_sample(phase_r, track_r, rising, falling, edges_r, step, half_step, center, gain,
                       phase_f, track_f, edge_f, cell_f, edges_f);
    end
    reg obs_cell, obs_edge, obs_level, obs_se0;
    always @(posedge clk) begin
        if (!rst_n || arm_i || !active_i)
            track_allowed <= arm_i && (end_mode != 2 || (!falling && fall_i[pin_b]));
        if (!rst_n || arm_i || !active_i || !track_allowed) begin
            phase <= 0; tracking <= 0; edges <= 0;
            level <= arm_i && falling;
            obs_cell <= 0; obs_edge <= 0; obs_level <= 0; obs_se0 <= 0;
        end else begin
            phase <= phase_f; tracking <= track_f; level <= falling; edges <= edges_f;
            obs_cell <= cell_r || cell_f;
            obs_edge <= edge_r || edge_f;
            obs_level <= cell_r ? rising : falling;
            obs_se0 <= cell_r ? !(rising || rise_i[pin_b]) : !(falling || fall_i[pin_b]);
        end
    end

    reg [15:0] budget;
    reg [19:0] remaining;
    reg [14:0] gap;
    reg synced, parity, alignment, have_cell, previous, missing_midpoint;
    reg [15:0] history [0:1];
    reg [4:0] history_length [0:1];
    reg [3:0] run;
    reg last_bit;
    reg [31:0] crc;
    reg [7:0] words_left;
    reg overflow;

    wire [14:0] next_gap = obs_edge ? 15'd0 :
        gap + {14'b0, obs_cell && !(&gap)};
    wire manchester = code == 2;
    wire lane = manchester && parity;
    wire decoded = invert ^ (code == 1 ? (have_cell && previous == obs_level) : obs_level);
    wire pair_cell = obs_cell && (!manchester || (have_cell && (!synced || lane == alignment)));
    wire invalid_pair = manchester && previous == obs_level;
    wire [15:0] next_history = {history[lane][14:0], decoded} & sync_mask;
    wire [4:0] next_length = history_length[lane] + {4'b0, history_length[lane] != 16};
    wire sync_match = !synced && pair_cell && !invalid_pair &&
                      next_length >= sync_length && next_history == sync_pattern;

    wire end_se0 = synced && obs_cell && end_mode == 2 && obs_se0;
    wire end_silence = synced && obs_cell && end_mode == 1 && next_gap >= target;
    wire expect_stuff = stuff_mode != 0 && run == threshold;
    wire deferred_loss = synced && pair_cell && invalid_pair && end_mode == 1 && !end_silence;
    wire lose_lock = synced && pair_cell && !end_silence && !end_se0 &&
                     (invalid_pair ? end_mode != 1 : missing_midpoint);
    wire take_decoded = synced && pair_cell && !invalid_pair && !missing_midpoint &&
                        !end_silence && !end_se0;
    wire stuff_error = (take_decoded && expect_stuff &&
                        decoded != (stuff_mode == 2 && !last_bit)) ||
                       (end_se0 && expect_stuff);
    wire accept_bit = take_decoded && !expect_stuff;
    wire [3:0] next_run = !take_decoded ? run :
        expect_stuff ? {3'b0, stuff_mode == 2} :
        stuff_mode == 1 ? (decoded ? run + 1'b1 : 4'd0) :
        stuff_mode == 2 ? (decoded == last_bit ? run + 1'b1 : 4'd1) : run;
    wire [15:0] next_count = count_o + {15'b0, accept_bit && !(&count_o)};
    wire end_count = synced && end_mode == 0 && (accept_bit || take_decoded) &&
                     next_count == {1'b0, target} &&
                     (stuff_mode == 0 || next_run != threshold);
    wire timed_out = remaining == 1 && !(sync_match || end_count || end_se0 ||
                                         end_silence || stuff_error || lose_lock);
    wire finish = end_count || end_se0 || end_silence || stuff_error || lose_lock || timed_out;
    wire next_overflow = overflow || (accept_bit && words_left == 0);
    wire next_lost = lose_lock || (timed_out && synced);
    wire [31:0] next_crc = accept_bit ? {crc[30:0], 1'b0} ^
                          ((crc[31] ^ decoded) ? polynomial : 32'b0) : crc;
    wire [4:0] position = msb_pack ? ~count_o[4:0] : count_o[4:0];
    wire [31:0] packed_bit = {31'b0, decoded} << position;
    wire [31:0] next_word = accept_bit && words_left != 0 ?
        (count_o[4:0] == 0 ? 32'b0 : word_o) | packed_bit : word_o;
    wire emit_word = words_left != 0 && ((accept_bit && (&count_o[4:0])) ||
                                          (finish && (|next_count[4:0])));

    // A queued write is sampled by the store on the following clock. The
    // same register can assemble the next word because that update is later.
    always @(posedge clk) begin
        if (!rst_n || arm_i || !active_i) begin
            budget <= arm_i ? data_i[23:8] : 16'b0;
            remaining <= arm_i ? {data_i[23:8], 4'b0} : 20'b0;
            gap <= 0; synced <= 0; parity <= 0; alignment <= 0; have_cell <= 0;
            previous <= 0; missing_midpoint <= 0;
            history[0] <= 0; history[1] <= 0;
            history_length[0] <= 0; history_length[1] <= 0;
            run <= arm_i ? seed : 4'b0;
            last_bit <= arm_i && sync_pattern[0];
            crc <= arm_i ? initial_crc : 32'b0;
            words_left <= arm_i ? data_i[7:0] : 8'b0;
            overflow <= 0; count_o <= 0; status_o <= 0;
            word_o <= 0; write_o <= 0; done_o <= 0;
        end else if (!done_o) begin
            remaining <= sync_match ? {budget, 4'b0} : remaining - 1'b1;
            gap <= sync_match ? 15'b0 : next_gap;
            if (obs_cell) begin
                have_cell <= 1;
                previous <= obs_level;
                parity <= !parity;
            end
            if (!synced && pair_cell) begin
                history[lane] <= invalid_pair ? 16'b0 : next_history;
                history_length[lane] <= invalid_pair ? 5'b0 : next_length;
            end
            if (sync_match) begin
                synced <= 1;
                alignment <= lane;
            end
            if (deferred_loss) missing_midpoint <= 1;
            if (take_decoded) last_bit <= decoded;
            run <= next_run;
            overflow <= next_overflow;
            count_o <= next_count;
            crc <= next_crc;
            word_o <= next_word;
            write_o <= emit_word;
            if (emit_word) words_left <= words_left - 1'b1;
            if (finish) begin
                done_o <= 1;
                status_o <= {2'b0, |next_count[2:0], timed_out, next_lost, stuff_error,
                             next_overflow, synced && crc_mask[31] && next_crc == residue &&
                             !(timed_out || next_lost || stuff_error || next_overflow)};
            end
        end
    end
endmodule
`default_nettype wire

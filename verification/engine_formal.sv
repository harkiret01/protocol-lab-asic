// SPDX-License-Identifier: Apache-2.0
// Appended inside a build-only copy of pl_engine. The runner selects named
// predicates independently for proofs, reachability and mutant falsification.
reg f_initialized = 1'b0;
reg f_two_samples = 1'b0;
always @* if (!f_initialized) assume (!rst_n);

wire f_normal = rst_n && !stop_i && !start_i;
wire f_start = rst_n && !stop_i && start_i && !running_o;
wire f_decoded = state == EXEC && imem_valid_i && f_response && instruction_legal &&
                 execution_eligible;
wire f_exec = f_normal && f_decoded;
wire f_invalid = f_normal && state == EXEC && !imem_valid_i;
wire f_due = time_i == deadline;
wire f_timed_ok = anchor_valid && !anchor_age[23] && !target_distance[23];
wire f_pin_match = (imem_data_i[27:26] == 0 && !pins_i[imem_data_i[25:23]]) ||
                   (imem_data_i[27:26] == 1 && pins_i[imem_data_i[25:23]]);
wire f_pins_allowed = (mask & ~owner) == 0;

reg f_reset, f_stop, f_bad_fetch, f_fetch_allowed, f_was_driving;
reg [IMEM_AW-1:0] f_addr;
localparam F_SNAPSHOT_WIDTH = IMEM_AW + 134 + F_VARIANT_WIDTH;
wire [F_SNAPSHOT_WIDTH-1:0] f_snapshot = {
    pc, pins_o, osr, isr, loop_count, loop_count_y, owner, open_drain, anchor, deadline,
    staged_mask, staged_value, staged_oe, wait_mode, wait_pin, wait_previous, f_variant_state
};
reg [F_SNAPSHOT_WIDTH-1:0] f_prev_snapshot;
reg f_invalid_fifo_quiet;
reg f_stop_start_case, f_stop_match_case, f_stop_due_case, f_stop_commit_case;
reg f_prev_start;
reg f_prev_invalid_load;
always @(posedge clk) begin
    f_initialized <= 1'b1;
    f_two_samples <= f_initialized;
    f_reset <= !rst_n;
    f_stop <= stop_i;
    f_bad_fetch <= f_invalid;
    f_fetch_allowed <= !rst_n || running_o || f_start;
    f_addr <= imem_addr_o;
    f_was_driving <= |oe_o;
    f_prev_snapshot <= f_snapshot;
    f_invalid_fifo_quiet <= !tx_pop_o && !rx_push_o;
    f_stop_start_case <= rst_n && stop_i && start_i && (|oe_o);
    f_stop_match_case <= rst_n && stop_i && state == WAITING_PIN && wait_match && (|oe_o);
    f_stop_due_case <= rst_n && stop_i && state == DELAYING && f_due && (|oe_o);
    f_stop_commit_case <= rst_n && stop_i &&
        ((state == SCHEDULED && scheduled_commit && f_due) ||
         (f_decoded && opcode == 4'hd && staged_valid && f_timed_ok && target_distance == 0)) &&
        (|(staged_oe & staged_mask));
    f_prev_start <= f_start;
    f_prev_invalid_load <= f_invalid && opcode == 4'h2 && instruction_legal &&
                            imem_data_i[7:0] != osr;
end

// These are induction goals, not environmental restrictions.
(* keep *) wire f_aux_owner = !f_initialized ||
    ((!staged_valid || (staged_mask & ~owner) == 0) &&
     (!scheduled_commit || staged_valid) && f_symbol_ownership);
(* keep *) wire f_aux_wait_pc = !f_initialized ||
    (!(&pc) || (state != DELAYING && state != WAITING_PIN && state != WAITING_TX &&
                state != SCHEDULED));
(* keep *) wire f_ok_ownership = !f_initialized || (oe_o & ~owner) == 0;
(* keep *) wire f_ok_open_drain = !f_initialized || (oe_o & open_drain & pins_o) == 0;
(* keep *) wire f_ok_open_drain_value = !f_initialized || (pins_o & open_drain) == 0;
(* keep *) wire f_ok_reset_release = !f_initialized || !f_reset || (!running_o && oe_o == 0);
(* keep *) wire f_ok_stop_release = !f_initialized || !f_stop || (!running_o && oe_o == 0);
(* keep *) wire f_ok_fifo_tx_ready = !tx_pop_o || tx_valid_i;
(* keep *) wire f_ok_fifo_rx_space = !rx_push_o || !rx_full_i;
(* keep *) wire f_ok_fifo_exclusive = !(tx_pop_o && rx_push_o);
(* keep *) wire f_ok_fifo_inhibited = f_normal || (!tx_pop_o && !rx_push_o);
(* keep *) wire f_ok_fetch_address = !f_two_samples || f_fetch_allowed || imem_addr_o == f_addr;
(* keep *) wire f_ok_fetch_reset = !f_initialized || !f_reset || imem_addr_o == 0;
(* keep *) wire f_ok_invalid_exec = !f_two_samples || !f_bad_fetch ||
    (fault_o == 2 && !running_o && !done_o && oe_o == 0 && f_invalid_fifo_quiet &&
     f_snapshot == f_prev_snapshot);

// Compute causes from pre-edge decode, resource checks and state, independently
// of the RTL's emit_event/fail tasks and event/fault outputs.
wire f_fault_exec = state == EXEC &&
    (!f_decoded ||
     (opcode == 4'h1 && !f_pins_allowed) ||
     (opcode == 4'h3 && !owner[bit_pin]) ||
     (opcode == 4'h8 && rx_full_i) ||
     (opcode == 4'hb && !f_timed_ok) ||
     (opcode == 4'hc && (staged_valid || !f_pins_allowed)) ||
     (opcode == 4'hd && (!staged_valid || !f_timed_ok)) ||
     f_variant_exec_fault);
wire f_fault = (rst_n && !stop_i && start_i && running_o) ||
    (f_normal && (f_fault_exec || f_variant_state_fault ||
     (state == WAITING_PIN && !wait_match && f_due) ||
     (state == WAITING_TX && !tx_valid_i && f_due) ||
     ((state == DELAYING || state == SCHEDULED) && f_due && (&pc))));

wire [11:0] f_causes = {
    f_fault,
    f_exec && opcode == 4'h0,
    f_exec && opcode == 4'h9 && tx_valid_i,
    f_normal && state == WAITING_TX && tx_valid_i,
    f_exec && opcode == 4'h8 && !rx_full_i,
    f_exec && opcode == 4'h7 && f_pin_match,
    f_normal && state == WAITING_PIN && wait_match,
    f_exec && opcode == 4'h1 && f_pins_allowed,
    f_exec && opcode == 4'h3 && owner[bit_pin],
    f_exec && opcode == 4'hd && staged_valid && f_timed_ok && target_distance == 0,
    f_normal && state == SCHEDULED && scheduled_commit && f_due,
    f_normal && f_variant_pin_event
};
wire [3:0] f_kind = f_causes[11] ? 4'hf : f_causes[10] ? 4'h5 :
                   (|f_causes[9:8]) ? 4'h4 : f_causes[7] ? 4'h3 :
                   (|f_causes[6:5]) ? 4'h2 : 4'h1;
reg [11:0] f_prev_causes;
reg [3:0] f_prev_kind;
reg [23:0] f_prev_time;
always @(posedge clk) begin
    f_prev_causes <= f_causes;
    f_prev_kind <= f_kind;
    f_prev_time <= time_i;
end
(* keep *) wire f_ok_trace = !f_initialized ||
    (((f_prev_causes & (f_prev_causes - 12'd1)) == 0) &&
     event_valid_o == (|f_prev_causes) && (!event_valid_o || event_kind_o == f_prev_kind));
(* keep *) wire f_ok_trace_time = !f_initialized || !(|f_prev_causes) ||
    (event_valid_o && event_time_o == f_prev_time);

(* keep *) wire f_cover_owned_drive = f_initialized && |(oe_o & owner);
(* keep *) wire f_cover_staged_commit = f_initialized && f_prev_causes[1];
(* keep *) wire f_cover_open_drain_low = f_initialized && |(oe_o & open_drain);
(* keep *) wire f_cover_open_drain_release = f_exec && opcode == 4'h1 && f_pins_allowed &&
    |(mask & enables & open_drain & value);
(* keep *) wire f_cover_reset_while_driving = f_two_samples && f_reset && f_was_driving;
(* keep *) wire f_cover_stop_start = f_two_samples && f_stop_start_case;
(* keep *) wire f_cover_stop_match = f_two_samples && f_stop_match_case;
(* keep *) wire f_cover_stop_deadline = f_two_samples && f_stop_due_case;
(* keep *) wire f_cover_stop_commit = f_two_samples && f_stop_commit_case;
(* keep *) wire f_cover_pull = f_initialized && tx_pop_o;
(* keep *) wire f_cover_push = f_initialized && rx_push_o;
(* keep *) wire f_cover_inhibited_pull = f_initialized && !f_normal && tx_valid_i &&
    (state == WAITING_TX || (f_decoded && opcode == 4'h9));
(* keep *) wire f_cover_start_addr = f_two_samples && f_prev_start && imem_addr_o != f_addr;
(* keep *) wire f_cover_running_addr = f_two_samples && !f_prev_start && !f_reset &&
    f_fetch_allowed && imem_addr_o != f_addr;
(* keep *) wire f_cover_reset_addr = f_two_samples && f_reset && f_addr != 0;
(* keep *) wire f_cover_invalid_load = f_two_samples && f_prev_invalid_load;
(* keep *) wire f_cover_trace_pins = f_two_samples && event_valid_o && event_kind_o == 1;
(* keep *) wire f_cover_trace_wait = f_two_samples && event_valid_o && event_kind_o == 2;
(* keep *) wire f_cover_trace_rx = f_two_samples && event_valid_o && event_kind_o == 3;
(* keep *) wire f_cover_trace_tx = f_two_samples && event_valid_o && event_kind_o == 4;
(* keep *) wire f_cover_trace_halt = f_two_samples && event_valid_o && event_kind_o == 5;
(* keep *) wire f_cover_trace_fault = f_two_samples && event_valid_o && event_kind_o == 15;
(* keep *) wire f_cover_trace_time = f_two_samples && event_valid_o && f_prev_time != 0 &&
    f_prev_time != time_i;
(* keep *) wire f_cover_l1_prefetch = f_initialized && f_variant_prefetch;
(* keep *) wire f_cover_stream_end = f_two_samples && f_prev_causes[0] && event_valid_o;

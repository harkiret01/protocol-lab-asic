// SPDX-License-Identifier: Apache-2.0
// ISA and every clock-edge convention are specified in docs/architecture.md.
`default_nettype none
module pl_engine #(
    parameter integer IMEM_AW = 6,
    parameter L1_SUPPORTED = 1'b0,
    parameter SHIFTER_SUPPORTED = 1'b0,
    parameter RECEIVER_SUPPORTED = 1'b0
) (
    input  wire clk,
    input  wire rst_n,
    input  wire start_i,
    input  wire stop_i,
    input  wire [IMEM_AW-1:0] start_pc_i,
    input  wire [7:0] owner_i,
    input  wire [7:0] open_drain_i,
    input  wire l1_i,
    input  wire shifter_i,
    input  wire [23:0] time_i,
    input  wire [7:0] pins_i,
    output wire [IMEM_AW-1:0] imem_addr_o,
    output wire [IMEM_AW-1:0] pc_o,
    input  wire [31:0] imem_data_i,
    input  wire imem_valid_i,
    input  wire tx_valid_i,
    input  wire [7:0] tx_data_i,
    output wire tx_pop_o,
    input  wire rx_full_i,
    output wire rx_push_o,
    output wire [7:0] rx_data_o,
    output reg [7:0] pins_o,
    output reg [7:0] oe_o,
    output wire running_o,
    output reg done_o,
    output reg [7:0] fault_o,
    output reg event_valid_o,
    output reg [3:0] event_kind_o,
    output reg [7:0] event_data_o,
    input wire receiver_i,
    input wire [7:0] fall_pins_i,
    output wire receiving_o,
    output wire imem_write_o,
    output wire [IMEM_AW-1:0] imem_write_addr_o,
    output wire [31:0] imem_write_data_o,
    output reg [23:0] event_time_o
);
    localparam [2:0] IDLE=0, FETCH=1, EXEC=2, DELAYING=3,
                     WAITING_PIN=4, WAITING_TX=5, SCHEDULED=6, STREAM=7;
    localparam [3:0] RX_LITERAL_FETCH=8, RX_LITERAL_EXEC=9, RECEIVE=10;
    localparam integer STATE_WIDTH = RECEIVER_SUPPORTED ? 4 : 3;
    reg [STATE_WIDTH-1:0] state;
    reg [IMEM_AW-1:0] pc;
    reg l1, shifter;
    reg [23:0] symbol_states [0:3];
    reg [15:0] symbol_period, stream_wait;
    reg [11:0] stream_remaining;
    reg [3:0] stream_left;
    reg [31:0] stream_shift, stream_buffer;
    reg [IMEM_AW-1:0] stream_addr, stream_resume;
    reg stream_first, stream_read_ready, stream_buffered, stream_buffer_valid;
    integer symbol_index;
    reg [IMEM_AW-1:0] read_tag;
    reg read_eligible;
    reg [7:0] osr, isr, loop_count, loop_count_y;
    reg [7:0] owner, open_drain;
    reg [23:0] anchor, deadline;
    reg anchor_valid;
    reg [7:0] staged_mask, staged_value, staged_oe;
    reg staged_valid, scheduled_commit;
    reg [1:0] wait_mode;
    reg [2:0] wait_pin;
    reg wait_previous;

    wire [3:0] opcode = imem_data_i[31:28];
    wire [7:0] mask = imem_data_i[23:16];
    wire [7:0] value = imem_data_i[15:8];
    wire [7:0] enables = imem_data_i[7:0];
    wire [2:0] bit_pin = imem_data_i[2:0];
    wire [23:0] interval = {1'b0,imem_data_i[22:0]};
    wire [23:0] target = anchor + interval;
    wire [23:0] target_distance = target - time_i;
    wire [23:0] anchor_age = time_i - anchor;
    wire osr_bit = imem_data_i[27] ? osr[7] : osr[0];
    localparam integer RESUME_WIDTH = IMEM_AW < 9 ? 10 : IMEM_AW + 1;
    wire [8:0] stream_words = {1'b0,imem_data_i[11:4]} + {8'b0,|imem_data_i[3:0]};
    wire [RESUME_WIDTH-1:0] resume_sum = {{(RESUME_WIDTH-IMEM_AW){1'b0}},pc} +
        {{(RESUME_WIDTH-9){1'b0}},stream_words} + 1'b1;
    wire [1:0] symbol_config_index = imem_data_i[25:24] - 2'd3;
    wire [31:0] stream_word = stream_left != 0 ? stream_shift :
                               stream_first ? imem_data_i : stream_buffer;
    wire [23:0] stream_symbol = symbol_states[stream_word[1:0]];
    wire stream_word_ready = stream_left != 0 ||
                             (stream_first ? stream_read_ready : stream_buffered);
    wire stream_word_valid = stream_left != 0 ||
                             (stream_first ? imem_valid_i : stream_buffer_valid);
    wire stream_prefetch = !stream_first && !stream_buffered && stream_addr != stream_resume;
    wire current_wait_pin = pins_i[wait_pin];
    reg instruction_legal;
    reg wait_match;
    reg branch_taken;
    // Reserve the final physical slot for a terminal instruction or a taken
    // branch. Check before *all* effects, including combinational FIFO pulses.
    wire execution_eligible = !(&pc) || opcode == 4'h0 ||
                              (opcode == 4'h5 && branch_taken);

    // The request uses only registered control. The SRAM and read_tag
    // sample the same address on the same edge while the engine owns the port.
    wire [IMEM_AW-1:0] next_pc = pc + 1'b1;
    wire sequential_request = l1 && state == EXEC && !(&pc);
    assign imem_addr_o = shifter && state == STREAM ? stream_addr :
                         state == RX_LITERAL_FETCH || state == RX_LITERAL_EXEC ? next_pc :
                         sequential_request ? next_pc : pc;
    assign pc_o = pc;
    assign running_o = (state != IDLE);
    assign rx_data_o = isr;

    wire response_eligible = !l1 || (read_eligible && read_tag == pc);
    wire exec_accept = state == EXEC && response_eligible && imem_valid_i &&
                       instruction_legal && execution_eligible;
    // These are acceptance pulses, not requests: the receiving FIFO samples them
    // on the same rising edge that updates the engine's architectural state.
    assign tx_pop_o = rst_n && !stop_i && !start_i && tx_valid_i &&
        ((state == WAITING_TX) || (exec_accept && opcode == 4'h9));
    assign rx_push_o = rst_n && !stop_i && !start_i && !rx_full_i &&
        exec_accept && opcode == 4'h8;

    reg receiver_mode;
    wire receiver = RECEIVER_SUPPORTED && receiver_mode;
    reg [2:0] rx_literal_select;
    reg [IMEM_AW-1:0] rx_address, rx_resume;
    wire [RESUME_WIDTH-1:0] rx_end = {{(RESUME_WIDTH-IMEM_AW){1'b0}},pc} +
        {{(RESUME_WIDTH-8){1'b0}},imem_data_i[7:0]} + 1'b1;
    wire rx_fits = !(|rx_end[RESUME_WIDTH-1:IMEM_AW]);
    wire rx_literal_fits = next_pc != {IMEM_AW{1'b1}};
    wire [3:0] subop = imem_data_i[27:24];
    wire rx_access = rst_n && !stop_i && !start_i;
    wire rx_ready, rx_done, rx_write;
    wire [7:0] rx_mask, rx_status;
    wire [15:0] rx_count;
    wire rx_owned = (rx_mask & (~owner | oe_o)) == 0;
    wire rx_execute = rx_access && exec_accept && opcode == 4'hf && receiver;
    wire rx_arm = rx_execute && subop == 15 && rx_fits && rx_ready && rx_owned;
    wire rx_literal = state == RX_LITERAL_EXEC && imem_valid_i;
    wire rx_config = rx_access && (rx_literal ||
        (rx_execute && (subop == 9 || subop == 10 || subop == 14 ||
                       (subop == 11 && rx_literal_fits))));
    wire [2:0] rx_config_select = rx_literal ? rx_literal_select :
        subop == 9 ? 3'd0 : subop == 10 ? 3'd1 : subop == 11 ? 3'd2 : 3'd6;
    assign receiving_o = RECEIVER_SUPPORTED && state == RECEIVE;
    assign imem_write_o = rx_access && receiving_o && rx_write &&
                          rx_address > pc && rx_address < rx_resume;
    assign imem_write_addr_o = rx_address;
    generate if (RECEIVER_SUPPORTED) begin: rx_datapath
        pl_receiver capture (
            .clk(clk), .rst_n(rst_n), .clear_i(start_i), .arm_i(rx_arm),
            .active_i(receiving_o && rx_access), .rise_i(pins_i), .fall_i(fall_pins_i),
            .config_i(rx_config), .select_i(rx_config_select), .data_i(imem_data_i),
            .ready_o(rx_ready), .mask_o(rx_mask), .done_o(rx_done), .write_o(rx_write),
            .word_o(imem_write_data_o), .status_o(rx_status), .count_o(rx_count)
        );
    end else begin: no_rx_datapath
        assign {rx_ready, rx_mask, rx_done, rx_write, imem_write_data_o, rx_status, rx_count} = 0;
    end endgenerate

    always @* begin
        instruction_legal = 1'b0;
        case (opcode)
            4'h0,4'h8,4'ha,4'he:
                instruction_legal = (imem_data_i[27:0] == 0);
            4'h1,4'hc:
                instruction_legal = (imem_data_i[27:24] == 0);
            4'h2:
                instruction_legal = (imem_data_i[27:26] == 0) &&
                    (imem_data_i[23:8] == 0);
            4'h3,4'h4:
                instruction_legal = (imem_data_i[26:3] == 0);
            4'h5:
                instruction_legal = (imem_data_i[27:24] <= 6) &&
                    (imem_data_i[20:IMEM_AW] == 0) &&
                    ((imem_data_i[27:24] == 2) ||
                     (imem_data_i[27:24] == 3) || imem_data_i[23:21] == 0);
            4'h6,4'h9,4'hb,4'hd:
                instruction_legal = (imem_data_i[27:23] == 0) &&
                                    (imem_data_i[22:0] != 0);
            4'h7:
                instruction_legal = (imem_data_i[22:0] != 0);
            4'hf: begin
                case (imem_data_i[27:24])
                    0,1: instruction_legal = (imem_data_i[23:0] == 0);
                    2: instruction_legal = (imem_data_i[23:8] == 0);
                    3,4,5,6: instruction_legal = shifter && !((value | enables) & ~mask);
                    7: instruction_legal = shifter && imem_data_i[23:16] == 0 &&
                                           imem_data_i[15:0] != 0;
                    8: instruction_legal = shifter && imem_data_i[23:12] == 0 &&
                                           imem_data_i[11:0] != 0;
                    9: instruction_legal = receiver && imem_data_i[1:0] != 3 &&
                        imem_data_i[19:9] != 0 && imem_data_i[19:9] <= 1024;
                    10: instruction_legal = receiver && !imem_data_i[23] &&
                        imem_data_i[20:16] != 0 && imem_data_i[20:16] <= 16;
                    11: instruction_legal = receiver && imem_data_i[23:6] == 0 &&
                        imem_data_i[5:0] <= 32;
                    12,13: instruction_legal = receiver && imem_data_i[23:0] == 0;
                    14: instruction_legal = receiver && imem_data_i[1:0] != 3 &&
                        imem_data_i[3:2] != 3 &&
                        ((imem_data_i[7:4] == 0) == (imem_data_i[3:2] == 0)) &&
                        ((imem_data_i[23:9] == 0) == (imem_data_i[1:0] == 2));
                    15: instruction_legal = receiver && imem_data_i[23:8] != 0;
                    default: instruction_legal = 1'b0;
                endcase
            end
            default: instruction_legal = 1'b0;
        endcase
        case (wait_mode)
            0: wait_match = !current_wait_pin;
            1: wait_match = current_wait_pin;
            2: wait_match = !wait_previous && current_wait_pin;
            3: wait_match = wait_previous && !current_wait_pin;
            default: wait_match = 1'b0;
        endcase
        case (imem_data_i[27:24])
            0: branch_taken = 1'b1;
            1: branch_taken = (loop_count > 1);
            2: branch_taken = !pins_i[imem_data_i[23:21]];
            3: branch_taken = pins_i[imem_data_i[23:21]];
            4: branch_taken = (isr == 0);
            5: branch_taken = (isr != 0);
            6: branch_taken = (loop_count_y > 1);
            default: branch_taken = 1'b0;
        endcase
    end

    task emit_event;
        input [3:0] kind;
        input [7:0] data;
        begin
            event_valid_o <= 1'b1;
            event_kind_o <= kind;
            event_data_o <= data;
            event_time_o <= time_i;
        end
    endtask

    task fail;
        input [7:0] reason;
        begin
            state <= IDLE;
            fault_o <= reason;
            oe_o <= 0;
            staged_valid <= 1'b0;
            scheduled_commit <= 1'b0;
            emit_event(4'hf, reason);
        end
    endtask

    task advance;
        input use_sequential_read;
        begin
            if (&pc) begin
                fail(8'd2);
            end else begin
                pc <= next_pc;
                // Only a successful ordinary fall-through may authorize
                // the just-requested successor. All other routes drop it.
                if (use_sequential_read && sequential_request) begin
                    state <= EXEC;
                    read_eligible <= 1'b1;
                end else begin
                    state <= FETCH;
                end
            end
        end
    endtask

    task commit_pins;
        input [7:0] pin_mask, pin_value, pin_enable;
        input trace_pin;
        reg [7:0] new_pins;
        begin
            new_pins = (pins_o & ~pin_mask) | (pin_value & ~open_drain & pin_mask);
            pins_o <= new_pins;
            oe_o <= (oe_o & ~pin_mask) |
                    (pin_enable & ~(open_drain & pin_value) & pin_mask);
            if (trace_pin) emit_event(4'h1,new_pins);
        end
    endtask

    task commit_staged;
        begin
            commit_pins(staged_mask, staged_value, staged_oe, 1'b1);
            staged_valid <= 1'b0;
            scheduled_commit <= 1'b0;
        end
    endtask

    task init_symbols;
        begin
            for (symbol_index = 0; symbol_index < 4; symbol_index = symbol_index + 1)
                symbol_states[symbol_index] <= 0;
            symbol_period <= 16'd1;
        end
    endtask

    always @(posedge clk) begin
        if (!rst_n) begin
            state <= IDLE;
            pc <= 0;
            l1 <= 0;
            shifter <= 0;
            receiver_mode <= 0;
            rx_literal_select <= 0;
            rx_address <= 0;
            rx_resume <= 0;
            init_symbols;
            stream_wait <= 0;
            stream_remaining <= 0;
            stream_left <= 0;
            stream_shift <= 0;
            stream_buffer <= 0;
            stream_addr <= 0;
            stream_resume <= 0;
            stream_first <= 0;
            stream_read_ready <= 0;
            stream_buffered <= 0;
            stream_buffer_valid <= 0;
            read_tag <= 0;
            read_eligible <= 0;
            osr <= 0;
            isr <= 0;
            loop_count <= 0;
            loop_count_y <= 0;
            owner <= 0;
            open_drain <= 0;
            anchor <= 0;
            deadline <= 0;
            anchor_valid <= 0;
            staged_mask <= 0;
            staged_value <= 0;
            staged_oe <= 0;
            staged_valid <= 0;
            scheduled_commit <= 0;
            wait_mode <= 0;
            wait_pin <= 0;
            wait_previous <= 0;
            pins_o <= 0;
            oe_o <= 0;
            done_o <= 0;
            fault_o <= 0;
            event_valid_o <= 0;
            event_kind_o <= 0;
            event_data_o <= 0;
            event_time_o <= 0;
        end else begin
            read_tag <= imem_addr_o;
            read_eligible <= 1'b0;
            done_o <= 1'b0;
            event_valid_o <= 1'b0;
            // Sticky expiration avoids accepting an ancient anchor after a wrap.
            if (running_o && anchor_age[23]) anchor_valid <= 1'b0;
            if (stop_i) begin
                state <= IDLE;
                oe_o <= 0;
                staged_valid <= 1'b0;
                scheduled_commit <= 1'b0;
            end else if (start_i) begin
                if (running_o) begin
                    fail(8'd10);
                end else begin
                    pc <= start_pc_i;
                    state <= FETCH;
                    osr <= 0;
                    isr <= 0;
                    loop_count <= 0;
                    loop_count_y <= 0;
                    owner <= owner_i;
                    open_drain <= open_drain_i;
                    l1 <= L1_SUPPORTED && l1_i;
                    shifter <= SHIFTER_SUPPORTED && shifter_i;
                    receiver_mode <= receiver_i;
                    init_symbols;
                    anchor <= time_i;
                    anchor_valid <= 1'b1;
                    pins_o <= 0;
                    oe_o <= 0;
                    fault_o <= 0;
                    staged_valid <= 1'b0;
                    scheduled_commit <= 1'b0;
                end
            end else begin
                case (state)
                    IDLE: begin end
                    FETCH: begin
                        read_eligible <= 1'b1;
                        state <= EXEC;
                    end
                    EXEC: begin
                        if (!imem_valid_i) begin
                            fail(8'd2);
                        end else if (!response_eligible) begin
                            fail(8'd2);
                        end else if (!instruction_legal) begin
                            fail(8'd1);
                        end else if (!exec_accept) begin
                            fail(8'd2);
                        end else begin
                            case (opcode)
                                4'h0: begin
                                    state <= IDLE;
                                    oe_o <= 0;
                                    staged_valid <= 1'b0;
                                    scheduled_commit <= 1'b0;
                                    done_o <= 1'b1;
                                    emit_event(4'h5,0);
                                end
                                4'h1: begin
                                    if (|(mask & ~owner)) fail(8'd3);
                                    else begin
                                        commit_pins(mask, value, enables, 1'b1);
                                        advance(1'b1);
                                    end
                                end
                                4'h2: begin
                                    case (imem_data_i[25:24])
                                        0: osr <= imem_data_i[7:0];
                                        1: loop_count <= imem_data_i[7:0];
                                        2: isr <= imem_data_i[7:0];
                                        3: loop_count_y <= imem_data_i[7:0];
                                        default: begin end
                                    endcase
                                    advance(1'b1);
                                end
                                4'h3: begin
                                    if (!owner[bit_pin]) fail(8'd3);
                                    else begin
                                        pins_o[bit_pin] <= osr_bit && !open_drain[bit_pin];
                                        oe_o[bit_pin] <= !(open_drain[bit_pin] && osr_bit);
                                        osr <= imem_data_i[27] ? {osr[6:0],1'b0} : {1'b0,osr[7:1]};
                                        emit_event(4'h1,(pins_o & ~(8'b1 << bit_pin)) |
                                            (({7'b0,osr_bit && !open_drain[bit_pin]}) << bit_pin));
                                        advance(1'b1);
                                    end
                                end
                                4'h4: begin
                                    isr <= imem_data_i[27] ? {isr[6:0],pins_i[bit_pin]} :
                                                                    {pins_i[bit_pin],isr[7:1]};
                                    advance(1'b1);
                                end
                                4'h5: begin
                                    if (imem_data_i[27:24] == 1)
                                        loop_count <= (loop_count > 1) ? loop_count - 1'b1 : 0;
                                    if (imem_data_i[27:24] == 6)
                                        loop_count_y <= (loop_count_y > 1) ? loop_count_y - 1'b1 : 0;
                                    if (branch_taken) begin
                                        pc <= imem_data_i[IMEM_AW-1:0];
                                        state <= FETCH;
                                    end else advance(1'b1);
                                end
                                4'h6: begin
                                    deadline <= time_i + interval;
                                    state <= DELAYING;
                                end
                                4'h7: begin
                                    if ((imem_data_i[27:26] == 0 && !pins_i[imem_data_i[25:23]]) ||
                                        (imem_data_i[27:26] == 1 && pins_i[imem_data_i[25:23]])) begin
                                        anchor <= time_i;
                                        anchor_valid <= 1'b1;
                                        emit_event(4'h2,pins_i);
                                        advance(1'b0);
                                    end else begin
                                        wait_mode <= imem_data_i[27:26];
                                        wait_pin <= imem_data_i[25:23];
                                        wait_previous <= pins_i[imem_data_i[25:23]];
                                        deadline <= time_i + interval;
                                        state <= WAITING_PIN;
                                    end
                                end
                                4'h8: begin
                                    if (rx_full_i) fail(8'd5);
                                    else begin
                                        emit_event(4'h3,isr);
                                        isr <= 0;
                                        advance(1'b1);
                                    end
                                end
                                4'h9: begin
                                    if (tx_valid_i) begin
                                        osr <= tx_data_i;
                                        emit_event(4'h4,tx_data_i);
                                        advance(1'b0);
                                    end else begin
                                        deadline <= time_i + interval;
                                        state <= WAITING_TX;
                                    end
                                end
                                4'ha: begin
                                    anchor <= time_i;
                                    anchor_valid <= 1'b1;
                                    advance(1'b1);
                                end
                                4'hb,4'hd: begin
                                    if (opcode == 4'hd && !staged_valid) fail(8'd8);
                                    else if (!anchor_valid || anchor_age[23]) fail(8'd11);
                                    else if (target_distance[23]) fail(8'd7);
                                    else if (target_distance == 0) begin
                                        anchor <= target;
                                        anchor_valid <= 1'b1;
                                        if (opcode == 4'hd) commit_staged;
                                        advance(1'b0);
                                    end else begin
                                        deadline <= target;
                                        scheduled_commit <= (opcode == 4'hd);
                                        state <= SCHEDULED;
                                    end
                                end
                                4'hc: begin
                                    if (staged_valid) fail(8'd9);
                                    else if (|(mask & ~owner)) fail(8'd3);
                                    else begin
                                        staged_mask <= mask;
                                        staged_value <= value;
                                        staged_oe <= enables;
                                        staged_valid <= 1'b1;
                                        advance(1'b1);
                                    end
                                end
                                4'he: begin isr <= pins_i; advance(1'b1); end
                                4'hf: begin
                                    case (imem_data_i[27:24])
                                        3,4,5,6: begin
                                            if (|(mask & ~owner)) begin // Symbol ownership check.
                                                fail(8'd3);
                                            end else begin
                                                symbol_states[symbol_config_index] <= {mask,value,enables};
                                                advance(1'b1);
                                            end
                                        end
                                        8: begin
                                            if (|resume_sum[RESUME_WIDTH-1:IMEM_AW]) fail(8'd2);
                                            else begin
                                                stream_addr <= next_pc;
                                                stream_resume <= resume_sum[IMEM_AW-1:0];
                                                stream_remaining <= imem_data_i[11:0];
                                                stream_left <= 0;
                                                stream_wait <= 16'd1;
                                                stream_first <= 1'b1;
                                                stream_read_ready <= 1'b0;
                                                stream_buffered <= 1'b0;
                                                state <= STREAM;
                                            end
                                        end
                                        11,12,13: begin
                                            if (!rx_literal_fits) fail(8'd2);
                                            else begin
                                                rx_literal_select <= subop[2:0];
                                                state <= RX_LITERAL_FETCH;
                                            end
                                        end
                                        15: begin
                                            if (!rx_fits) fail(8'd2);
                                            else if (!rx_ready) fail(8'd1);
                                            else if (!rx_owned) fail(8'd3);
                                            else begin
                                                rx_address <= next_pc;
                                                rx_resume <= rx_end[IMEM_AW-1:0];
                                                state <= RECEIVE;
                                            end
                                        end
                                        default: begin
                                            case (imem_data_i[27:24])
                                                1: osr <= isr;
                                                2: isr <= isr ^ imem_data_i[7:0];
                                                7: symbol_period <= imem_data_i[15:0];
                                                default: begin end
                                            endcase
                                            advance(1'b1);
                                        end
                                    endcase
                                end
                                default: fail(8'd1);
                            endcase
                        end
                    end
                    DELAYING: if (time_i == deadline) advance(1'b0);
                    WAITING_PIN: begin
                        wait_previous <= current_wait_pin;
                        if (wait_match) begin
                            anchor <= time_i;
                            anchor_valid <= 1'b1;
                            emit_event(4'h2,pins_i);
                            advance(1'b0);
                        end else if (time_i == deadline) fail(8'd4);
                    end
                    WAITING_TX: begin
                        if (tx_valid_i) begin
                            osr <= tx_data_i;
                            emit_event(4'h4,tx_data_i);
                            advance(1'b0);
                        end else if (time_i == deadline) fail(8'd6);
                    end
                    SCHEDULED: begin
                        if (time_i == deadline) begin
                            anchor <= deadline;
                            anchor_valid <= 1'b1;
                            if (scheduled_commit) commit_staged;
                            advance(1'b0);
                        end
                    end
                    RX_LITERAL_FETCH: state <= RX_LITERAL_EXEC;
                    RX_LITERAL_EXEC: begin
                        if (!imem_valid_i) fail(8'd2);
                        else begin
                            pc <= next_pc + 1'b1;
                            state <= FETCH;
                        end
                    end
                    RECEIVE: begin
                        if (imem_write_o) rx_address <= rx_address + 1'b1;
                        if (rx_done) begin
                            isr <= rx_status;
                            loop_count <= rx_count[7:0];
                            loop_count_y <= rx_count[15:8];
                            pc <= rx_resume;
                            state <= FETCH;
                        end
                    end
                    STREAM: if (shifter) begin
                        stream_read_ready <= 1'b1;
                        // After promotion, the next address is sampled one edge later
                        // and buffered on the second edge. A full word lasts at least
                        // 16 edges, so refill is ready before even a divide-by-one wrap.
                        if (stream_prefetch && stream_read_ready) begin
                            stream_buffer <= imem_data_i;
                            stream_buffer_valid <= imem_valid_i;
                            stream_buffered <= 1'b1;
                        end
                        if (stream_wait > 1) stream_wait <= stream_wait - 1'b1;
                        else if (stream_remaining == 0) begin
                            emit_event(4'h1,pins_o);
                            pc <= stream_resume;
                            state <= FETCH;
                        end else if (stream_word_ready) begin
                            if (!stream_word_valid) fail(8'd2);
                            else begin
                                commit_pins(stream_symbol[23:16], stream_symbol[15:8],
                                            stream_symbol[7:0], 1'b0);
                                stream_shift <= stream_word >> 2;
                                stream_remaining <= stream_remaining - 1'b1;
                                stream_wait <= symbol_period;
                                if (stream_left == 0) begin
                                    stream_left <= 4'd15;
                                    stream_addr <= stream_addr + 1'b1;
                                    stream_first <= 1'b0;
                                    stream_read_ready <= 1'b0;
                                    stream_buffered <= 1'b0;
                                end else stream_left <= stream_left - 1'b1;
                            end
                        end
                    end
                    else fail(8'd1);
                    default: fail(8'd1);
                endcase
            end
        end
    end
endmodule
`default_nettype wire

// SPDX-License-Identifier: Apache-2.0
// Inserted inside the copied project.v. Host command decoding, START
// interlocks, ownership registers, engines, FIFO controls and pad mux remain RTL.
reg f_top_started = 1'b0;
always @(posedge clk) f_top_started <= 1'b1;
always @* if (!f_top_started) assume (!rst_n);

wire [7:0] f_lane_owner [0:1];
wire [1:0] f_lane_staging_ok;
wire f_disjoint_configs = (owners[0] & owners[1]) == 0;
wire f_disjoint_latched = (f_lane_owner[0] & f_lane_owner[1]) == 0;
wire f_no_contention = (pin_enables[0] & pin_enables[1]) == 0;

(* keep *) wire f_top_helpers = !f_top_started ||
    (f_disjoint_configs && (&f_lane_staging_ok) &&
     (running[0] ? f_lane_owner[0] == owners[0] : pin_enables[0] == 0) &&
     (running[1] ? f_lane_owner[1] == owners[1] : pin_enables[1] == 0) &&
     ((pin_enables[0] & ~f_lane_owner[0]) == 0) &&
     ((pin_enables[1] & ~f_lane_owner[1]) == 0));
(* keep *) wire f_top_pads = pins_enabled || (uio_oe == 0 && uio_out == 0 && uo_out == 0);
(* keep *) wire f_top_conditional = !f_top_started || !f_disjoint_latched || f_no_contention;
(* keep *) wire f_top_contention = !f_top_started || f_no_contention;
(* keep *) wire f_top_latched = !f_top_started || f_disjoint_latched;
(* keep *) wire f_top_cover_driving = f_top_started && pins_enabled &&
    (|pin_enables[0]) && (|pin_enables[1]) && f_disjoint_latched;
(* keep *) wire f_top_cover_gating = f_top_started && !pins_enabled &&
    ((|pin_enables[0]) || (|pin_enables[1]));
(* keep *) wire f_top_cover_both_masks = f_top_started && (|f_lane_owner[0]) &&
    (|f_lane_owner[1]) && !f_disjoint_latched;

// Named trace values survive memory lowering and expose both lanes' state.
(* keep *) wire [15:0] f_top_owners = {owners[1], owners[0]};
(* keep *) wire [15:0] f_top_latched_masks = {f_lane_owner[1], f_lane_owner[0]};
(* keep *) wire [15:0] f_top_enables = {pin_enables[1], pin_enables[0]};

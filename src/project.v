// Copyright (c) 2026 harkiret01
// SPDX-License-Identifier: Apache-2.0
`default_nettype none
module tt_um_harkiret_protocol_lab #(parameter NUM_ENGINES=2, IMEM_AW=8, parameter SHIFTER_SUPPORTED=1'b1,
`ifdef PL_LEGACY_TEST
 parameter RECEIVER_SUPPORTED=1'b0
`else
 parameter RECEIVER_SUPPORTED=1'b1
`endif
) (
 input wire [7:0] ui_in, output wire [7:0] uo_out,
 input wire [7:0] uio_in, output wire [7:0] uio_out,
 output wire [7:0] uio_oe, input wire ena, input wire clk, input wire rst_n
);
 // In the v1 host capacity field, zero encodes the full 256-word store.
 localparam [7:0] ENGINE_COUNT=NUM_ENGINES, PROGRAM_WORDS=(1<<IMEM_AW);
 (* async_reg = "true" *) reg [1:0] reset_sync;
 always @(posedge clk or negedge rst_n)
  if (!rst_n) reset_sync<=0; else reset_sync<={reset_sync[0],1'b1};
 wire core_rst_n=reset_sync[1] && ena;
 wire pins_enabled=rst_n && core_rst_n;
 (* async_reg = "true" *) reg [7:0] pin_meta, pin_sync;
 reg [23:0] cycle_count;
 always @(posedge clk) begin
  if (!core_rst_n) begin pin_meta<=0; pin_sync<=0; cycle_count<=0; end
  else begin pin_meta<=uio_in; pin_sync<=pin_meta; cycle_count<=cycle_count+1'b1; end
 end
 // R[n-2] (pin_sync) and F[n-2] (fall_sync) are both visible to
 // the engine before R[n]. No asynchronous pin mux precedes the flops.
 wire [7:0] fall_sync;
 generate if (RECEIVER_SUPPORTED) begin: receiver_sampler
  (* async_reg = "true" *) reg [7:0] fall_meta, fall_sample;
  always @(negedge clk) fall_meta <= uio_in;
  always @(posedge clk) fall_sample <= fall_meta;
  assign fall_sync = fall_sample;
 end else begin: no_receiver_sampler
  assign fall_sync = 0;
 end endgenerate
 wire host_miso, command_valid, frame_error;
 wire [63:0] command;
 reg [63:0] response;
 reg host_error;
 pl_host host(.clk(clk),.rst_n(core_rst_n),.cs_n_i(ui_in[0]),.sclk_i(ui_in[1]),
  .mosi_i(ui_in[2]),.response_i(response),.miso_o(host_miso),
  .command_valid_o(command_valid),.command_o(command),.frame_error_o(frame_error));
 reg [1:0] start_cmd,stop_cmd,write_cmd,invalidate_cmd,flush_cmd,tx_push,rx_pop,trace_pop;
 reg [1:0] l1_config, shifter_config, receiver_config;
 reg [7:0] owners[0:1],open_drains[0:1];
 reg [IMEM_AW-1:0] write_addr,host_read_addr;
 reg [31:0] write_data;
 reg [7:0] tx_byte;
 reg [1:0] read_pending;
 reg read_engine;
 reg [1:0] trace_overflow,trace_snapshot_valid;
 reg [63:0] trace_snapshot[0:1];
 wire [1:0] running,done,tx_empty,tx_full,tx_pop,rx_empty,rx_full,rx_push;
 wire [1:0] trace_empty,trace_full,imem_valid,event_valid;
 wire [7:0] faults[0:1],pin_values[0:1],pin_enables[0:1],tx_data[0:1],rx_byte[0:1];
 wire [31:0] rx_data[0:1],imem_data[0:1];
 wire [IMEM_AW-1:0] imem_addr[0:1], pc[0:1];
 wire [3:0] tx_level[0:1],rx_level[0:1],event_kind[0:1];
 wire [2:0] trace_level[0:1];
 wire [7:0] event_data[0:1];
 wire [23:0] event_time[0:1];
 wire [63:0] trace_data[0:1];
 genvar g;
 generate for(g=0;g<2;g=g+1) begin: lanes
  if(g<NUM_ENGINES) begin: present
   wire [IMEM_AW-1:0] store_addr=(read_pending!=0 && read_engine==g) ? host_read_addr : imem_addr[g];
   wire receiving, capture_write;
   wire [IMEM_AW-1:0] capture_addr;
   wire [31:0] capture_data;
   pl_store #(.AW(IMEM_AW),.RX_PORT(RECEIVER_SUPPORTED)) store(.clk(clk),.rst_n(core_rst_n),
    .invalidate_i(invalidate_cmd[g] && !receiving),.addr_i(store_addr),.data_o(imem_data[g]),
    .valid_o(imem_valid[g]),.read_disable_i(receiving),.write_i(receiving ? capture_write : write_cmd[g]),
    .write_addr_i(receiving ? capture_addr : write_addr),.write_data_i(receiving ? capture_data : write_data));
   pl_engine #(.IMEM_AW(IMEM_AW),.L1_SUPPORTED(1),.SHIFTER_SUPPORTED(SHIFTER_SUPPORTED),
    .RECEIVER_SUPPORTED(RECEIVER_SUPPORTED)) engine(.clk(clk),.rst_n(core_rst_n),
    .start_i(start_cmd[g]),.stop_i(stop_cmd[g]),.start_pc_i({IMEM_AW{1'b0}}),
    .owner_i(owners[g]),.open_drain_i(open_drains[g]),.l1_i(l1_config[g]),.shifter_i(shifter_config[g]),.time_i(cycle_count),.pins_i(pin_sync),
    .receiver_i(receiver_config[g]),.fall_pins_i(fall_sync),.receiving_o(receiving),
    .imem_write_o(capture_write),.imem_write_addr_o(capture_addr),.imem_write_data_o(capture_data),
    .imem_addr_o(imem_addr[g]),.pc_o(pc[g]),.imem_data_i(imem_data[g]),.imem_valid_i(imem_valid[g]),
    .tx_valid_i(!tx_empty[g]),.tx_data_i(tx_data[g]),.tx_pop_o(tx_pop[g]),
    .rx_full_i(rx_full[g]),.rx_push_o(rx_push[g]),.rx_data_o(rx_byte[g]),
    .pins_o(pin_values[g]),.oe_o(pin_enables[g]),.running_o(running[g]),
    .done_o(done[g]),.fault_o(faults[g]),.event_valid_o(event_valid[g]),
    .event_kind_o(event_kind[g]),.event_data_o(event_data[g]),.event_time_o(event_time[g]));
   pl_fifo #(.WIDTH(8),.DEPTH(8)) tx_fifo(.clk(clk),.rst_n(core_rst_n),
    .clear_i(flush_cmd[g]),.push_i(tx_push[g]),.data_i(tx_byte),.pop_i(tx_pop[g]),
    .data_o(tx_data[g]),.empty_o(tx_empty[g]),.full_o(tx_full[g]),.level_o(tx_level[g]));
   pl_fifo #(.WIDTH(32),.DEPTH(8)) rx_fifo(.clk(clk),.rst_n(core_rst_n),
    .clear_i(flush_cmd[g]),.push_i(rx_push[g]),.data_i({cycle_count,rx_byte[g]}),
    .pop_i(rx_pop[g]),.data_o(rx_data[g]),.empty_o(rx_empty[g]),.full_o(rx_full[g]),.level_o(rx_level[g]));
   pl_fifo #(.WIDTH(64),.DEPTH(4)) trace_fifo(.clk(clk),.rst_n(core_rst_n),
    .clear_i(flush_cmd[g]),.push_i(event_valid[g]),
    .data_i({event_time[g],event_kind[g],3'b0,trace_overflow[g],pin_values[g],pin_enables[g],event_data[g],8'b0}),
    .pop_i(trace_pop[g]),.data_o(trace_data[g]),.empty_o(trace_empty[g]),
    .full_o(trace_full[g]),.level_o(trace_level[g]));
  end else begin: absent
   assign running[g]=0; assign done[g]=0; assign faults[g]=0;
   assign pin_values[g]=0; assign pin_enables[g]=0; assign tx_data[g]=0;
   assign tx_empty[g]=1; assign tx_full[g]=0; assign tx_pop[g]=0; assign tx_level[g]=0;
   assign rx_empty[g]=1; assign rx_full[g]=0; assign rx_push[g]=0;
   assign rx_byte[g]=0; assign rx_data[g]=0; assign rx_level[g]=0;
   assign imem_data[g]=0; assign imem_valid[g]=0; assign imem_addr[g]=0; assign pc[g]=0;
   assign event_valid[g]=0; assign event_kind[g]=0; assign event_data[g]=0;
   assign event_time[g]=0; assign trace_data[g]=0; assign trace_empty[g]=1;
   assign trace_full[g]=0; assign trace_level[g]=0;
  end
 end endgenerate
 assign uio_out=pins_enabled ? ((pin_values[0]&pin_enables[0]) | (pin_values[1]&pin_enables[1])) : 8'b0;
 assign uio_oe=pins_enabled ? (pin_enables[0]|pin_enables[1]) : 8'b0;
 assign uo_out=pins_enabled ? {host_error,!rx_empty[1],!rx_empty[0],|faults[1],|faults[0],running[1],running[0],host_miso} : 8'b0;
 wire selected=command[48];
 wire valid_engine=command[55:48]<NUM_ENGINES;
 wire [7:0] op=command[63:56];
 wire [15:0] address=command[47:32];
 wire [31:0] payload=command[31:0];
 integer k;
 always @(posedge clk) begin
  if(!core_rst_n) begin
   start_cmd<=0;stop_cmd<=0;write_cmd<=0;invalidate_cmd<=0;flush_cmd<=0;l1_config<=0;shifter_config<=0;receiver_config<=0;
   tx_push<=0;rx_pop<=0;trace_pop<=0;write_addr<=0;host_read_addr<=0;write_data<=0;tx_byte<=0;
   read_pending<=0;read_engine<=0;host_error<=0;response<=64'ha5000000504c0001;
   trace_overflow<=0;trace_snapshot_valid<=0;
   for(k=0;k<2;k=k+1) begin owners[k]<=0;open_drains[k]<=0;trace_snapshot[k]<=0;end
  end else begin
   start_cmd<=0;stop_cmd<=0;write_cmd<=0;invalidate_cmd<=0;flush_cmd<=0;
   tx_push<=0;rx_pop<=0;trace_pop<=0;
   if(frame_error) host_error<=1;
   for(k=0;k<2;k=k+1) if(event_valid[k] && trace_full[k]) trace_overflow[k]<=1;
   if(read_pending==1) read_pending<=2;
   else if(read_pending==2) begin
    read_pending<=0;
    if(imem_valid[read_engine]) response<={8'ha5,8'h00,16'b0,imem_data[read_engine]};
    else response<={8'ha5,8'h07,48'b0};
   end
   if(command_valid) begin
    response<={8'ha5,8'h00,48'b0};
    if(!valid_engine) response<={8'ha5,8'h02,48'b0};
    else case(op)
     8'h00: response<={8'ha5,8'h00,ENGINE_COUNT,PROGRAM_WORDS,32'h504c0001};
     8'h01: begin
      if(running[selected] || start_cmd[selected]) response<={8'ha5,8'h01,48'b0};
      else if(address >= (1<<IMEM_AW)) response<={8'ha5,8'h03,48'b0};
      else begin write_cmd[selected]<=1;write_addr<=address[IMEM_AW-1:0];write_data<=payload;end
     end
     8'h02: begin
      if(running[selected] || start_cmd[selected]) response<={8'ha5,8'h01,48'b0};
      else if(address >= (1<<IMEM_AW)) response<={8'ha5,8'h03,48'b0};
      else begin read_pending<=1;read_engine<=selected;host_read_addr<=address[IMEM_AW-1:0];end
     end
     8'h03: begin
      if(running[selected] || start_cmd[selected]) response<={8'ha5,8'h01,48'b0};
      else if((payload[7:0]&owners[!selected])!=0 || (payload[15:8]&~payload[7:0])!=0) response<={8'ha5,8'h04,48'b0};
      else if(payload[31:16]!=0) response<={8'ha5,8'h02,48'b0};
      else begin owners[selected]<=payload[7:0];open_drains[selected]<=payload[15:8];end
     end
     8'h04: begin
      if(running[selected] || start_cmd[selected]) response<={8'ha5,8'h01,48'b0};else start_cmd[selected]<=1;
     end
     8'h05: stop_cmd[selected]<=1;
     8'h06: case(address)
      0: response<={8'ha5,8'h00,16'b0,faults[selected],4'b0,rx_level[selected],4'b0,tx_level[selected],
          2'b0,host_error,trace_overflow[selected],trace_full[selected],tx_full[selected],!rx_empty[selected],running[selected]};
      1: response<={8'ha5,8'h00,16'b0,8'b0,cycle_count};
      2: response<={8'ha5,8'h00,16'b0,16'b0,open_drains[selected],owners[selected]};
      3: response<={8'ha5,8'h00,16'b0,{(32-IMEM_AW){1'b0}},pc[selected]};
      4: response<={8'ha5,8'h00,16'b0,29'b0,trace_level[selected]};
      5: response<={8'ha5,8'h00,16'b0,29'b0,RECEIVER_SUPPORTED,SHIFTER_SUPPORTED,1'b1}; // Capabilities.
      6: response<={8'ha5,8'h00,16'b0,29'b0,receiver_config[selected],shifter_config[selected],l1_config[selected]};
      default: response<={8'ha5,8'h02,48'b0};
     endcase
     8'h07: begin
      if(tx_full[selected]) response<={8'ha5,8'h06,48'b0};else begin tx_byte<=payload[7:0];tx_push[selected]<=1;end
     end
     8'h08: begin
      if(rx_empty[selected]) response<={8'ha5,8'h05,48'b0};
      else begin rx_pop[selected]<=1;response<={8'ha5,8'h00,16'b0,rx_data[selected]};end
     end
     8'h09: host_error<=0;
     8'h0a: begin
      if(running[selected] || start_cmd[selected]) response<={8'ha5,8'h01,48'b0};
      else begin flush_cmd[selected]<=1;trace_overflow[selected]<=0;trace_snapshot_valid[selected]<=0;end
     end
     8'h0b: begin
      if(trace_empty[selected]) response<={8'ha5,8'h08,48'b0};
      else begin trace_snapshot[selected]<=trace_data[selected];trace_snapshot_valid[selected]<=1;
       trace_pop[selected]<=1;response<={8'ha5,8'h00,16'b0,trace_data[selected][31:0]};end
     end
     8'h0c: begin
      if(!trace_snapshot_valid[selected]) response<={8'ha5,8'h08,48'b0};
      else response<={8'ha5,8'h00,16'b0,trace_snapshot[selected][63:32]};
     end
     8'h0d: begin
      if(running[selected] || start_cmd[selected]) response<={8'ha5,8'h01,48'b0};else invalidate_cmd[selected]<=1;
     end
     8'h0e: begin
      if(running[selected] || start_cmd[selected]) response<={8'ha5,8'h01,48'b0};
      else if(address!=0 || payload[31:3]!=0 || (!SHIFTER_SUPPORTED && payload[1]) ||
              (!RECEIVER_SUPPORTED && payload[2])) response<={8'ha5,8'h02,48'b0};
      else begin
       // Separate writes: Yosys mis-elaborates a concatenated LHS of indexed selects.
       receiver_config[selected]<=payload[2];
       shifter_config[selected]<=payload[1];
       l1_config[selected]<=payload[0];
      end
     end
     default: response<={8'ha5,8'h02,48'b0};
    endcase
   end
  end
 end
 wire _unused=&{ui_in[7:3],done,1'b0};
endmodule
`default_nettype wire

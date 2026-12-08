// SPDX-License-Identifier: Apache-2.0
// Control invariants, suitable for temporal induction. Data ordering is separate.
module fifo_control_formal #(parameter DEPTH=8)(input clk,input rst_n,input clear_i,input push_i,input pop_i);
  localparam W=$clog2(DEPTH+1);
  wire [7:0] data_o;wire empty_o,full_o;wire [W-1:0] level_o;
  pl_fifo #(.WIDTH(8),.DEPTH(DEPTH)) dut(.clk(clk),.rst_n(rst_n),.clear_i(clear_i),.push_i(push_i),.pop_i(pop_i),.data_i(8'd0),.data_o(data_o),.empty_o(empty_o),.full_o(full_o),.level_o(level_o));
  reg past_valid=0;
  wire push_ok=push_i&&!full_o,pop_ok=pop_i&&!empty_o;
  always @(posedge clk)begin
    past_valid<=1;
    if(!past_valid)assume(!rst_n);
    if(past_valid)begin
      assert(level_o<=DEPTH);
      assert(empty_o==(level_o==0));assert(full_o==(level_o==DEPTH));
      if(!$past(rst_n)||$past(clear_i))assert(level_o==0);
      else case({$past(push_ok),$past(pop_ok)})
        2'b10:assert(level_o==$past(level_o)+1'b1);
        2'b01:assert(level_o==$past(level_o)-1'b1);
        default:assert(level_o==$past(level_o));
      endcase
    end
  end
endmodule

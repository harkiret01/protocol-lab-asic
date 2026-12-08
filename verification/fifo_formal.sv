// SPDX-License-Identifier: Apache-2.0
// Bounded properties: occupancy, boundary semantics, and an arbitrary watched item.
module fifo_formal #(parameter DEPTH=4)(input clk,input rst_n,input clear_i,
  input push_i,input pop_i,input [7:0] data_i,input select_item,output tracked_pop_o);
  localparam W=$clog2(DEPTH+1);
  wire [7:0] data_o;wire empty_o,full_o;wire [W-1:0] level_o;
  pl_fifo #(.WIDTH(8),.DEPTH(DEPTH)) dut(.*);
  reg past_valid=0;
  reg tracked=0;
  reg [7:0] tracked_data;
  reg [W-1:0] ahead;
  wire accept_push=push_i&&!full_o,accept_pop=pop_i&&!empty_o;
  assign tracked_pop_o=rst_n&&!clear_i&&tracked&&accept_pop&&(ahead==0);
  always @(posedge clk)begin
    past_valid<=1;
    if(!past_valid)assume(!rst_n);
    if(past_valid)begin
      assert(level_o<=DEPTH);
      assert(empty_o==(level_o==0));
      assert(full_o==(level_o==DEPTH));
      if(!$past(rst_n)||$past(clear_i))assert(level_o==0);
      else begin
        case({$past(accept_push),$past(accept_pop)})
          2'b10:assert(level_o==$past(level_o)+1'b1);
          2'b01:assert(level_o==$past(level_o)-1'b1);
          default:assert(level_o==$past(level_o));
        endcase
        if(!$past(empty_o)&&!$past(accept_pop))assert(data_o==$past(data_o));
        if($past(empty_o)&&$past(accept_push))assert(data_o==$past(data_i));
      end
    end
    if(!rst_n||clear_i)tracked<=0;
    else begin
      if(!tracked && select_item && accept_push)begin
        tracked<=1;tracked_data<=data_i;ahead<=level_o-(accept_pop?1'b1:1'b0);
      end else if(tracked && accept_pop)begin
        if(ahead==0)begin assert(data_o==tracked_data);tracked<=0;end
        else ahead<=ahead-1'b1;
      end
      if(tracked)assert(ahead<level_o);
    end
  end
endmodule

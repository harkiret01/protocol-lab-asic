// SPDX-License-Identifier: Apache-2.0
// Wire-level peers/checkers independent of the program assembler and ISA model.
`timescale 1ns/1ps
`default_nettype none
module tb_protocols;
  localparam integer UART_TICKS=347;
  localparam real TICK_NS=25.0;
  reg clk=0; always #12.5 clk=~clk;
  reg rst_n=0,start=0,stop=0;
  reg [7:0] owner=0,od=0,peer_drive=0,peer_value=0;
  tri [7:0] bus;
  reg [7:0] sync1=8'hff,sync2=8'hff;
  reg [23:0] now=0;
  wire [7:0] addr;reg [31:0] imem[0:255],data=0;reg valid=0;
  wire [7:0] pins,oe,rx_data,fault;wire tx_pop,rx_push,running,done;
  reg [7:0] txbytes[0:31],rxbytes[0:31];integer txcount=0,txindex=0,rxcount=0;
  integer checks=0,cases=0,i,j,m,p,guard,failures=0;
  reg spi_enabled=0,i2c_enabled=0;
  reg uart_edges_enabled=0;realtime uart_edge_origin=0;
  integer uart_edge_pin=0;reg uart_last_level=1,expect_uart_silence=0;
  real uart_peer_period=UART_TICKS*TICK_NS;
  reg [7:0] spi_patterns[0:7];
  wire txvalid=(txindex<txcount);
  wire [7:0] txdata=txvalid?txbytes[txindex]:8'h00;
  pl_engine #(.IMEM_AW(8)) dut(.clk(clk),.rst_n(rst_n),.start_i(start),.stop_i(stop),.start_pc_i(8'd0),
    .owner_i(owner),.open_drain_i(od),.time_i(now),.pins_i(sync2),.imem_addr_o(addr),.imem_data_i(data),.imem_valid_i(valid),
    .tx_valid_i(txvalid),.tx_data_i(txdata),.tx_pop_o(tx_pop),.rx_full_i(1'b0),.rx_push_o(rx_push),.rx_data_o(rx_data),
    .pins_o(pins),.oe_o(oe),.running_o(running),.done_o(done),.fault_o(fault),
    .event_valid_o(),.event_kind_o(),.event_data_o(),.event_time_o());
  genvar g;generate for(g=0;g<8;g=g+1)begin: wires
    assign bus[g]=oe[g]?pins[g]:1'bz;
    assign bus[g]=peer_drive[g]?peer_value[g]:1'bz;
    pullup(bus[g]);
  end endgenerate
  always @(posedge clk) begin
    if(!rst_n) begin now<=0;sync1<=8'hff;sync2<=8'hff;end
    else begin now<=now+1'b1;sync1<=bus;sync2<=sync1;end
    data<=imem[addr];valid<=rst_n;
    if(rst_n && tx_pop) txindex<=txindex+1;
    if(rst_n && rx_push) begin rxbytes[rxcount]=rx_data;rxcount=rxcount+1;end
    if(rst_n && (^bus===1'bx)) $fatal(1,"electrical driver contention in digital model");
  end
  task step;begin @(posedge clk);#1;end endtask
  task check(input c,input [8*140-1:0] message);begin
    checks=checks+1;if(c!==1'b1)$fatal(1,"PROTOCOL: %0s case=%0d time=%0d fault=%0d",message,cases,now,fault);
  end endtask
  task fresh(input string filename,input [7:0] mask,input [7:0] openmask);begin
    @(negedge clk);rst_n=0;start=0;stop=0;peer_drive=0;peer_value=0;owner=mask;od=openmask;
    spi_enabled=0;i2c_enabled=0;uart_edges_enabled=0;expect_uart_silence=0;txcount=0;txindex=0;rxcount=0;
    for(i=0;i<256;i=i+1)imem[i]=0;
    $readmemh(filename,imem);
    repeat(4)step();@(negedge clk);rst_n=1;cases=cases+1;
  end endtask
  task launch;begin @(negedge clk);start=1;step();@(negedge clk);start=0;end endtask
  task finish_run(input [7:0] expected);begin
    guard=0;while(running && guard<500000)begin step();guard=guard+1;end
    check(!running,"program completes within test bound");check(fault==expected,"expected program fault");
  end endtask
  task uart_decode(input [7:0] expected,input integer pin_index);reg [7:0] decoded;integer k;begin
    @(negedge bus[pin_index]);uart_edge_pin=pin_index;uart_last_level=0;uart_edge_origin=$realtime;uart_edges_enabled=1;#(UART_TICKS*TICK_NS/2.0);
    check(bus[pin_index]===0,"UART start midpoint low");
    for(k=0;k<8;k=k+1)begin #(UART_TICKS*TICK_NS);decoded[k]=bus[pin_index];end
    #(UART_TICKS*TICK_NS);check(bus[pin_index]===1,"UART stop midpoint high");
    check(decoded===expected,"UART wire decoder recovers payload LSB-first");
    uart_edges_enabled=0;
  end endtask
  always @(bus)if(uart_edges_enabled && bus[uart_edge_pin]!==uart_last_level)begin
    check(($rtoi($realtime-uart_edge_origin)%(UART_TICKS*25))==0,"UART transitions lie on exact configured bit boundaries");
    uart_last_level=bus[uart_edge_pin];
  end
  always @(negedge bus[1])if(expect_uart_silence)$fatal(1,"unexpected UART response during rejected/timed-out request");
  task uart_drive(input [7:0] value,input integer phase_ns,input bad_stop,input false_start);integer k;begin
    peer_drive[0]=1;peer_value[0]=1;repeat(24)step();#(phase_ns);
    peer_value[0]=0;
    if(false_start)begin #(100*TICK_NS);peer_value[0]=1;#(12*UART_TICKS*TICK_NS);end
    else begin
      #(uart_peer_period);
      for(k=0;k<8;k=k+1)begin peer_value[0]=value[k];#(uart_peer_period);end
      peer_value[0]=!bad_stop;#(uart_peer_period);peer_value[0]=1;#(uart_peer_period);
    end
  end endtask

  integer spi_mode=0,spi_bits=0,spi_frames=0;
  reg [7:0] spi_expected=8'ha6,spi_reply=8'h3c,spi_decoded=0;
  always @(negedge bus[3]) if(spi_enabled)begin
    spi_bits=0;spi_decoded=0;peer_drive[2]=1;peer_value[2]=spi_reply[7];
  end
  always @(bus[0]) if(spi_enabled && !bus[3])begin
    // CPHA=0 samples the leading edge, CPHA=1 the trailing edge.
    if((bus[0] != (spi_mode>>1)) != (spi_mode&1))begin
      check(spi_bits<8,"SPI has no extra sample edges");
      check(bus[1]===spi_expected[7-spi_bits],"SPI MOSI valid on specified sample edge");
      spi_decoded={spi_decoded[6:0],bus[1]};spi_bits=spi_bits+1;
    end else if(spi_bits<8)begin
      #1;peer_value[2]=spi_reply[7-spi_bits];
    end
  end
  always @(posedge bus[3]) if(spi_enabled)begin
    check(spi_bits==8,"SPI CS encloses exactly eight bits");
    check(spi_decoded===spi_expected,"SPI complete byte matches");spi_frames=spi_frames+1;
  end

  reg i2c_inframe=0,i2c_nack=0,i2c_stretched=0,i2c_read_mode=0;
  integer i2c_bits=0,i2c_bytes=0,i2c_starts=0,i2c_stops=0,i2c_ackslots=0,i2c_nack_index=0;
  reg [7:0] i2c_shift=0,i2c_seen[0:7];
  realtime last_scl_rise=0,last_scl_fall=0,last_sda_change=0;
  realtime last_start=0;reg first_fall_after_start=0;
  real i2c_low_min=4700.0,i2c_high_min=4000.0,i2c_setup_min=250.0,i2c_period_min=10000.0;
  always @(bus[1]) if(i2c_enabled)begin
    if(bus[0]===1)begin
      if(bus[1]===0)begin
        if(i2c_starts>0)check($realtime-last_scl_rise>=(i2c_period_min==10000.0?4700.0:600.0),"I2C repeated START setup interval");
        last_start=$realtime;first_fall_after_start=1;
        i2c_inframe=1;i2c_bits=0;i2c_shift=0;i2c_starts=i2c_starts+1;
      end else begin
        check(i2c_inframe,"I2C STOP follows START");
        check($realtime-last_scl_rise>=i2c_high_min,"I2C STOP setup interval");
        check(i2c_bits<=1,"I2C STOP follows complete byte/ACK, allowing STOP preparation rise");
        i2c_inframe=0;i2c_stops=i2c_stops+1;
      end
    end
    last_sda_change=$realtime;
  end
  always @(posedge bus[0]) if(i2c_enabled && i2c_inframe)begin
    check($realtime-last_scl_fall>=i2c_low_min,"I2C SCL low minimum includes stretch");
    check($realtime-last_sda_change>=i2c_setup_min,"I2C data setup before SCL rise");
    if(last_scl_rise>0)check($realtime-last_scl_rise>=i2c_period_min,"I2C SCL maximum frequency");
    last_scl_rise=$realtime;
    if(i2c_bits<8)begin i2c_shift={i2c_shift[6:0],bus[1]};i2c_bits=i2c_bits+1;end
    else begin
      check(bus[1]===(i2c_read_mode && i2c_bytes>=3 ? 1'b1 : (i2c_nack && i2c_bytes==i2c_nack_index)),"I2C ACK/NACK observed from resolved bus");
      i2c_seen[i2c_bytes]=i2c_shift;i2c_bytes=i2c_bytes+1;i2c_ackslots=i2c_ackslots+1;i2c_bits=0;
    end
  end
  always @(negedge bus[0]) if(i2c_enabled && i2c_inframe)begin
    if(first_fall_after_start)begin check($realtime-last_start>=i2c_high_min,"I2C START hold interval");first_fall_after_start=0;end
    if(last_scl_rise>0)check($realtime-last_scl_rise>=i2c_high_min,"I2C high minimum measured from actual bus");
    last_scl_fall=$realtime;
    if(i2c_read_mode && i2c_bytes==3)peer_drive[1]=(i2c_bits<8 && !((8'h5a >> (7-i2c_bits))&1));
    else peer_drive[1]=(i2c_bits==8 && !(i2c_nack && i2c_bytes==i2c_nack_index));
    peer_value[1]=0;
    if(i2c_bits==3 && !i2c_stretched)begin
      i2c_stretched=1;peer_drive[0]=1;peer_value[0]=0;
      fork begin repeat(320)step();@(negedge clk);peer_drive[0]=0;end join_none
    end
  end

  task i2c_prepare(input integer speed,input read_mode,input nack);begin
    i2c_bits=0;i2c_bytes=0;i2c_starts=0;i2c_stops=0;i2c_ackslots=0;i2c_nack=nack;i2c_stretched=0;i2c_read_mode=read_mode;
    i2c_inframe=0;last_scl_rise=0;last_scl_fall=0;last_sda_change=0;first_fall_after_start=0;
    i2c_low_min=speed==100?4700.0:1300.0;i2c_high_min=speed==100?4000.0:600.0;
    i2c_setup_min=speed==100?250.0:100.0;i2c_period_min=speed==100?10000.0:2500.0;i2c_enabled=1;
  end endtask

  initial begin
    spi_patterns[0]=0;spi_patterns[1]=255;spi_patterns[2]=1;spi_patterns[3]=128;
    spi_patterns[4]=8'ha6;spi_patterns[5]=8'h5a;spi_patterns[6]=8'h55;spi_patterns[7]=8'haa;
    for(j=0;j<256;j=j+1)begin
      fresh("programs/uart_tx.hex",1,0);txbytes[0]=j;txcount=1;
      fork uart_decode(j,0);begin launch();finish_run(0);end join
      check(txindex==1,"UART TX consumes exactly one byte");
    end
    for(m=0;m<3;m=m+1)for(j=0;j<16;j=j+1)begin
      fresh("programs/uart_rx.hex",0,0);
      uart_peer_period=(m==0?340:m==1?347:354)*TICK_NS;
      fork uart_drive(j*17,j%25,0,0);begin launch();finish_run(0);end join
      check(rxcount==2 && rxbytes[0]==j*17 && rxbytes[1]==0,"UART RX returns data and valid status across phases");
    end
    uart_peer_period=UART_TICKS*TICK_NS;
    fresh("programs/uart_rx.hex",0,0);
    fork uart_drive(8'h5a,7,1,0);begin launch();finish_run(0);end join
    check(rxcount==2 && rxbytes[0]==8'h5a && rxbytes[1]==1,"UART RX detects invalid stop bit");
    fresh("programs/uart_rx.hex",0,0);
    fork uart_drive(0,11,0,1);begin launch();finish_run(0);end join
    check(rxcount==2 && rxbytes[1]==2,"UART RX rejects false start");

    for(m=0;m<4;m=m+1)for(p=0;p<8;p=p+1)begin
      fresh($sformatf("programs/spi_mode%0d.hex",m),8'h0b,0);spi_mode=m;spi_bits=0;spi_frames=0;spi_enabled=1;
      spi_expected=spi_patterns[p];spi_reply=spi_expected^8'h3c;
      txbytes[0]=spi_expected;txcount=1;launch();finish_run(0);spi_enabled=0;
      check(spi_frames==1,"SPI produced one selected transfer");
      check(rxcount==1 && rxbytes[0]==spi_reply,"SPI full duplex independent peer response");
    end

    for(m=0;m<2;m=m+1)begin
      fresh($sformatf("programs/i2c_write_%0dk.hex",m==0?100:400),3,3);
      txbytes[0]=8'ha0;txbytes[1]=8'h10;txbytes[2]=8'ha5;txcount=3;i2c_prepare(m==0?100:400,0,0);
      launch();finish_run(0);i2c_enabled=0;
      check(i2c_starts==1 && i2c_stops==1,"I2C explicit START and STOP");
      check(i2c_stretched && i2c_bytes==3 && i2c_ackslots==3,"I2C target stretched and acknowledged each byte");
      check(i2c_seen[0]==8'ha0 && i2c_seen[1]==8'h10 && i2c_seen[2]==8'ha5,"I2C independent byte decoder");
      check(rxcount==1 && rxbytes[0]==0,"I2C all-ACK status");
      for(j=0;j<3;j=j+1)begin
        fresh($sformatf("programs/i2c_write_%0dk.hex",m==0?100:400),3,3);i2c_nack_index=j;
        txbytes[0]=8'ha0;txbytes[1]=8'h10;txbytes[2]=8'ha5;txcount=3;i2c_prepare(m==0?100:400,0,1);
        launch();finish_run(0);i2c_enabled=0;
        check(i2c_bytes==j+1 && txindex==j+1 && i2c_stops==1 && rxcount==1 && rxbytes[0]==1,"I2C NACK at each byte terminates early with explicit STOP");
      end
      fresh($sformatf("programs/i2c_read_%0dk.hex",m==0?100:400),3,3);
      txbytes[0]=8'ha0;txbytes[1]=8'h10;txbytes[2]=8'ha1;txcount=3;i2c_prepare(m==0?100:400,1,0);
      launch();finish_run(0);i2c_enabled=0;
      check(i2c_starts==2 && i2c_stops==1 && i2c_bytes==4,"I2C repeated START followed by one read byte");
      check(i2c_seen[0]==8'ha0 && i2c_seen[1]==8'h10 && i2c_seen[2]==8'ha1,"I2C combined-format addressing");
      check(rxcount==2 && rxbytes[0]==8'h5a && rxbytes[1]==0,"I2C read peer data and success status");
    end
    fresh("programs/i2c_write_100k.hex",3,3);peer_drive=1;peer_value=0;
    launch();finish_run(4);check(oe==0 && rxcount==0 && txindex==0,"stuck SCL times out safely before consuming payload");

    // Autonomous programs receive and respond without a management host/TX FIFO.
    for(m=0;m<3;m=m+1)for(j=0;j<256;j=j+1)begin
      fresh(m==0?"programs/uart_echo.hex":m==1?"programs/uart_transform.hex":"programs/uart_addressed.hex",2,0);
      uart_peer_period=UART_TICKS*TICK_NS;
      fork
        uart_decode(m==0?j:(j^8'ha5),1);
        begin launch();finish_run(0);end
        begin
          if(m==2)uart_drive(8'h42,j%25,0,0);
          uart_drive(j,(j+7)%25,0,0);
        end
      join
      check(txcount==0 && txindex==0,"autonomous response requires no host-to-engine payload");
      check(rxcount==2 && rxbytes[0]==(m==0?j:(j^8'ha5)) && rxbytes[1]==0,"autonomous response payload/status match independent wire result");
    end
    for(m=0;m<3;m=m+1)for(p=0;p<2;p=p+1)for(j=0;j<3;j=j+1)begin
      fresh(m==0?"programs/uart_echo.hex":m==1?"programs/uart_transform.hex":"programs/uart_addressed.hex",2,0);
      uart_peer_period=(p==0?340:354)*TICK_NS;
      fork
        uart_decode(m==0?8'h5a:8'hff,1);
        begin launch();finish_run(0);end
        begin if(m==2)uart_drive(8'h42,j*12,0,0);uart_drive(8'h5a,j*12,0,0);end
      join
      check(rxcount==2 && rxbytes[0]==(m==0?8'h5a:8'hff) && rxbytes[1]==0 && txindex==0,"autonomous phase and peer-rate cases");
    end
    uart_peer_period=UART_TICKS*TICK_NS;
    for(j=0;j<4;j=j+1)begin
      fresh("programs/uart_addressed.hex",2,0);expect_uart_silence=1;
      fork uart_drive(j==0?0:j==1?8'h41:j==2?8'h43:8'hff,j*7,0,0);begin launch();finish_run(0);end join
      check(rxcount==1 && rxbytes[0]==8'he1 && txindex==0,"wrong address returns rejection status without wire reply");
      expect_uart_silence=0;
    end
    for(m=0;m<3;m=m+1)for(p=0;p<2;p=p+1)begin
      fresh(m==0?"programs/uart_echo.hex":m==1?"programs/uart_transform.hex":"programs/uart_addressed.hex",2,0);expect_uart_silence=1;
      fork uart_drive(8'h42,13,!p,p);begin launch();finish_run(0);end join
      check(rxcount==1 && rxbytes[0]==8'he2 && txindex==0,"framing/false-start errors never produce autonomous wire replies");
      expect_uart_silence=0;
    end
    fresh("programs/uart_addressed.hex",2,0);expect_uart_silence=1;
    fork begin uart_drive(8'h42,5,0,0);uart_drive(8'h99,17,1,0);end begin launch();finish_run(0);end join
    check(rxcount==1 && rxbytes[0]==8'he2,"addressed payload framing error is rejected");expect_uart_silence=0;
    for(m=0;m<3;m=m+1)begin
      fresh(m==0?"programs/uart_echo.hex":m==1?"programs/uart_transform.hex":"programs/uart_addressed.hex",2,0);expect_uart_silence=1;
      launch();finish_run(4);check(oe==0 && rxcount==0 && txindex==0,"autonomous idle timeout is finite and safe");expect_uart_silence=0;
    end
    fresh("programs/uart_addressed.hex",2,0);expect_uart_silence=1;
    fork uart_drive(8'h42,9,0,0);begin launch();finish_run(4);end join
    check(oe==0 && rxcount==0 && txindex==0,"missing addressed payload times out without a response");expect_uart_silence=0;
    $display("PASS tb_protocols cases=%0d checks=%0d",cases,checks);$finish;
  end
  initial begin #500000000;$fatal(1,"protocol watchdog");end
endmodule
`default_nettype wire

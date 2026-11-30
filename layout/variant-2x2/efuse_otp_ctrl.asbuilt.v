module efuse_otp_ctrl (busy,
    clk,
    dout,
    prog_en,
    prog_strobe,
    rd_en,
    rst,
    sense_en,
    sense_in,
    addr,
    col_sel,
    row_sel);
 output busy;
 input clk;
 output dout;
 input prog_en;
 output prog_strobe;
 input rd_en;
 input rst;
 output sense_en;
 input sense_in;
 input [1:0] addr;
 output [1:0] col_sel;
 output [1:0] row_sel;

 wire _000_;
 wire _001_;
 wire _002_;
 wire _003_;
 wire _004_;
 wire _005_;
 wire _006_;
 wire _007_;
 wire _008_;
 wire _009_;
 wire _010_;
 wire _011_;
 wire _012_;
 wire _013_;
 wire _014_;
 wire _015_;
 wire _016_;
 wire _017_;
 wire _018_;
 wire _019_;
 wire _020_;
 wire _021_;
 wire _022_;
 wire _023_;
 wire _024_;
 wire _025_;
 wire _026_;
 wire _027_;
 wire _028_;
 wire _029_;
 wire _030_;
 wire _031_;
 wire _032_;
 wire _033_;
 wire _034_;
 wire _035_;
 wire _036_;
 wire _037_;
 wire _038_;
 wire _039_;
 wire _040_;
 wire _041_;
 wire _042_;
 wire _043_;
 wire _044_;
 wire _045_;
 wire _046_;
 wire _047_;
 wire _048_;
 wire _049_;
 wire _050_;
 wire _051_;
 wire _052_;
 wire _053_;
 wire _054_;
 wire _055_;
 wire _056_;
 wire _057_;
 wire _058_;
 wire _059_;
 wire _060_;
 wire _061_;
 wire _062_;
 wire _063_;
 wire _064_;
 wire _065_;
 wire _066_;
 wire _067_;
 wire _068_;
 wire _069_;
 wire _070_;
 wire _071_;
 wire _072_;
 wire _073_;
 wire _074_;
 wire _075_;
 wire _076_;
 wire _077_;
 wire _078_;
 wire _079_;
 wire _080_;
 wire _081_;
 wire _082_;
 wire _083_;
 wire _084_;
 wire _085_;
 wire _086_;
 wire _087_;
 wire _088_;
 wire _089_;
 wire _090_;
 wire _091_;
 wire _092_;
 wire _093_;
 wire _094_;
 wire _095_;
 wire _096_;
 wire _097_;
 wire _098_;
 wire _099_;
 wire _100_;
 wire _101_;
 wire _102_;
 wire _103_;
 wire armed;
 wire prog_prev;
 wire prog_q;
 wire rd_prev;
 wire released;
 wire sense_q;
 wire clknet_0_clk;
 wire clknet_1_0__leaf_clk;
 wire clknet_1_1__leaf_clk;
 wire [6:0] cnt;
 wire [1:0] col_q;
 wire [1:0] row_q;
 wire [1:0] state;

 gf180mcu_fd_sc_mcu7t5v0__inv_1 _104_ (.I(rst),
    .ZN(_000_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _105_ (.I(col_q[0]),
    .ZN(_040_));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _106_ (.I(rst),
    .Z(_041_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _107_ (.A1(_040_),
    .A2(_041_),
    .ZN(col_sel[0]));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _108_ (.I(row_q[0]),
    .ZN(_042_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _109_ (.A1(_042_),
    .A2(_041_),
    .ZN(row_sel[0]));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _110_ (.A1(prog_q),
    .A2(_000_),
    .Z(prog_strobe));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _111_ (.I(row_q[1]),
    .ZN(_043_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _112_ (.A1(_043_),
    .A2(_041_),
    .ZN(row_sel[1]));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _113_ (.I(col_q[1]),
    .ZN(_044_));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _114_ (.I(rst),
    .Z(_045_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _115_ (.A1(_044_),
    .A2(_045_),
    .ZN(col_sel[1]));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _116_ (.A1(sense_q),
    .A2(_000_),
    .Z(sense_en));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _117_ (.A1(state[1]),
    .A2(state[0]),
    .ZN(_046_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _118_ (.A1(_041_),
    .A2(_046_),
    .ZN(busy));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _119_ (.I(rd_en),
    .ZN(_047_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _120_ (.A1(prog_en),
    .A2(armed),
    .ZN(_048_));
 gf180mcu_fd_sc_mcu7t5v0__oai221_1 _121_ (.A1(rd_prev),
    .A2(_047_),
    .B1(prog_prev),
    .B2(_048_),
    .C(_046_),
    .ZN(_049_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _122_ (.A1(_000_),
    .A2(_046_),
    .A3(_049_),
    .ZN(_050_));
 gf180mcu_fd_sc_mcu7t5v0__inv_1 _123_ (.I(state[1]),
    .ZN(_051_));
 gf180mcu_fd_sc_mcu7t5v0__or4_4 _124_ (.A1(cnt[1]),
    .A2(cnt[2]),
    .A3(cnt[3]),
    .A4(cnt[0]),
    .Z(_052_));
 gf180mcu_fd_sc_mcu7t5v0__nor4_4 _125_ (.A1(cnt[6]),
    .A2(cnt[4]),
    .A3(cnt[5]),
    .A4(_052_),
    .ZN(_053_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _126_ (.A1(_051_),
    .A2(_053_),
    .B(_049_),
    .ZN(_054_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _127_ (.A1(state[0]),
    .A2(_000_),
    .A3(_054_),
    .ZN(_055_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _128_ (.A1(_050_),
    .A2(_055_),
    .ZN(_003_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_2 _129_ (.A1(_051_),
    .A2(state[0]),
    .B(_054_),
    .ZN(_056_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _130_ (.I(addr[1]),
    .ZN(_057_));
 gf180mcu_fd_sc_mcu7t5v0__oai32_1 _131_ (.A1(_043_),
    .A2(_045_),
    .A3(_056_),
    .B1(_050_),
    .B2(_057_),
    .ZN(_004_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _132_ (.A1(_000_),
    .A2(_047_),
    .ZN(_005_));
 gf180mcu_fd_sc_mcu7t5v0__or4_4 _133_ (.A1(cnt[6]),
    .A2(cnt[4]),
    .A3(cnt[5]),
    .A4(_052_),
    .Z(_058_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _134_ (.A1(rd_prev),
    .A2(_047_),
    .B(_046_),
    .ZN(_059_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_4 _135_ (.A1(_051_),
    .A2(_058_),
    .B(_059_),
    .ZN(_060_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _136_ (.A1(cnt[0]),
    .A2(_060_),
    .ZN(_061_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _137_ (.A1(state[1]),
    .A2(cnt[0]),
    .ZN(_062_));
 gf180mcu_fd_sc_mcu7t5v0__oai211_1 _138_ (.A1(_051_),
    .A2(_058_),
    .B(_062_),
    .C(_059_),
    .ZN(_063_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _139_ (.A1(_061_),
    .A2(_063_),
    .B(_045_),
    .ZN(_006_));
 gf180mcu_fd_sc_mcu7t5v0__oai32_1 _140_ (.A1(_042_),
    .A2(_045_),
    .A3(_056_),
    .B1(_050_),
    .B2(addr[1]),
    .ZN(_007_));
 gf180mcu_fd_sc_mcu7t5v0__oai32_1 _141_ (.A1(_040_),
    .A2(_045_),
    .A3(_056_),
    .B1(_050_),
    .B2(addr[0]),
    .ZN(_008_));
 gf180mcu_fd_sc_mcu7t5v0__or3_1 _142_ (.A1(cnt[4]),
    .A2(cnt[5]),
    .A3(_052_),
    .Z(_064_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _143_ (.A1(cnt[4]),
    .A2(_052_),
    .B(cnt[5]),
    .ZN(_065_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _144_ (.A1(state[1]),
    .A2(_064_),
    .A3(_065_),
    .ZN(_066_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _145_ (.A1(state[1]),
    .A2(_053_),
    .B(_046_),
    .ZN(_067_));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _146_ (.A1(cnt[5]),
    .A2(_060_),
    .B1(_066_),
    .B2(_067_),
    .ZN(_068_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_2 _147_ (.A1(_041_),
    .A2(_068_),
    .ZN(_009_));
 gf180mcu_fd_sc_mcu7t5v0__xnor2_4 _148_ (.A1(cnt[4]),
    .A2(_052_),
    .ZN(_069_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_2 _149_ (.A1(_051_),
    .A2(_053_),
    .ZN(_070_));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _150_ (.A1(cnt[4]),
    .A2(_060_),
    .B1(_069_),
    .B2(_070_),
    .ZN(_020_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_2 _151_ (.A1(_041_),
    .A2(_020_),
    .ZN(_010_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_1 _152_ (.A1(cnt[1]),
    .A2(cnt[2]),
    .A3(cnt[0]),
    .B(cnt[3]),
    .ZN(_021_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _153_ (.A1(_052_),
    .A2(_021_),
    .ZN(_022_));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _154_ (.A1(cnt[3]),
    .A2(_060_),
    .B1(_022_),
    .B2(_070_),
    .ZN(_023_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_2 _155_ (.A1(_041_),
    .A2(_023_),
    .ZN(_011_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _156_ (.I(dout),
    .ZN(_024_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _157_ (.A1(state[1]),
    .A2(state[0]),
    .A3(_053_),
    .ZN(_025_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _158_ (.A1(sense_in),
    .A2(_025_),
    .B(_000_),
    .ZN(_026_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _159_ (.A1(_024_),
    .A2(_025_),
    .B(_026_),
    .ZN(_012_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _160_ (.A1(cnt[1]),
    .A2(cnt[0]),
    .ZN(_027_));
 gf180mcu_fd_sc_mcu7t5v0__xor2_1 _161_ (.A1(cnt[2]),
    .A2(_027_),
    .Z(_028_));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _162_ (.A1(cnt[2]),
    .A2(_060_),
    .B1(_028_),
    .B2(_070_),
    .ZN(_029_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_2 _163_ (.A1(_041_),
    .A2(_029_),
    .ZN(_013_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _164_ (.A1(_041_),
    .A2(_060_),
    .ZN(_014_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _165_ (.I(cnt[1]),
    .ZN(_030_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _166_ (.A1(_030_),
    .A2(cnt[0]),
    .ZN(_031_));
 gf180mcu_fd_sc_mcu7t5v0__aoi221_2 _167_ (.A1(_030_),
    .A2(_063_),
    .B1(_031_),
    .B2(_070_),
    .C(_045_),
    .ZN(_015_));
 gf180mcu_fd_sc_mcu7t5v0__or2_1 _168_ (.A1(_045_),
    .A2(prog_en),
    .Z(_016_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _169_ (.A1(rd_prev),
    .A2(_047_),
    .ZN(_032_));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _170_ (.A1(_046_),
    .A2(_032_),
    .B1(_025_),
    .B2(sense_q),
    .ZN(_033_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _171_ (.A1(_041_),
    .A2(_033_),
    .ZN(_017_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _172_ (.A1(_000_),
    .A2(released),
    .Z(_018_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _173_ (.A1(_051_),
    .A2(state[0]),
    .ZN(_034_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_1 _174_ (.A1(_051_),
    .A2(state[0]),
    .A3(_058_),
    .B(prog_strobe),
    .ZN(_035_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _175_ (.A1(_045_),
    .A2(_034_),
    .B(_035_),
    .ZN(_019_));
 gf180mcu_fd_sc_mcu7t5v0__nor3_1 _176_ (.A1(cnt[4]),
    .A2(cnt[5]),
    .A3(_052_),
    .ZN(_036_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _177_ (.A1(_051_),
    .A2(_036_),
    .B(_059_),
    .ZN(_037_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _178_ (.A1(cnt[6]),
    .A2(_000_),
    .A3(_037_),
    .ZN(_038_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _179_ (.A1(_045_),
    .A2(_034_),
    .B(_038_),
    .ZN(_001_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _180_ (.I(addr[0]),
    .ZN(_039_));
 gf180mcu_fd_sc_mcu7t5v0__oai32_1 _181_ (.A1(_044_),
    .A2(_045_),
    .A3(_056_),
    .B1(_050_),
    .B2(_039_),
    .ZN(_002_));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _182_ (.D(_003_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(state[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _183_ (.D(_014_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(state[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _184_ (.D(_012_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(dout));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _185_ (.D(_018_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(armed));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _186_ (.D(_017_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(sense_q));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _187_ (.D(_019_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(prog_q));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _188_ (.D(_006_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(cnt[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _189_ (.D(_015_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(cnt[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _190_ (.D(_013_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(cnt[2]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _191_ (.D(_011_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(cnt[3]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _192_ (.D(_010_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(cnt[4]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _193_ (.D(_009_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(cnt[5]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _194_ (.D(_001_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(cnt[6]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _195_ (.D(_008_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(col_q[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _196_ (.D(_002_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(col_q[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _197_ (.D(_007_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(row_q[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _198_ (.D(_004_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(row_q[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _199_ (.D(_005_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(rd_prev));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _200_ (.D(_016_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(prog_prev));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _201_ (.D(_000_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(released));
 gf180mcu_fd_sc_mcu7t5v0__tieh _202_ (.Z(_071_));
 gf180mcu_fd_sc_mcu7t5v0__tieh _203_ (.Z(_072_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _204_ (.ZN(_073_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _205_ (.ZN(_074_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _206_ (.ZN(_075_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _207_ (.ZN(_076_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _208_ (.ZN(_077_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _209_ (.ZN(_078_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _210_ (.ZN(_079_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _211_ (.ZN(_080_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _212_ (.ZN(_081_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _213_ (.ZN(_082_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _214_ (.ZN(_083_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _215_ (.ZN(_084_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _216_ (.ZN(_085_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _217_ (.ZN(_086_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _218_ (.ZN(_087_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _219_ (.ZN(_088_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _220_ (.ZN(_089_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _221_ (.ZN(_090_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _222_ (.ZN(_091_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _223_ (.ZN(_092_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _224_ (.ZN(_093_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _225_ (.ZN(_094_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _226_ (.ZN(_095_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _227_ (.ZN(_096_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _228_ (.ZN(_097_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _229_ (.ZN(_098_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _230_ (.ZN(_099_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _231_ (.ZN(_100_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _232_ (.ZN(_101_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _233_ (.ZN(_102_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _234_ (.ZN(_103_));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkbuf_0_clk (.I(clk),
    .Z(clknet_0_clk));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkbuf_1_0__f_clk (.I(clknet_0_clk),
    .Z(clknet_1_0__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkbuf_1_1__f_clk (.I(clknet_0_clk),
    .Z(clknet_1_1__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__inv_3 clkload0 (.I(clknet_1_0__leaf_clk));
endmodule

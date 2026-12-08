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
 input [5:0] addr;
 output [7:0] col_sel;
 output [7:0] row_sel;

 wire clknet_2_0__leaf_clk;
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
 wire clknet_2_2__leaf_clk;
 wire _058_;
 wire _059_;
 wire _060_;
 wire _061_;
 wire clknet_2_1__leaf_clk;
 wire clknet_0_clk;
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
 wire _104_;
 wire _105_;
 wire _106_;
 wire _107_;
 wire _108_;
 wire _109_;
 wire _110_;
 wire _111_;
 wire _112_;
 wire _113_;
 wire _114_;
 wire _115_;
 wire _116_;
 wire _117_;
 wire _118_;
 wire _119_;
 wire _120_;
 wire _121_;
 wire _122_;
 wire _123_;
 wire _124_;
 wire _125_;
 wire _126_;
 wire _127_;
 wire _128_;
 wire _129_;
 wire _130_;
 wire _131_;
 wire _132_;
 wire _133_;
 wire _134_;
 wire _135_;
 wire _136_;
 wire _137_;
 wire _138_;
 wire _139_;
 wire _140_;
 wire _141_;
 wire _142_;
 wire _143_;
 wire _144_;
 wire _145_;
 wire _146_;
 wire _147_;
 wire armed;
 wire prog_prev;
 wire prog_q;
 wire rd_prev;
 wire released;
 wire sense_q;
 wire clknet_2_3__leaf_clk;
 wire [6:0] cnt;
 wire [7:0] col_q;
 wire [7:0] row_q;
 wire [1:0] state;

 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _148_ (.I(rst),
    .ZN(_112_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _150_ (.A1(sense_q),
    .A2(_035_),
    .ZN(_036_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_2 _151_ (.A1(_056_),
    .A2(_088_),
    .A3(_092_),
    .B(_093_),
    .ZN(_013_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _152_ (.A1(addr[1]),
    .A2(_060_),
    .A3(_087_),
    .ZN(_094_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _153_ (.A1(_112_),
    .A2(col_q[3]),
    .Z(col_sel[3]));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _154_ (.A1(_056_),
    .A2(col_sel[3]),
    .ZN(_095_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _155_ (.A1(_056_),
    .A2(_094_),
    .B(_095_),
    .ZN(_012_));
 gf180mcu_fd_sc_mcu7t5v0__nor4_1 _156_ (.A1(addr[0]),
    .A2(addr[1]),
    .A3(_037_),
    .A4(_058_),
    .ZN(_096_));
 gf180mcu_fd_sc_mcu7t5v0__mux2_2 _157_ (.I0(_096_),
    .I1(col_sel[4]),
    .S(_056_),
    .Z(_011_));
 gf180mcu_fd_sc_mcu7t5v0__nor3_1 _158_ (.A1(addr[1]),
    .A2(_058_),
    .A3(_090_),
    .ZN(_097_));
 gf180mcu_fd_sc_mcu7t5v0__mux2_2 _159_ (.I0(_097_),
    .I1(col_sel[5]),
    .S(_056_),
    .Z(_010_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_2 _160_ (.A1(_056_),
    .A2(col_sel[6]),
    .ZN(_098_));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _161_ (.I(rst),
    .Z(_037_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_4 _162_ (.A1(_056_),
    .A2(_058_),
    .A3(_092_),
    .B(_098_),
    .ZN(_009_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _163_ (.A1(cnt[0]),
    .A2(_043_),
    .ZN(_099_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _164_ (.A1(_081_),
    .A2(_099_),
    .B(_037_),
    .ZN(_008_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _165_ (.A1(addr[5]),
    .A2(_070_),
    .ZN(_100_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _166_ (.I(_100_),
    .ZN(_101_));
 gf180mcu_fd_sc_mcu7t5v0__nor4_1 _167_ (.A1(_037_),
    .A2(addr[4]),
    .A3(addr[3]),
    .A4(_101_),
    .ZN(_102_));
 gf180mcu_fd_sc_mcu7t5v0__mux2_1 _168_ (.I0(_102_),
    .I1(row_sel[0]),
    .S(_056_),
    .Z(_007_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _169_ (.A1(_112_),
    .A2(_066_),
    .A3(addr[3]),
    .ZN(_103_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _170_ (.A1(_056_),
    .A2(row_sel[1]),
    .ZN(_104_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_2 _171_ (.A1(_056_),
    .A2(_101_),
    .A3(_103_),
    .B(_104_),
    .ZN(_006_));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 _172_ (.I(_037_),
    .Z(_038_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _173_ (.A1(_112_),
    .A2(addr[4]),
    .ZN(_105_));
 gf180mcu_fd_sc_mcu7t5v0__nor3_1 _174_ (.A1(addr[3]),
    .A2(_105_),
    .A3(_101_),
    .ZN(_106_));
 gf180mcu_fd_sc_mcu7t5v0__mux2_2 _175_ (.I0(_106_),
    .I1(row_sel[2]),
    .S(_056_),
    .Z(_005_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _176_ (.A1(addr[3]),
    .A2(_067_),
    .A3(_100_),
    .ZN(_107_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _177_ (.A1(_056_),
    .A2(row_sel[3]),
    .ZN(_108_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _178_ (.A1(_056_),
    .A2(_107_),
    .B(_108_),
    .ZN(_004_));
 gf180mcu_fd_sc_mcu7t5v0__nor4_1 _179_ (.A1(_037_),
    .A2(addr[4]),
    .A3(addr[3]),
    .A4(_065_),
    .ZN(_109_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _180_ (.A1(_112_),
    .A2(row_q[4]),
    .Z(row_sel[4]));
 gf180mcu_fd_sc_mcu7t5v0__mux2_1 _181_ (.I0(_109_),
    .I1(row_sel[4]),
    .S(_056_),
    .Z(_003_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _182_ (.A1(_056_),
    .A2(row_sel[5]),
    .ZN(_110_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _183_ (.A1(_032_),
    .A2(_036_),
    .B(_038_),
    .ZN(_031_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_2 _184_ (.A1(_056_),
    .A2(_065_),
    .A3(_103_),
    .B(_110_),
    .ZN(_002_));
 gf180mcu_fd_sc_mcu7t5v0__nor3_1 _185_ (.A1(addr[3]),
    .A2(_065_),
    .A3(_105_),
    .ZN(_111_));
 gf180mcu_fd_sc_mcu7t5v0__mux2_2 _186_ (.I0(_111_),
    .I1(row_sel[6]),
    .S(_056_),
    .Z(_001_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _187_ (.A1(_038_),
    .A2(_114_),
    .ZN(busy));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _188_ (.I(state[1]),
    .ZN(_039_));
 gf180mcu_fd_sc_mcu7t5v0__or3_2 _189_ (.A1(cnt[4]),
    .A2(cnt[5]),
    .A3(_033_),
    .Z(_040_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _190_ (.I(rd_en),
    .ZN(_041_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _191_ (.A1(_041_),
    .A2(rd_prev),
    .B(_114_),
    .ZN(_042_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_4 _192_ (.A1(cnt[6]),
    .A2(_039_),
    .A3(_040_),
    .B(_042_),
    .ZN(_043_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_2 _193_ (.A1(_039_),
    .A2(_034_),
    .ZN(_044_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _194_ (.A1(prog_q),
    .A2(_112_),
    .Z(prog_strobe));
 gf180mcu_fd_sc_mcu7t5v0__oai31_1 _195_ (.A1(cnt[2]),
    .A2(cnt[0]),
    .A3(cnt[1]),
    .B(cnt[3]),
    .ZN(_045_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _196_ (.A1(_033_),
    .A2(_045_),
    .ZN(_046_));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _197_ (.A1(cnt[3]),
    .A2(_043_),
    .B1(_044_),
    .B2(_046_),
    .ZN(_047_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _198_ (.A1(_038_),
    .A2(_047_),
    .ZN(_030_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _199_ (.A1(state[0]),
    .A2(_039_),
    .ZN(_048_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _200_ (.A1(state[1]),
    .A2(_034_),
    .ZN(_049_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _201_ (.A1(state[0]),
    .A2(_049_),
    .B(prog_strobe),
    .ZN(_050_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _202_ (.A1(_038_),
    .A2(_048_),
    .B(_050_),
    .ZN(_029_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _203_ (.A1(cnt[0]),
    .A2(cnt[1]),
    .ZN(_051_));
 gf180mcu_fd_sc_mcu7t5v0__xor2_1 _204_ (.A1(cnt[2]),
    .A2(_051_),
    .Z(_052_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _205_ (.A1(row_q[2]),
    .A2(_112_),
    .Z(row_sel[2]));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _206_ (.A1(cnt[2]),
    .A2(_043_),
    .B1(_044_),
    .B2(_052_),
    .ZN(_053_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _207_ (.A1(_038_),
    .A2(_053_),
    .ZN(_028_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _208_ (.A1(prog_en),
    .A2(armed),
    .ZN(_054_));
 gf180mcu_fd_sc_mcu7t5v0__oai221_1 _209_ (.A1(_041_),
    .A2(rd_prev),
    .B1(_054_),
    .B2(prog_prev),
    .C(_114_),
    .ZN(_055_));
 gf180mcu_fd_sc_mcu7t5v0__oai211_4 _210_ (.A1(_039_),
    .A2(_034_),
    .B(_048_),
    .C(_055_),
    .ZN(_056_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _212_ (.A1(addr[2]),
    .A2(_114_),
    .ZN(_058_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _213_ (.I(addr[0]),
    .ZN(_059_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _214_ (.A1(_059_),
    .A2(_037_),
    .ZN(_060_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _215_ (.A1(addr[1]),
    .A2(_060_),
    .ZN(_061_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _216_ (.I(rd_prev),
    .ZN(_113_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _219_ (.A1(_112_),
    .A2(col_q[7]),
    .Z(col_sel[7]));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _220_ (.A1(_056_),
    .A2(col_sel[7]),
    .ZN(_064_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_2 _221_ (.A1(_056_),
    .A2(_058_),
    .A3(_061_),
    .B(_064_),
    .ZN(_027_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _222_ (.A1(_112_),
    .A2(col_q[5]),
    .Z(col_sel[5]));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _223_ (.A1(addr[5]),
    .A2(_114_),
    .ZN(_065_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _224_ (.I(addr[4]),
    .ZN(_066_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _225_ (.A1(_037_),
    .A2(_066_),
    .ZN(_067_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _226_ (.A1(addr[3]),
    .A2(_067_),
    .ZN(_068_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _227_ (.A1(state[0]),
    .A2(state[1]),
    .ZN(_114_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _228_ (.A1(_112_),
    .A2(row_q[7]),
    .Z(row_sel[7]));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _229_ (.A1(_056_),
    .A2(row_sel[7]),
    .ZN(_069_));
 gf180mcu_fd_sc_mcu7t5v0__oai31_2 _230_ (.A1(_056_),
    .A2(_065_),
    .A3(_068_),
    .B(_069_),
    .ZN(_026_));
 gf180mcu_fd_sc_mcu7t5v0__or2_1 _231_ (.A1(state[0]),
    .A2(state[1]),
    .Z(_070_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _232_ (.A1(rd_en),
    .A2(_113_),
    .B(_070_),
    .ZN(_071_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _233_ (.A1(state[1]),
    .A2(_040_),
    .B(_071_),
    .ZN(_072_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _234_ (.A1(_112_),
    .A2(cnt[6]),
    .ZN(_073_));
 gf180mcu_fd_sc_mcu7t5v0__oai22_1 _235_ (.A1(_038_),
    .A2(_048_),
    .B1(_072_),
    .B2(_073_),
    .ZN(_025_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _236_ (.A1(_112_),
    .A2(col_q[4]),
    .Z(col_sel[4]));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _237_ (.A1(_112_),
    .A2(_041_),
    .ZN(_024_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _238_ (.A1(rd_en),
    .A2(_113_),
    .A3(_114_),
    .ZN(_032_));
 gf180mcu_fd_sc_mcu7t5v0__xnor2_1 _239_ (.A1(cnt[4]),
    .A2(_033_),
    .ZN(_074_));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _240_ (.A1(cnt[4]),
    .A2(_043_),
    .B1(_044_),
    .B2(_074_),
    .ZN(_075_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _241_ (.A1(_038_),
    .A2(_075_),
    .ZN(_023_));
 gf180mcu_fd_sc_mcu7t5v0__or2_1 _242_ (.A1(_037_),
    .A2(prog_en),
    .Z(_022_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _243_ (.A1(_112_),
    .A2(released),
    .Z(_021_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _244_ (.A1(_038_),
    .A2(_043_),
    .ZN(_020_));
 gf180mcu_fd_sc_mcu7t5v0__aoi22_1 _245_ (.A1(state[0]),
    .A2(_044_),
    .B1(_055_),
    .B2(_114_),
    .ZN(_076_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _246_ (.A1(_038_),
    .A2(_076_),
    .ZN(_019_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _247_ (.I(dout),
    .ZN(_077_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _248_ (.A1(sense_in),
    .A2(_035_),
    .B(_112_),
    .ZN(_078_));
 gf180mcu_fd_sc_mcu7t5v0__or4_4 _249_ (.A1(cnt[2]),
    .A2(cnt[3]),
    .A3(cnt[0]),
    .A4(cnt[1]),
    .Z(_033_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _250_ (.A1(_077_),
    .A2(_035_),
    .B(_078_),
    .ZN(_018_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _251_ (.A1(_112_),
    .A2(row_q[1]),
    .Z(row_sel[1]));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _252_ (.A1(_112_),
    .A2(row_q[5]),
    .Z(row_sel[5]));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _253_ (.I(cnt[1]),
    .ZN(_079_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _254_ (.A1(cnt[0]),
    .A2(state[1]),
    .ZN(_080_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _255_ (.A1(_049_),
    .A2(_042_),
    .A3(_080_),
    .ZN(_081_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _256_ (.A1(cnt[0]),
    .A2(_079_),
    .ZN(_082_));
 gf180mcu_fd_sc_mcu7t5v0__aoi221_1 _257_ (.A1(_079_),
    .A2(_081_),
    .B1(_082_),
    .B2(_044_),
    .C(_037_),
    .ZN(_017_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _258_ (.A1(cnt[5]),
    .A2(_071_),
    .ZN(_083_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _259_ (.A1(cnt[4]),
    .A2(_033_),
    .B(cnt[5]),
    .ZN(_084_));
 gf180mcu_fd_sc_mcu7t5v0__nor4_4 _260_ (.A1(cnt[4]),
    .A2(cnt[5]),
    .A3(cnt[6]),
    .A4(_033_),
    .ZN(_034_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _261_ (.A1(state[1]),
    .A2(_040_),
    .A3(_084_),
    .ZN(_085_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _262_ (.A1(_070_),
    .A2(_049_),
    .A3(_085_),
    .ZN(_086_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_1 _263_ (.A1(_083_),
    .A2(_086_),
    .B(_038_),
    .ZN(_016_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _264_ (.A1(_112_),
    .A2(row_q[6]),
    .Z(row_sel[6]));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _265_ (.A1(_112_),
    .A2(col_q[1]),
    .Z(col_sel[1]));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _266_ (.A1(_112_),
    .A2(col_q[6]),
    .Z(col_sel[6]));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _267_ (.A1(_112_),
    .A2(sense_q),
    .Z(sense_en));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _268_ (.A1(_112_),
    .A2(col_q[2]),
    .Z(col_sel[2]));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _269_ (.A1(_112_),
    .A2(row_q[0]),
    .Z(row_sel[0]));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _270_ (.A1(_112_),
    .A2(row_q[3]),
    .Z(row_sel[3]));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _271_ (.A1(state[0]),
    .A2(state[1]),
    .A3(_034_),
    .ZN(_035_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_1 _272_ (.A1(addr[2]),
    .A2(_070_),
    .ZN(_087_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _273_ (.I(_087_),
    .ZN(_088_));
 gf180mcu_fd_sc_mcu7t5v0__nor4_1 _274_ (.A1(addr[0]),
    .A2(addr[1]),
    .A3(_037_),
    .A4(_088_),
    .ZN(_089_));
 gf180mcu_fd_sc_mcu7t5v0__and2_1 _275_ (.A1(_112_),
    .A2(col_q[0]),
    .Z(col_sel[0]));
 gf180mcu_fd_sc_mcu7t5v0__mux2_1 _276_ (.I0(_089_),
    .I1(col_sel[0]),
    .S(_056_),
    .Z(_015_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _277_ (.A1(addr[0]),
    .A2(_112_),
    .ZN(_090_));
 gf180mcu_fd_sc_mcu7t5v0__nor3_1 _278_ (.A1(addr[1]),
    .A2(_090_),
    .A3(_088_),
    .ZN(_091_));
 gf180mcu_fd_sc_mcu7t5v0__mux2_1 _279_ (.I0(_091_),
    .I1(col_sel[1]),
    .S(_056_),
    .Z(_014_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _280_ (.A1(_059_),
    .A2(addr[1]),
    .A3(_112_),
    .ZN(_092_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _281_ (.A1(_056_),
    .A2(col_sel[2]),
    .ZN(_093_));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _282_ (.D(_031_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(sense_q));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _283_ (.D(_029_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(prog_q));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _284_ (.D(_015_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(col_q[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _285_ (.D(_014_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(col_q[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _286_ (.D(_013_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(col_q[2]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _287_ (.D(_012_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(col_q[3]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _288_ (.D(_011_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(col_q[4]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _289_ (.D(_010_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(col_q[5]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _290_ (.D(_009_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(col_q[6]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _291_ (.D(_027_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(col_q[7]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _292_ (.D(_007_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(row_q[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _293_ (.D(_006_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(row_q[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _294_ (.D(_005_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(row_q[2]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _295_ (.D(_004_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(row_q[3]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _296_ (.D(_003_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(row_q[4]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _297_ (.D(_002_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(row_q[5]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _298_ (.D(_001_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(row_q[6]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _299_ (.D(_026_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(row_q[7]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _300_ (.D(_008_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(cnt[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _301_ (.D(_017_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(cnt[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _302_ (.D(_028_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(cnt[2]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _303_ (.D(_030_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(cnt[3]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _304_ (.D(_023_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(cnt[4]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _305_ (.D(_016_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(cnt[5]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _306_ (.D(_025_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(cnt[6]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _307_ (.D(_024_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(rd_prev));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _308_ (.D(_022_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(prog_prev));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _309_ (.D(_021_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(armed));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _310_ (.D(_019_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(state[0]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _311_ (.D(_020_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(state[1]));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _312_ (.D(_018_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(dout));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _313_ (.D(_112_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(released));
 gf180mcu_fd_sc_mcu7t5v0__tieh _314_ (.Z(_115_));
 gf180mcu_fd_sc_mcu7t5v0__tieh _315_ (.Z(_116_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _316_ (.ZN(_117_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _317_ (.ZN(_118_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _318_ (.ZN(_119_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _319_ (.ZN(_120_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _320_ (.ZN(_121_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _321_ (.ZN(_122_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _322_ (.ZN(_123_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _323_ (.ZN(_124_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _324_ (.ZN(_125_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _325_ (.ZN(_126_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _326_ (.ZN(_127_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _327_ (.ZN(_128_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _328_ (.ZN(_129_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _329_ (.ZN(_130_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _330_ (.ZN(_131_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _331_ (.ZN(_132_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _332_ (.ZN(_133_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _333_ (.ZN(_134_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _334_ (.ZN(_135_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _335_ (.ZN(_136_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _336_ (.ZN(_137_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _337_ (.ZN(_138_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _338_ (.ZN(_139_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _339_ (.ZN(_140_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _340_ (.ZN(_141_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _341_ (.ZN(_142_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _342_ (.ZN(_143_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _343_ (.ZN(_144_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _344_ (.ZN(_145_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _345_ (.ZN(_146_));
 gf180mcu_fd_sc_mcu7t5v0__tiel _346_ (.ZN(_147_));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkbuf_0_clk (.I(clk),
    .Z(clknet_0_clk));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkbuf_2_0__f_clk (.I(clknet_0_clk),
    .Z(clknet_2_0__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkbuf_2_1__f_clk (.I(clknet_0_clk),
    .Z(clknet_2_1__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkbuf_2_2__f_clk (.I(clknet_0_clk),
    .Z(clknet_2_2__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkbuf_2_3__f_clk (.I(clknet_0_clk),
    .Z(clknet_2_3__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 clkload0 (.I(clknet_2_0__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__inv_3 clkload1 (.I(clknet_2_2__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__buf_4 clkload2 (.I(clknet_2_3__leaf_clk));
endmodule

// C++11 executable tests using a RAM-only UART. No serial ports or Wi-Fi.
#include <cassert>
#include <string>
#include <iostream>
#include <sstream>
#include "../src/servo_bus.h"
#include "../src/controller.h"

using std::string;
using std::to_string;
using std::cout;

#ifdef BM_RIGHT_SINGLE_THUMB
static_assert(hand::COUNT==5 && hand::ACTIVE==0x13 && !hand::PAIRED_THUMB,"BM5R2");
constexpr bool single=true;
#elif defined(BM_RIGHT_PAIR)
static_assert(hand::COUNT==6 && hand::ACTIVE==0x33 && !hand::PAIRED_THUMB,"BM4R2");
constexpr bool single=false;
#else
static_assert(hand::COUNT==6 && hand::ACTIVE==0x33 && hand::PAIRED_THUMB,"BM4L2");
constexpr bool single=false;
#endif
#ifdef BM_RIGHT_PAIR
constexpr bool independentRight=true;
#else
constexpr bool independentRight=false;
#endif
const string sixth=single?"-1":"1000";
const string target6=single?"-1":"980";

#ifdef BM_RIGHT_PAIR
// Corrupt one post-target sample only. The release reads must return the
// real RAM registers so that stale references in error messages are visible.
struct TestBus:ServoBus {
    int injectId=0,injectReg=0,injectValue=0;
    const char *read(int id,uint8_t reg,uint8_t width,uint8_t *bytes) {
        const char *why=ServoBus::read(id,reg,width,bytes);
        if (!why && id==injectId && reg==40 && width==27 && !Serial1.writes.empty() &&
            Serial1.writes.back().reg==41) {
            assert(injectReg>=40 && injectReg<=66);
            bytes[injectReg-40]=injectValue;
            injectId=0;
        }
        return why;
    }
};
#else
using TestBus=ServoBus;
#endif

struct Rig {
    TestBus uart;
    hand::Controller<TestBus> hand;
    uint32_t origin=0;
    Rig():hand(uart) { nowUs=1000000; Serial1=Wire(); }
    string cmd(const string &s) {
        char data[192];
        assert(s.size()<sizeof(data));
        strcpy(data,s.c_str());
        hand::Reply msg;
        hand.handle(data,msg);
        assert(msg.used>0 && msg.used==strlen(msg.text));
        return msg.text;
    }
    void expect(const string &s,const string &reply) {
        auto got=cmd(s);
        if (got!=reply) {
            std::cerr<<s<<" expected "<<reply<<" got "<<got<<"\n";
            abort();
        }
    }
    void ticks(int n) { for (int i=0;i<n;i++) { delay(1); hand.tick(true); } }
    void load() {
        expect("NEW aabbccdd","OK");
        expect("NEW aabbccdd","OK");
        for (int i:{1,2,5,6}) if (!single || i!=6)
            expect("AXIS aabbccdd "+to_string(i)+" 1000 950 1100 300 5 100 3","OK");
    }
    void arm(int n) {
        origin=millis()+1400;
        expect("ARM aabbccdd "+to_string(n)+" "+to_string(origin),"ARMED aabbccdd");
    }
    void go() {
        expect("GO aabbccdd","RUNNING aabbccdd");
        while (hand::delta(origin,millis())>0) {
            ticks(50);
            expect("GO aabbccdd","RUNNING aabbccdd");
        }
    }
};

static void capture() {
    Rig rig;
    rig.expect("SENSE","POSE 1000 1000 1000 1000 1000 1000 "+sixth);
    rig.expect("CAPTURE aabbccdd","CAPTURING aabbccdd");
    rig.hand.tick(true);
    Serial1.position(0,1050);
    Serial1.r[0][58]=5; // torque off but a person could be moving the linkage
    rig.ticks(20);
    rig.expect("FETCH aabbccdd 0","DATA aabbccdd 0 1000,1000,1000,1000,1000,1000,"+sixth+
        " 1020,1050,1000,1000,1000,1000,"+sixth);
    Serial1.damage=true;
    rig.ticks(40);
    rig.expect("FETCH aabbccdd 2","DATA aabbccdd 3 1060,1050,1000,1000,1000,1000,"+sixth);
    rig.expect("FETCH aabbccdd 4","DATA aabbccdd 4");
    rig.expect("FETCH aabbccdd 5","ERR future_sequence");
    rig.expect("NEW 12345678","ERR busy");
    rig.expect("STOP 00000000","ERR wrong_session");
    rig.expect("ARM aabbccdd 0 4000","ERR unexpected");
    for (int i=0;i<6;i++) {
        rig.ticks(1000);
        rig.cmd("FETCH aabbccdd 0");
    }
    // 304 scheduled frames, only the latest 256 are retained.
    string batch=rig.cmd("FETCH aabbccdd 0");
    assert(batch.find("DATA aabbccdd 48 1960,")==0);
    unsigned spaces=0;
    for (char c:batch) if (c==' ') ++spaces;
    assert(spaces==14); // 12 frames
    rig.ticks(2001);
    rig.expect("FETCH aabbccdd 0","ERR link_lost");
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    rig.expect("CAPTURE 12345678","CAPTURING 12345678");
    Serial1.r[0][58]=0;
    Serial1.r[2][40]=1;
    rig.ticks(25);
    rig.expect("FETCH 12345678 0","ERR not_released");
    rig.expect("SENSE","ERR not_released");
    assert(Serial1.writes.empty());
}
static void validation() {
    Rig rig;
    rig.expect("NEW zzcceeff","ERR arguments");
    rig.expect("NEW abbccdd","ERR arguments");
    rig.expect("CAPTURE eeeeeeee extra","ERR arguments");
    rig.load();
    rig.expect("AXIS aabbccdd 6 1000 950 1100 300 5 101 3","ERR axis_range");
    rig.expect("AT aabbccdd 1 10 110 1000 -1 -1 -1 -1 -1","ERR event_arguments");
    rig.expect("AT aabbccdd 0 10 110 1110 -1 -1 -1 -1 -1","ERR travel");
    rig.expect("AT aabbccdd 0 10 110 1100 -1 -1 -1 -1 -1","ERR motion_settings");
    rig.expect("AXIS aabbccdd 6 1000 900 1100 300 5 100 3",
               single?"ERR passive_target":"ERR home_range");
    rig.expect("AXIS aabbccdd 5 1000 895 1100 300 5 100 3","ERR home_range");
    rig.expect("AXIS aabbccdd 1 1000 587 1100 300 5 100 3","ERR home_range");
    rig.expect("AXIS aabbccdd 2 4093 4000 110 300 5 100 3","ERR home_range");
    rig.expect("AXIS aabbccdd 5 0 0 4095 300 5 100 3","ERR home_range");
    rig.expect("AXIS aabbccdd 3 1000 950 1100 300 5 100 3","ERR passive_target");
    rig.expect("AXIS aabbccdd 4 1000 950 1100 300 5 100 3","ERR passive_target");
    rig.expect("AT aabbccdd 0 10 110 -1 -1 1000 -1 -1 -1","ERR passive_target");
    rig.expect("AT aabbccdd 0 10 110 -1 -1 -1 1000 -1 -1","ERR passive_target");
    if (single) {
        rig.expect("AXIS aabbccdd 6 1000 950 1100 300 5 100 3","ERR passive_target");
        rig.expect("AT aabbccdd 0 10 110 -1 -1 -1 -1 -1 980","ERR passive_target");
        rig.expect("AT aabbccdd 0 10 110 1030 -1 -1 -1 1020 980","ERR passive_target");
    } else if (!independentRight) {
        rig.expect("AT aabbccdd 0 10 110 -1 -1 -1 -1 1020 -1","ERR thumb_pair");
        rig.expect("AT aabbccdd 0 10 110 -1 -1 -1 -1 -1 980","ERR thumb_pair");
    }
    rig.expect("AT aabbccdd 0 10 110 1030 -1 -1 -1 1020 "+target6,"OK");
    rig.expect("AT aabbccdd 0 10 110 1030 -1 -1 -1 1020 "+target6,"OK");
    rig.expect("AT aabbccdd 0 10 110 1031 -1 -1 -1 1020 "+target6,"ERR event_duplicate");
    rig.expect("AT aabbccdd 1 120 220 1000 -1 -1 -1 -1 -1","ERR overlap");
    rig.expect("ARM aabbccdd 1 1250","ERR arm_window");
    rig.expect("ARM aabbccdd 0 2950","ERR unexpected");
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    assert(Serial1.writes.empty());
}
static void playback() {
    Rig rig;
    nowUs=uint64_t(UINT32_MAX-700)*1000;
    rig.load();
    rig.expect("AT aabbccdd 0 0 200 1030 -1 -1 -1 1020 "+target6,"OK");
    rig.expect("AT aabbccdd 1 300 500 1000 -1 -1 -1 -1 -1","OK");
    rig.arm(2);
    rig.go();
    rig.ticks(40);
    assert(rig.cmd("STATE aabbccdd").find("STATE aabbccdd 1 ")==0);
    assert(Serial1.writes.back().at==rig.origin && Serial1.writes.back().mask==(single?17:49));
    rig.ticks(300);
    assert(Serial1.writes.back().at==rig.origin+300 && Serial1.writes.back().mask==1);
    assert(rig.cmd("STATE aabbccdd").find("STATE aabbccdd 2 ")==0);
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    Serial1.assertReleased();
    size_t writes=Serial1.writes.size();
    rig.expect("GO aabbccdd","ERR closed");
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    rig.expect("STATE aabbccdd","ERR closed");
    assert(Serial1.writes.size()==writes);
}
static void passive() {
    Rig rig;
    // The UART itself must reject even a bypass of the controller's parser.
    uint8_t data[6][7]={};
    for (int mask:{4,8,63}) {
        assert(!rig.uart.sync(40,1,mask,data));
        assert(!rig.uart.sync(41,7,mask,data));
        assert(!rig.uart.sync(48,2,mask,data));
    }
    assert(Serial1.writes.empty());
    Serial1.position(2,3518);
    Serial1.position(3,7);
    rig.load(); rig.arm(0); rig.go();
    assert(Serial1.r[2][40]==0 && Serial1.r[3][40]==0);
    auto a=Serial1.reads[2],b=Serial1.reads[3];
    rig.ticks(85);
    assert(Serial1.reads[2]>=a+4 && Serial1.reads[3]>=b+4);
    auto state=rig.cmd("STATE aabbccdd");
    assert(state.find(" 1000 1000 3518 7 1000 "+sixth)!=string::npos);
    Serial1.r[2][66]=1;
    rig.ticks(21);
    rig.expect("STATE aabbccdd","ERR not_stationary");
    Serial1.assertReleased();
    Serial1.r[2][66]=0;
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    for (auto w:Serial1.writes) assert(w.mask==hand::ACTIVE);
}
static void failures() {
    {
        // First in-tolerance sample after the deadline cannot erase lateness.
        Rig rig;
        rig.load();
        rig.expect("AT aabbccdd 0 0 100 1020 -1 -1 -1 -1 -1","OK");
        rig.arm(1);
        Serial1.stuck=true;
        rig.go();
        rig.ticks(175-hand::delta(millis(),rig.origin));
        assert(rig.cmd("STATE aabbccdd").find("STATE aabbccdd 1 ")==0);
        Serial1.position(0,1020);
        rig.ticks(21);
        rig.expect("STATE aabbccdd","ERR arrival_timeout");
        Serial1.assertReleased();
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        rig.expect("STATE aabbccdd","ERR arrival_timeout");
    }
    for (int passive:{2,3}) {
        Rig rig;
        rig.load();
        Serial1.r[passive][40]=1;
        rig.expect("ARM aabbccdd 0 2400","ERR not_released");
        assert(Serial1.writes.empty());
    }
    for (int passive:{2,3}) {
        Rig rig;
        rig.load(); rig.arm(0); rig.go();
        Serial1.r[passive][64]=1;
        rig.ticks(25);
        rig.expect("STATE aabbccdd","ERR alarm_or_unlocked");
        Serial1.assertReleased();
        Serial1.r[passive][64]=0;
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        for (auto w:Serial1.writes) assert(w.mask==hand::ACTIVE);
    }
    {
        Rig rig;
        rig.load();
        Serial1.r[4][5]=9;
        rig.expect("ARM aabbccdd 0 2400","ERR wrong_id");
        assert(Serial1.writes.empty());
    }
    {
        Rig rig;
        rig.load(); rig.arm(0);
        rig.ticks(451);
        rig.expect("STATE aabbccdd","ERR link_lost");
        Serial1.assertReleased();
        rig.expect("NEW 11111111","ERR locked");
    }
    {
        Rig rig;
        rig.load(); rig.arm(0);
        for (int i=0;i<13;i++) { rig.cmd("STATE aabbccdd"); rig.ticks(100); }
        rig.expect("STATE aabbccdd","ERR missing_go");
        Serial1.assertReleased();
    }
    {
        Rig rig;
        rig.load();
        rig.expect("AT aabbccdd 0 0 500 1030 -1 -1 -1 -1 -1","OK");
        rig.arm(1);
        Serial1.stuck=true;
        rig.go();
        Serial1.duty=100;
        rig.ticks(200);
        rig.expect("STATE aabbccdd","ERR sustained_output");
        Serial1.assertReleased();
    }
    {
        Rig rig;
        rig.load(); rig.arm(0); rig.go();
        Serial1.r[1][62]=46;
        rig.ticks(21);
        rig.expect("STATE aabbccdd","ERR voltage_or_temperature");
        Serial1.assertReleased();
    }
    {
        Rig rig;
        rig.load(); rig.arm(0); rig.go();
        Serial1.refuseRelease=true;
        rig.hand.tick(false);
        rig.expect("STOP aabbccdd","ERR release_unconfirmed");
        assert(Serial1.writes.back().reg==40);
        Serial1.refuseRelease=false;
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        Serial1.assertReleased();
    }
}
static void preflight() {
    for (int outside:{999,1101}) {
        Rig rig;
        rig.load();
        int home=outside==999?1000:1100;
        rig.expect("AXIS aabbccdd 1 "+to_string(home)+" 1000 1100 300 5 100 3","OK");
        Serial1.position(0,outside);
        rig.expect("ARM aabbccdd 0 2400","ERR start_or_limit");
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        assert(Serial1.writes.empty());
    }
    for (unsigned step:{4,5,6}) {
        // ID 1 drifts outside the soft limit after inspection, after the cap
        // write or just before explicit enable. The next write must be blocked.
        Rig rig;
        rig.load();
        rig.expect("AXIS aabbccdd 1 1000 1000 1100 300 5 100 3","OK");
        Serial1.autoEnable=false;
        Serial1.driftAtRead=step;
        rig.expect("ARM aabbccdd 0 2400",
            step==4?"ERR start_or_limit":step==5?"ERR preset_moved":
            independentRight?"ERR preset_unstable R1 limit range=1000..1100 "
                             "pos=999 start=1000 torque=0 load=0 speed=0 moving=0":
                             "ERR preset_unstable");
        if (step==4) assert(Serial1.writes.empty());
        if (step==5) for (auto w:Serial1.writes) assert(w.reg!=41);
        if (step==6) {
            unsigned switches=0;
            for (auto w:Serial1.writes) if (w.reg==40) ++switches;
            assert(switches==1); // Only the release, never an enable.
        }
        Serial1.assertReleased();
    }
}
#ifdef BM_RIGHT_PAIR
static void presetDiagnostic(int id,int reg,int value,const string &detail) {
    Rig rig;
    rig.load();
    rig.uart.injectId=id;
    rig.uart.injectReg=reg;
    rig.uart.injectValue=value;
    string error=rig.cmd("ARM aabbccdd 0 2400");
    assert(rig.uart.injectId==0);
    assert(error.find("ERR preset_unstable R"+to_string(id)+" "+detail)==0);
    assert(error.find(" start=1000 ")!=string::npos);
    assert(error.find(" moving=")!=string::npos);
    // 15 + 4 + 6 ms for preset and 5 + 4 ms for release. No extra wait.
    assert(millis()==1034);
    Serial1.assertReleased();
    assert(Serial1.writes.size()==4);
    for (const auto &w:Serial1.writes) assert(w.mask==0x33);
    assert(Serial1.writes[2].reg==40 && Serial1.writes[3].reg==48);
    rig.expect("STATE aabbccdd",error);
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    assert(rig.cmd("CHECK").find("CHECK 1 1,")==0);
    rig.expect("STATE aabbccdd",error);
    rig.expect("NEW 11223344","ERR locked");
}
static void presetDiagnostics() {
    presetDiagnostic(1,56,236,"drift tol=3 pos=1004 start=1000");
    presetDiagnostic(2,48,79,"cap reg48=79 expected=80");
    presetDiagnostic(5,40,2,"torque reg40=2 max=1");
    presetDiagnostic(6,60,112,"load reg60=112 max=111");
    presetDiagnostic(5,59,128,"speed reg58=32768 moving=0");
    presetDiagnostic(6,66,1,"moving reg66=1 speed=0");
    presetDiagnostic(3,40,1,"torque reg40=1 max=0");
    presetDiagnostic(4,58,1,"speed reg58=1 moving=0");
    const int command[]={5,232,3,0,0,150,0};
    for (int n=0;n<7;n++) {
        int mismatch=command[n]^1;
        presetDiagnostic(6,41+n,mismatch,"command reg"+to_string(41+n)+"="+
                         to_string(mismatch)+" expected="+to_string(command[n])+" ");
    }
    Rig rig;
    rig.load();
    rig.uart.injectId=2;
    rig.uart.injectReg=66;
    rig.uart.injectValue=1;
    Serial1.refuseRelease=true;
    rig.expect("ARM aabbccdd 0 2400","ERR release_unconfirmed");
    auto error=rig.cmd("STATE aabbccdd");
    assert(error.find("ERR preset_unstable R2 moving reg66=1 speed=0")==0);
    rig.expect("STOP aabbccdd","ERR release_unconfirmed");
    Serial1.refuseRelease=false;
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    Serial1.assertReleased();
    rig.expect("STATE aabbccdd",error);
}
#endif
static void terminalState() {
    for (int axis:{0,2}) {
        Rig rig;
        rig.load();
        Serial1.r[axis][40]=1;
        rig.expect("ARM aabbccdd 0 2400","ERR not_released");
        rig.expect("STOP aabbccdd","ERR release_unconfirmed");
        rig.expect("STATE aabbccdd","ERR not_released");
        assert(Serial1.writes.empty());
        Serial1.r[axis][40]=0;
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        rig.expect("STATE aabbccdd","ERR not_released");
        assert(Serial1.writes.empty());
    }
    {
        Rig rig;
        rig.load(); rig.arm(0); rig.go();
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        auto writes=Serial1.writes.size();
        Serial1.failReads=true;
        rig.expect("STOP aabbccdd","ERR release_unconfirmed");
        Serial1.failReads=false;
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        rig.expect("STATE aabbccdd","ERR release_unconfirmed");
        assert(Serial1.writes.size()==writes);
    }
    for (bool scan:{false,true}) {
        Rig rig;
        rig.load(); rig.arm(0); rig.go();
        assert(rig.cmd("STATE aabbccdd").find("STATE aabbccdd 0 ")==0);
        Serial1.r[1][62]=46;
        if (scan) rig.ticks(25);
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        Serial1.assertReleased();
        Serial1.r[1][62]=60;
        rig.expect("STATE aabbccdd","ERR voltage_or_temperature");
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        rig.expect("STATE aabbccdd","ERR voltage_or_temperature");
        rig.expect("NEW 11111111","ERR locked");
    }
    for (bool sent:{false,true}) {
        Rig rig;
        rig.load();
        rig.expect(sent?"AT aabbccdd 0 0 100 1020 -1 -1 -1 -1 -1":
                        "AT aabbccdd 0 500 600 1020 -1 -1 -1 -1 -1","OK");
        rig.arm(1);
        Serial1.stuck=true;
        rig.go();
        rig.ticks(150-hand::delta(millis(),rig.origin));
        assert(rig.cmd("STATE aabbccdd").find(sent?"STATE aabbccdd 1 ":"STATE aabbccdd 0 ")==0);
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        Serial1.assertReleased();
        rig.expect("STATE aabbccdd","ERR incomplete");
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        rig.expect("STATE aabbccdd","ERR incomplete");
    }
}
static void checkSnapshot() {
    Rig rig;
    const string row=",1000,60,27,0,4095,36,40,80,0,1000,1000,50,1,150,220";
    rig.expect("CHECK","CHECK 0 1"+row+" 2"+row+" 5"+row+(!single?" 6"+row:""));
    assert(Serial1.reads[2]>0 && Serial1.reads[3]>0);
    assert((Serial1.reads[5]>0)==!single);
    rig.expect("CHECK extra","ERR arguments");
    Serial1.r[0][40]=1;
    rig.expect("CHECK","ERR not_released");
    Serial1.r[0][40]=0;
    Serial1.r[1][66]=1;
    rig.expect("CHECK","ERR not_stationary");
    Serial1.r[1][66]=0;
    if (independentRight) {
        Serial1.r[5][40]=1;
        rig.expect("CHECK","ERR not_released");
        Serial1.r[5][40]=0;
    }
    assert(Serial1.writes.empty() && !rig.hand.busy());
    rig.load();
    rig.expect("CHECK","ERR busy");
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    assert(Serial1.writes.empty());
}
static void singleThumb() {
    Rig rig;
    uint8_t data[6][7]={};
    assert(hand::match(rig.uart.read(6,40,1,data[0]),"read_range"));
    for (int mask:{32,48,51}) {
        assert(!rig.uart.sync(40,1,mask,data));
        assert(!rig.uart.sync(41,7,mask,data));
        assert(!rig.uart.sync(48,2,mask,data));
    }
    assert(Serial1.writes.empty());
    rig.load();
    rig.expect("CHECK","ERR busy");
    rig.expect("AT aabbccdd 0 0 200 -1 -1 -1 -1 980 -1","OK");
    rig.expect("AT aabbccdd 1 300 500 -1 -1 -1 -1 1020 -1","OK");
    rig.arm(2);
    rig.go();
    rig.ticks(40);
    assert(Serial1.writes.back().mask==16);
    assert(rig.cmd("STATE aabbccdd").find(" 1000 1000 1000 1000 980 -1")!=string::npos);
    rig.ticks(300);
    assert(Serial1.writes.back().mask==16);
    assert(rig.cmd("STATE aabbccdd").find(" 1000 1000 1000 1000 1020 -1")!=string::npos);
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    Serial1.assertReleased();
    assert(Serial1.reads[5]==0);
}
static void independentRightPlayback() {
    {
        Rig rig;
        rig.load();
        rig.expect("AT aabbccdd 0 0 200 1025 1010 -1 -1 1020 980","OK");
        rig.arm(1);
        rig.go();
        rig.ticks(40);
        unsigned commands=0;
        for (const auto &w:Serial1.writes) {
            assert(!(w.mask & 0x0c));
            if (w.reg==41 && w.at>=rig.origin) {
                assert(w.at==rig.origin && w.mask==0x33);
                ++commands;
            }
        }
        assert(commands==1);
        const string state=rig.cmd("STATE aabbccdd");
        assert(state.find("STATE aabbccdd 1 ")==0);
        assert(state.find(" 1025 1010 1000 1000 1020 980")!=string::npos);
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        rig.expect("STATE aabbccdd","ERR closed");
        Serial1.assertReleased();
        const auto &off=Serial1.writes[Serial1.writes.size()-2];
        assert(off.reg==40 && off.mask==0x33);
    }
    {
        Rig rig;
        rig.load();
        Serial1.r[5][19]=0;
        rig.expect("ARM aabbccdd 0 2400","ERR protection");
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        assert(Serial1.writes.empty());
    }
    {
        Rig rig;
        rig.load();
        rig.expect("AT aabbccdd 0 0 200 -1 -1 -1 -1 1020 -1","OK");
        rig.expect("AT aabbccdd 1 300 500 -1 -1 -1 -1 -1 980","OK");
        rig.expect("AT aabbccdd 2 600 800 -1 -1 -1 -1 1000 1000","OK");
        rig.arm(3);
        rig.go();
        rig.ticks(40);
        assert(Serial1.writes.back().mask==0x10);
        assert(rig.cmd("STATE aabbccdd").find(" 1000 1000 1000 1000 1020 1000")!=string::npos);
        rig.ticks(300);
        assert(Serial1.writes.back().mask==0x20);
        assert(rig.cmd("STATE aabbccdd").find(" 1000 1000 1000 1000 1020 980")!=string::npos);
        rig.ticks(300);
        assert(Serial1.writes.back().mask==0x30);
        assert(rig.cmd("STATE aabbccdd").find(" 1000 1000 1000 1000 1000 1000")!=string::npos);
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        rig.expect("STATE aabbccdd","ERR closed");
        Serial1.assertReleased();
    }
}
static void thumbProtection() {
    {
        Rig rig;
        rig.load();
        rig.expect("AT aabbccdd 0 200 400 -1 -1 -1 -1 1020 980","OK");
        rig.arm(1);
        rig.go();
        rig.ticks(200-hand::delta(millis(),rig.origin));
        assert(Serial1.writes.back().mask==0x30);
        Serial1.position(5,1000); // Joint 6 lags behind joint 5.
        rig.ticks(41);
        if (independentRight) {
            assert(rig.cmd("STATE aabbccdd").find("STATE aabbccdd 1 ")==0);
            rig.ticks(270);
            rig.expect("STATE aabbccdd","ERR arrival_timeout");
        } else rig.expect("STATE aabbccdd","ERR thumb_mismatch");
        Serial1.assertReleased();
        rig.expect("STOP aabbccdd","STOPPED aabbccdd");
        if (independentRight) assert(rig.cmd("CHECK").find("CHECK 1 1,")==0);
        rig.expect("NEW 11223344","ERR locked");
    }
}
#ifdef BM_SCORE_BENCH
static void scoreBench() {
    Rig rig;
    rig.expect("NEW aabbccdd","OK");
    rig.expect("AXIS aabbccdd 1 1000 992 2544 1200 5 32 3","ERR home_range");
    rig.expect("BENCH135 aabbccdd","ERR session_type");
    rig.expect("STOP aabbccdd","STOPPED aabbccdd");
    rig.expect("BENCH135 1234abcd","OK");
    rig.expect("NEW 1234abcd","ERR session_type");
    rig.expect("AXIS 1234abcd 2 4083 4075 4095 1200 5 32 3","ERR bench_range");
    rig.expect("AXIS 1234abcd 2 1000 999 2544 1200 5 32 3","ERR bench_range");
    rig.expect("AXIS 1234abcd 3 1000 992 2544 1200 5 32 3","ERR passive_target");
    for (int i:{1,2,5,6})
        rig.expect("AXIS 1234abcd "+to_string(i)+" 1000 992 2544 1200 5 32 3","OK");
    rig.expect("ARM135 1234abcd 0 2400","ERR bench_empty");
    rig.expect("AT 1234abcd 0 0 1400 2536 -1 -1 -1 -1 -1","ERR bench_waypoint");
    rig.expect("AT 1234abcd 0 0 700 1768 1768 -1 -1 1768 1768","OK");
    rig.expect("ARM135 1234abcd 1 2400","ERR bench_incomplete");
    rig.expect("AT 1234abcd 1 800 1500 2536 2536 -1 -1 2536 2536","ERR bench_settle");
    rig.expect("AT 1234abcd 1 900 1600 2536 2536 -1 -1 2536 2536","OK");
    rig.expect("AT 1234abcd 2 1800 2500 1768 1768 -1 -1 1768 1768","OK");
    rig.expect("AT 1234abcd 3 2700 3400 1000 1000 -1 -1 1000 1000","OK");
    rig.expect("ARM 1234abcd 4 2400","ERR unexpected");
    assert(Serial1.writes.empty());
    rig.expect("ARM135 1234abcd 4 2400","ARMED 1234abcd");
    rig.expect("GO 1234abcd","ERR unexpected");
    rig.expect("GO135 1234abcd","RUNNING 1234abcd");
    for(int n=0;n<50;n++) {
        rig.ticks(100);
        assert(rig.cmd("STATE 1234abcd").find("STATE 1234abcd ")==0);
        const int elapsed=hand::delta(millis(),2400);
        if(elapsed>=0) {
            int pos=elapsed<900?1768:elapsed<1800?2536:elapsed<2700?1768:1000;
            for(int i:{0,1,4,5}) assert(hand::word(&Serial1.r[i][56])==pos);
        }
    }
    rig.expect("STOP 1234abcd","STOPPED 1234abcd");
    rig.expect("STATE 1234abcd","ERR closed");
    Serial1.assertReleased();
    rig.expect("NEW 11111111","OK");
    rig.expect("AXIS 11111111 1 1000 992 2544 1200 5 32 3","ERR home_range");
    rig.expect("STOP 11111111","STOPPED 11111111");
}
#endif
int main() {
#ifdef BM_SCORE_BENCH
    assert(hand::match(hand::CAPS,independentRight?"BM6R 50":"BM6L 50"));
    scoreBench();
#else
    assert(hand::match(hand::CAPS,single?"BM5R2 50":independentRight?"BM4R2 50":"BM4L2 50"));
#endif
    capture(); validation(); playback(); passive(); failures();
    preflight(); terminalState();
#ifdef BM_RIGHT_PAIR
    presetDiagnostics();
#endif
#ifdef BM_SCORE_BENCH
    checkSnapshot();
#else
    if (single || independentRight) checkSnapshot();
    else {
        Rig rig;
        rig.expect("CHECK","ERR arguments");
    }
#endif
    if (single) singleThumb();
    if (independentRight) independentRightPlayback();
    if (!single) thumbProtection();
    cout<<"PASS "<<hand::CAPS<<": read-only capture, gaps, queue checks, rollover scheduling, "
        <<(single?"single thumb, ID 6 never addressed":
           independentRight?"independent and simultaneous thumb joints":"paired thumbs")
        <<", IDs 3/4 never written, soft limits, terminal state, watchdog and confirmed release\n";
}

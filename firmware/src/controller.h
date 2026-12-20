#pragma once

// Platform-independent, single-owner state machine. All times are board
// milliseconds. Only ARM enters the motor write path. RUN requires GO.
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdarg.h>
#include "channels.h"

namespace hand {

constexpr unsigned PERIOD = 20, HISTORY = 256, LIMIT = 512;
constexpr uint32_t LEASE = 450;
inline int delta(uint32_t a, uint32_t b) { return int32_t(a-b); }
inline int lesser(int a,int b) { return a<b ? a : b; }
inline int word(const uint8_t *p) { return p[0] + 256*p[1]; }
inline void encode(uint8_t *p,int n) { p[0]=n; p[1]=n>>8; }
inline bool match(const char *a,const char *b) { return a && b && !strcmp(a,b); }

struct Reply {
    char text[720];
    unsigned used=0;
    void append(const char *fmt,...) {
        va_list args;
        va_start(args,fmt);
        int n=vsnprintf(text+used,sizeof(text)-used,fmt,args);
        va_end(args);
        if (n>=0 && unsigned(n)<sizeof(text)-used) used+=n;
        else used=snprintf(text,sizeof(text),"ERR response_size");
    }
    void error(const char *why) { used=0; append("ERR %s",why); }
};

struct Fields {
    char *save=nullptr;
    char *values[16]={};
    unsigned count=0;
    explicit Fields(char *line) {
        for (char *v=strtok_r(line," ",&save);v;v=strtok_r(nullptr," ",&save)) {
            if (count==16) { count=0; return; }
            values[count++]=v;
        }
    }
    bool number(unsigned i,int64_t lo,int64_t hi,int64_t &n) const {
        if (i>=count) return false;
        const char *p=values[i];
        if (lo<0 && match(p,"-1")) { n=-1; return true; }
        n=0;
        while (*p) {
            if (*p<'0' || *p>'9') return false;
            n=10*n+*p++-'0';
            if (n>hi) return false;
        }
        return n>=lo;
    }
    bool validId() const {
        return count>=2 && strlen(values[1])==8 && strspn(values[1],"0123456789abcdef")==8;
    }
};

struct Sample { uint32_t index,ms; int16_t pos[6]; };
struct Event { uint32_t send,due; int16_t position[6]; };
struct Axis {
    int home,lo,hi,speed,acc,cap,tol;
    int target;
    uint32_t lastDue;
};

struct Servo {
    uint8_t reg[87];
    int pos() const { return word(reg+56); }
    bool within(const Axis &a) const { return a.lo<=pos() && pos()<=a.hi; }
    bool still() const { return !word(reg+58) && !reg[66]; }
    int load() const { return word(reg+60)&1023; }
    int original,applied;
    uint8_t command[7];
    int goal,start,best,checkpoint;
    uint32_t due,progress,highSince;
    bool high,pending;

    const char *health() const {
        if (reg[64] || reg[65] || reg[55]!=1) return "alarm_or_unlocked";
        if (reg[62]<50 || reg[62]>65 || reg[62]<=reg[15] || reg[62]>=reg[14] ||
            reg[63]>=50 || reg[63]>=reg[13]) return "voltage_or_temperature";
        if (pos()<word(reg+9) || pos()>word(reg+11)) return "hardware_limit";
        return nullptr;
    }
    const char *identify() const {
        if (reg[2]!=0 || reg[3]!=9 || reg[4]!=2 || reg[6]!=0 ||
            reg[18]!=108 || reg[33]!=0 || reg[30]!=1 ||
            word(reg+9)>=word(reg+11) || word(reg+11)>4095) return "model_or_mode";
        return nullptr;
    }
    const char *driveChecks(const Axis &a) {
        original=word(reg+48);
        if ((reg[19]&36)!=36 || !reg[35] || !reg[36] || reg[36]>100) return "protection";
        if (a.lo<word(reg+9) || a.hi>word(reg+11) || !within(a) || !still() ||
            abs(pos()-a.home)>lesser(a.tol,4)) return "start_or_limit";
        if (reg[82]!=50 || !reg[83] || reg[83]*50>lesser(150,a.speed) ||
            reg[84]>160 || reg[84]*50<a.speed || !reg[85] || reg[85]>254 ||
            a.acc>reg[85]) return "motion_settings";
        if (original>word(reg+16) || word(reg+16)>1000 || a.cap>original ||
            lesser(a.cap,80)<reg[24]) return "output_limit";
        return nullptr;
    }
    void target(int p,int speed,int acc,uint32_t deadline,uint32_t now) {
        command[0]=acc;
        encode(command+1,p); encode(command+3,0); encode(command+5,speed);
        start=pos(); goal=p;
        best=checkpoint=abs(p-start);
        due=deadline; progress=now;
        pending=true;
    }
    const char *monitor(const Axis &a,uint32_t now) {
        if (reg[40]!=1 || word(reg+48)!=applied ||
            memcmp(reg+41,command,7)) return "drive_readback";
        if (!within(a)) return "software_limit";
        int error=abs(pos()-goal);
        if (error>best+32 || pos()<lesser(start,goal)-32 ||
            pos()>lesser(start,goal)+abs(start-goal)+32) return "off_path";
        best=lesser(error,best);
        if (error<=a.tol || error<=checkpoint-4) {
            progress=now; checkpoint=error;
        }
        if (load()>=lesser(applied,reg[36]*10)) {
            if (!high) { high=true; highSince=now; }
            if (now-highSince>=uint32_t(lesser(200,reg[35]*10)) ||
                (now-highSince>=100 && now-progress>=120)) return "sustained_output";
        } else high=false;
        if (now-progress>=380) return "no_progress";
        // The sample that confirms arrival must itself be in the time window.
        if (pending && delta(now,due)>75) return "arrival_timeout";
        if (pending && error<=a.tol && still()) pending=false;
        if (!pending && error>a.tol) return "hold_error";
        return nullptr;
    }
};

enum Phase { Idle, Capture, Loading, Armed, Running };

// HAL supplies now(), sleep(ms), read(id,reg,width,dest), sync(reg,width,mask,data).
template<class HAL>
class Controller {
    HAL &hw;
    Phase phase=Idle;
    char id[9]={};
    const char *fault=nullptr;
    bool locked=false, dirty=false, driveSession=false;
    // Only BENCH135 sessions can use the two-waypoint stroke. No actuator
    // EEPROM, hardware limits, offset or operating mode is ever changed.
    bool bench135=false;
    static constexpr int halfStroke=768, fullStroke=1536;
    uint32_t pulse=0, origin=0, nextScan=0;
    Servo servos[6]={};
    Sample history[HISTORY]={};
    uint32_t next=0;
    unsigned misses=0;
    Axis axes[6]={};
    uint8_t configured=0;
    Event events[LIMIT];
    unsigned total=0, sent=0, skewCount=0;
    Sample last={};

#ifdef BM_RIGHT_PAIR
    // Release refreshes the live registers. Preserve the failed readback and
    // format it only after attempting torque-off, without another bus read.
    Servo presetSnapshot={};
    int presetIndex=0, presetStart=0;
    char presetMessage[192]={};

    const char *describePreset() {
        const Servo &s=presetSnapshot;
        const Axis &a=axes[presetIndex];
        const bool active=driven(presetIndex);
        const int speed=word(s.reg+58), cap=word(s.reg+48);
        char reason[64];
        if (active && !s.within(a))
            snprintf(reason,sizeof(reason),"limit range=%d..%d",a.lo,a.hi);
        else if (active && cap!=s.applied)
            snprintf(reason,sizeof(reason),"cap reg48=%d expected=%d",cap,s.applied);
        else if (active && memcmp(s.reg+41,s.command,7)) {
            int n=0;
            while (n<6 && s.reg[41+n]==s.command[n]) ++n;
            snprintf(reason,sizeof(reason),"command reg%d=%d expected=%d",
                     41+n,s.reg[41+n],s.command[n]);
        } else if (active && abs(s.pos()-presetStart)>lesser(4,a.tol))
            snprintf(reason,sizeof(reason),"drift tol=%d",lesser(4,a.tol));
        else if (s.reg[40]>(active?1:0))
            snprintf(reason,sizeof(reason),"torque reg40=%d max=%d",s.reg[40],active?1:0);
        else if (active && s.load()>=112)
            snprintf(reason,sizeof(reason),"load reg60=%d max=111",s.load());
        else if (speed)
            snprintf(reason,sizeof(reason),"speed reg58=%d moving=%d",speed,s.reg[66]);
        else
            snprintf(reason,sizeof(reason),"moving reg66=%d speed=0",s.reg[66]);
        snprintf(presetMessage,sizeof(presetMessage),
                 "preset_unstable R%d %s pos=%d start=%d torque=%d load=%d speed=%d moving=%d",
                 presetIndex+1,reason,s.pos(),presetStart,s.reg[40],s.load(),speed,s.reg[66]);
        return presetMessage;
    }
#endif
    const char *unstable(int i,int initial) {
#ifdef BM_RIGHT_PAIR
        presetIndex=i;
        presetSnapshot=servos[i];
        presetStart=driven(i)?presetSnapshot.start:initial;
#else
        (void)i; (void)initial;
#endif
        return "preset_unstable";
    }

    const char *scan(bool drive,bool requireStill=false) {
        uint32_t before=hw.now();
        for (int i=0;i<COUNT;i++) {
            Servo &s=servos[i];
            const char *why=hw.read(i+1,40,27,s.reg+40);
            if (why) return why;
            if ((why=s.health())) return why;
            if ((!drive || !driven(i)) && s.reg[40]) return "not_released";
            if ((requireStill || (drive && !driven(i))) && !s.still()) return "not_stationary";
            if (drive && driven(i) && (why=s.monitor(axes[i],hw.now()))) return why;
        }
        uint32_t elapsed=hw.now()-before;
        if (elapsed>=PERIOD) return "scan_slow";
        last.ms=before+elapsed/2;
        for (int i=0;i<6;i++) last.pos[i]=i<COUNT?servos[i].pos():-1;
        if (drive && PAIRED_THUMB) {
            const Servo &a=servos[4],&b=servos[5];
            int da=a.goal-a.start, db=b.goal-b.start;
            if (abs(da)>2*axes[4].tol && abs(db)>2*axes[5].tol) {
                float diff=float(a.pos()-a.start)/da-float(b.pos()-b.start)/db;
                float allowance=float(axes[4].tol)/abs(da)+float(axes[5].tol)/abs(db);
                if (allowance<0.30f) allowance=0.30f;
                skewCount=(diff>allowance || diff< -allowance)?skewCount+1:0;
                if (skewCount>=2) return "thumb_mismatch";
            }
        }
        return nullptr;
    }
    const char *inspect(bool drive,bool stationary) {
        skewCount=0;
        for (int i=0;i<COUNT;i++) {
            Servo &s=servos[i];
            const char *why=hw.read(i+1,0,40,s.reg);
            if (why) return why;
            if (s.reg[5]!=i+1) return "wrong_id";
            if ((why=s.identify())) return why;
            if (drive && driven(i) && (why=hw.read(i+1,80,7,s.reg+80))) return why;
        }
        const char *why=scan(false,stationary);
        if (!why && drive) {
            for (int i=0;i<COUNT;i++) if (driven(i) && (why=servos[i].driveChecks(axes[i]))) return why;
        }
        return why;
    }
    void appendPose(Reply &out) const {
        out.append(" %lu",(unsigned long)last.ms);
        for (int p:last.pos) out.append(" %d",p);
    }
    void capture() {
        uint32_t now=hw.now();
        if (delta(now,nextScan)<0) return;
        // Keep missing periods visible to the receiver. Never synthesize a pose.
        uint32_t skip=(now-nextScan)/PERIOD;
        next+=skip;
        nextScan+=(skip+1)*PERIOD;
        const char *why=scan(false);
        if (why) {
            ++next;
            if ((match(why,"uart_timeout") || match(why,"uart_packet") || match(why,"scan_slow"))
                && ++misses<=2) return;
            stop(why);
            return;
        }
        misses=0;
        last.index=next++;
        history[last.index%HISTORY]=last;
    }
    void fetch(Reply &out,uint32_t seq) const {
        if (seq>next) { out.error("future_sequence"); return; }
        if (next>HISTORY && seq<next-HISTORY) seq=next-HISTORY;
        while (seq<next && history[seq%HISTORY].index!=seq) ++seq;
        out.append("DATA %s %lu",id,(unsigned long)seq);
        for (unsigned n=0;n<12 && seq<next;++seq,++n) {
            const Sample &f=history[seq%HISTORY];
            if (f.index!=seq) break;
            out.append(" %lu",(unsigned long)f.ms);
            for (int p:f.pos) out.append(",%d",p);
        }
    }
    bool limits(bool soft) {
        uint8_t data[6][7]={};
        for (int i=0;i<COUNT;i++) {
            if (!driven(i)) continue;
            int cap=soft?lesser(80,axes[i].cap):axes[i].cap;
            servos[i].applied=cap;
            encode(data[i],cap);
        }
        return hw.sync(48,2,ACTIVE,data);
    }
    bool targets(uint8_t mask) {
        uint8_t data[6][7]={};
        for (int i=0;i<COUNT;i++) if (driven(i)) memcpy(data[i],servos[i].command,7);
        return hw.sync(41,7,mask,data);
    }
    const char *prepare() {
        const char *why=inspect(true,true);
        if (why) return why;
        int start[6];
        for (int i=0;i<COUNT;i++) start[i]=servos[i].pos();
        hw.sleep(15);
        if ((why=scan(false,true))) return why;
        for (int i=0;i<COUNT;i++) {
            Servo &s=servos[i];
            Axis &a=axes[i];
            if (abs(s.pos()-start[i])>2) return "start_moved";
            if (!driven(i)) continue;
            if ((why=s.driveChecks(a))) return why;
            s.high=false;
            s.target(s.pos(),lesser(150,a.speed),lesser(5,a.acc),hw.now()+180,hw.now());
        }
        // Writing a goal can activate torque. Limit and verify every axis first.
        dirty=true;
        if (!limits(true)) return "preset_limit";
        hw.sleep(4);
        if ((why=scan(false,true))) return why;
        for (int i=0;i<COUNT;i++) {
            Servo &s=servos[i];
            if ((driven(i) && (!s.within(axes[i]) || word(s.reg+48)!=s.applied)) ||
                abs(s.pos()-start[i])>2)
                return "preset_moved";
        }
        if (!targets(ACTIVE)) return "preset_target";
        hw.sleep(6);
        uint8_t enable=0,data[6][7]={};
        for (int i=0;i<COUNT;i++) {
            Servo &s=servos[i];
            if ((why=hw.read(i+1,40,27,s.reg+40)) || (why=s.health())) return why;
            if (!driven(i)) {
                if (s.reg[40] || !s.still()) return unstable(i,start[i]);
                continue;
            }
            if (!s.within(axes[i]) || word(s.reg+48)!=s.applied || memcmp(s.reg+41,s.command,7) ||
                abs(s.pos()-s.start)>lesser(4,axes[i].tol) || s.reg[40]>1 ||
                s.load()>=112 || !s.still()) return unstable(i,start[i]);
            if (!s.reg[40]) { enable|=1u<<i; data[i][0]=1; }
        }
        if (enable && !hw.sync(40,1,enable,data)) return "enable";
        for (int n=0;n<3;n++) {
            hw.sleep(12);
            if ((why=scan(true,true))) return why;
        }
        return nullptr;
    }
    bool torqueOff() {
        bool off=true;
        for (int i=0;i<COUNT;i++) {
            uint8_t torque=1;
            if (hw.read(i+1,40,1,&torque) || torque) off=false;
        }
        return off;
    }
    const char *release(bool confirm) {
        // A failed ARM may have found torque already enabled. Without
        // ownership, check the bus on STOP but never write to those motors.
        if (!dirty) return confirm && !torqueOff() ? "release_unconfirmed" : nullptr;
        uint8_t data[6][7]={};
        bool off=false;
        for (int j=0;j<3 && !off;j++) {
            off=hw.sync(40,1,ACTIVE,data);
            hw.sleep(5);
            if (!torqueOff()) off=false;
        }
        if (!off) return "release_unconfirmed";
        // Restoring caps is forbidden until all present IDs have confirmed torque off.
        for (int i=0;i<COUNT;i++) if (driven(i)) encode(data[i],servos[i].original);
        if (!hw.sync(48,2,ACTIVE,data)) return "restore_unconfirmed";
        hw.sleep(4);
        for (int i=0;i<COUNT;i++) {
            Servo &s=servos[i];
            if (hw.read(i+1,40,27,s.reg+40) || s.reg[40] ||
                (driven(i) && word(s.reg+48)!=s.original)) return "restore_unconfirmed";
            // A fault can arise between the final STATE and this readback.
            // Report confirmed release separately from the execution result.
            const char *issue=s.health();
            if (!driven(i) && !s.still() && !issue) issue="not_stationary";
            if (issue) {
                locked=true;
                if (!fault) fault=issue;
            }
        }
        dirty=false;
        return nullptr;
    }
    const char *stop(const char *why) {
        if (why && (dirty || phase==Armed || phase==Running)) locked=true;
        if (why && !fault) fault=why;
        // Never defer torque-off to wait for a pending move. Preserve an
        // incomplete terminal state for callers checking normal completion.
        bool incomplete=phase==Armed || (phase==Running && sent!=total);
        if (phase==Running) {
            for (int i=0;i<COUNT;i++) if (driven(i) &&
                (servos[i].pending || !servos[i].still() ||
                 abs(servos[i].pos()-axes[i].target)>axes[i].tol)) incomplete=true;
        }
        phase=Idle;
        total=0; configured=0;
        const char *failure=release(!why && driveSession);
        if (failure) locked=true;
        if (!fault && failure) fault=failure;
        if (!fault && incomplete) fault="incomplete";
        return failure;
    }
    const char *dispatch(const Event &event) {
        uint32_t now=hw.now();
        if (delta(now,origin+event.send)>30 || delta(now,origin+event.due)>=0)
            return "late_command";
        uint8_t mask=0;
        for (int i=0;i<6;i++) {
            int goal=event.position[i];
            if (goal<0) continue;
            if (!driven(i)) return "passive_target";
            Servo &s=servos[i];
            if (s.pending || !s.still() || abs(s.pos()-s.goal)>axes[i].tol)
                return "previous_unsettled";
            if (s.goal==goal) continue;
            s.target(goal,axes[i].speed,axes[i].acc,origin+event.due,now);
            mask|=1u<<i;
        }
        if (PAIRED_THUMB && (mask & 48)) {
            // A thumb target always includes both calibrated axes, even if
            // one endpoint is unchanged by a small alignment correction.
            mask|=48;
            skewCount=0;
        }
        if (mask && !targets(mask)) return "send_failed";
        return nullptr;
    }
    const char *axis(const Fields &f) {
        if (total || f.count!=10) return "axis_arguments";
        int64_t x[8];
        const int lo[]={1,0,0,0,1,1,1,1},hi[]={6,4095,4095,4095,8000,254,100,16};
        for (int n=0;n<8;n++) if (!f.number(n+2,lo[n],hi[n],x[n])) return "axis_range";
        if (!driven(x[0]-1)) return "passive_target";
        const int span=x[0]<=2?512:x[0]==5?204:170;
        if (bench135) {
            int64_t before=x[1]-x[2], after=x[3]-x[1]-fullStroke;
            if (before<x[7] || after<x[7] || before>32 || after>32)
                return "bench_range";
        } else if (x[2]>=x[3] || x[1]<x[2] || x[1]>x[3] || x[3]-x[2]>span)
            return "home_range";
        Axis &a=axes[x[0]-1];
        a.home=a.target=x[1]; a.lo=x[2]; a.hi=x[3];
        a.speed=x[4]; a.acc=x[5]; a.cap=x[6]; a.tol=x[7]; a.lastDue=0;
        configured|=1u<<(x[0]-1);
        return nullptr;
    }
    const char *at(const Fields &f) {
        int64_t n,t,d,p;
        if (configured!=ACTIVE || f.count!=11 || !f.number(2,0,LIMIT-1,n) ||
            !f.number(3,0,10800000,t) || !f.number(4,t+50,t+3000,d) || n>total)
            return "event_arguments";
        Event e={uint32_t(t),uint32_t(d),{}};
        for (int i=0;i<6;i++) {
            if (!f.number(i+5,-1,4095,p)) return "event_position";
            e.position[i]=p;
        }
        if (n<total) {
            const Event &prior=events[n];
            return e.send==prior.send && e.due==prior.due &&
                !memcmp(e.position,prior.position,sizeof(e.position)) ? nullptr : "event_duplicate";
        }
        if (total && t<events[total-1].send) return "event_order";
        if (PAIRED_THUMB && ((e.position[4]<0)!=(e.position[5]<0))) return "thumb_pair";
        bool written=false;
        for (int i=0;i<6;i++) {
            int pos=e.position[i];
            if (pos<0) continue;
            Axis &a=axes[i];
            if (!driven(i)) return "passive_target";
            if (pos<a.lo || pos>a.hi) return "travel";
            if (bench135) {
                int offset=pos-a.home;
                if ((offset!=0 && offset!=halfStroke && offset!=fullStroke) ||
                    abs(pos-a.target)!=halfStroke) return "bench_waypoint";
                if (a.lastDue && t<a.lastDue+200) return "bench_settle";
                written=true;
            }
            if (a.lastDue && t<a.lastDue+60) return "overlap";
            if (abs(pos-a.target)*1000>a.speed*(d-t)) return "motion_settings";
        }
        if (bench135 && !written) return "bench_empty";
        for (int i=0;i<6;i++) {
            int pos=e.position[i];
            if (pos<0) continue;
            Axis &a=axes[i];
            a.target=pos;
            a.lastDue=e.due;
        }
        events[total++]=e;
        return nullptr;
    }

public:
    explicit Controller(HAL &hardware):hw(hardware){}
    bool busy() const { return phase!=Idle || dirty; }
    // The motor worker calls tick even if the socket task is blocked.
    void tick(bool online) {
        if (phase==Idle) return;
        uint32_t now=hw.now();
        const bool driving=phase==Armed || phase==Running;
        if (!online || now-pulse>(driving?LEASE:phase==Capture?2000u:60000u)) {
            stop("link_lost"); return;
        }
        if (phase==Capture) { capture(); return; }
        if (!driving) return;
        if (phase==Armed && delta(now,origin)>=-100) { stop("missing_go"); return; }
        if (phase==Running && !liveCaps && delta(now,origin)>=-70) {
            if (delta(now,origin)>=0 || !limits(false)) { stop("cap_late"); return; }
            liveCaps=true;
            nextScan=now+4;
        }
        const char *why=nullptr;
        if (delta(now,nextScan)>=0) {
            if ((why=scan(true))) { stop(why); return; }
            if (liveCaps) capsVerified=true;
            nextScan+=PERIOD;
            if (delta(hw.now(),nextScan)>=int(PERIOD)) { stop("monitor_late"); return; }
        }
        if (phase!=Running) return;
        while (sent<total && delta(hw.now(),origin+events[sent].send)>=0) {
            if (hw.now()-pulse>LEASE) { stop("link_lost"); return; }
            if (!capsVerified) { stop("cap_late"); return; }
            if ((why=dispatch(events[sent]))) { stop(why); return; }
            ++sent;
        }
    }
    void handle(char *line,Reply &out) {
        out.used=0;
        Fields f(line);
        const char *op=f.values[0];
        int64_t seq,when;
#if defined(BM_RIGHT_SINGLE_THUMB) || defined(BM_RIGHT_PAIR) || defined(BM_SCORE_BENCH)
        // Read-only commissioning snapshot. No session, cap change or enable.
        if (match(op,"CHECK") && f.count==1) {
            if (busy()) { out.error("busy"); return; }
            const char *why=inspect(false,true);
            if (why) { out.error(why); return; }
            for (int i=0;i<COUNT;i++) if (driven(i)) {
                why=hw.read(i+1,80,7,servos[i].reg+80);
                if (why) { out.error(why); return; }
            }
            if ((why=scan(false,true))) { out.error(why); return; }
            out.append("CHECK %d",int(locked));
            for (int i=0;i<COUNT;i++) if (driven(i)) {
                const uint8_t *r=servos[i].reg;
                out.append(" %d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d",
                    i+1,servos[i].pos(),r[62],r[63],word(r+9),word(r+11),
                    r[19],r[35],r[36],r[24],word(r+16),word(r+48),
                    r[82],r[83],r[84],r[85]);
            }
            return;
        }
#endif
        if (match(op,"SENSE") && f.count==1) {
            if (busy()) { out.error("busy"); return; }
            const char *why=inspect(false,true);
            if (why) { out.error(why); return; }
            out.append("POSE"); appendPose(out); return;
        }
        if (!f.validId()) { out.error("arguments"); return; }
        const char *token=f.values[1];
        bool same=match(id,token);
        if (match(op,"STOP") && f.count==2) {
            if (!same) { out.error("wrong_session"); return; }
            if (const char *why=stop(nullptr)) out.error(why);
            else out.append("STOPPED %s",id);
            return;
        }
#ifdef BM_SCORE_BENCH
        const bool requestBench=match(op,"BENCH135");
#else
        const bool requestBench=false;
#endif
        if (match(op,"NEW") || match(op,"CAPTURE") || requestBench) {
            bool captureMode=match(op,"CAPTURE");
            if (f.count!=2) { out.error("arguments"); return; }
            if (same && phase==(captureMode?Capture:Loading)) {
                if (requestBench!=bench135) { out.error("session_type"); return; }
                pulse=hw.now();
                if (captureMode) out.append("CAPTURING %s",id);
                else out.append("OK");
                return;
            }
            if (busy() || same || (locked && !captureMode)) {
                out.error(locked?"locked":same?"closed":"busy"); return;
            }
            memcpy(id,token,sizeof id);
            bench135=requestBench;
            fault=nullptr;
            driveSession=!captureMode;
            if (captureMode) {
                if (const char *why=inspect(false,false)) {
                    fault=why; out.error(why); return;
                }
                for (auto &s:history) s.index=UINT32_MAX;
                next=0; misses=0; nextScan=hw.now();
                phase=Capture;
                out.append("CAPTURING %s",id);
            } else {
                phase=Loading; total=sent=configured=0;
                out.append("OK");
            }
            pulse=hw.now();
            return;
        }
        if (!same) { out.error("wrong_session"); return; }
        if (phase==Idle) { out.error(fault?fault:"closed"); return; }
        if (phase==Capture && match(op,"FETCH") && f.count==3 && f.number(2,0,UINT32_MAX,seq)) {
            pulse=hw.now(); fetch(out,uint32_t(seq)); return;
        }
        if (phase==Loading && (match(op,"AXIS") || match(op,"AT"))) {
            const char *why=match(op,"AXIS")?axis(f):at(f);
            if (why) out.error(why);
            else { pulse=hw.now(); out.append("OK"); }
            return;
        }
        if (match(op,bench135?"ARM135":"ARM") && f.count==4 && f.number(2,0,LIMIT,seq) &&
            f.number(3,0,UINT32_MAX,when) && configured==ACTIVE && seq==total) {
            if (phase==Armed && origin==uint32_t(when)) {
                out.append("ARMED %s",id); return;
            }
            int lead=delta(uint32_t(when),hw.now());
            if (phase!=Loading || lead<1000 || lead>15000 || locked) {
                out.error("arm_window"); return;
            }
            if (bench135) {
                if (!total) { out.error("bench_empty"); return; }
                for (int i=0;i<COUNT;i++) if (driven(i) &&
                    axes[i].target==axes[i].home+halfStroke) {
                    out.error("bench_incomplete"); return;
                }
            }
            origin=when;
            const char *why=prepare();
            if (why || delta(origin,hw.now())<300) {
                const char *failure=stop(why?why:"arm_late");
#ifdef BM_RIGHT_PAIR
                if (match(fault,"preset_unstable")) fault=describePreset();
#endif
                out.error(failure?failure:fault); return;
            }
            phase=Armed; liveCaps=capsVerified=false; pulse=hw.now(); nextScan=pulse+PERIOD;
            out.append("ARMED %s",id); return;
        }
        if (phase==Armed || phase==Running) {
            if (match(op,bench135?"GO135":"GO") && f.count==2) {
                if (phase==Armed && delta(origin,hw.now())<=100) {
                    const char *failure=stop("missing_go");
                    out.error(failure?failure:fault); return;
                }
                phase=Running;
                pulse=hw.now(); out.append("RUNNING %s",id); return;
            }
            if (match(op,"STATE") && f.count==2) {
                pulse=hw.now();
                out.append("STATE %s %u",id,sent); appendPose(out); return;
            }
        }
        out.error("unexpected");
    }
private:
    bool liveCaps=false,capsVerified=false;
};
} // namespace hand

#pragma once
// Fake TTL bus for the C++ host tests only. PlatformIO uses Arduino's own header.
#include <cstring>
#include <cstdint>
#include <cassert>
#include <deque>
#include <vector>

static uint64_t nowUs=0;
inline uint32_t millis() { return nowUs/1000; }
inline uint32_t micros() { return nowUs; }
inline void delay(uint32_t ms) { nowUs+=uint64_t(ms)*1000; }
inline void delayMicroseconds(uint32_t us) { nowUs+=us; }

struct Wire {
    uint8_t r[6][87]={};
    std::deque<uint8_t> rx;
    struct Write { uint32_t at; uint8_t reg,mask; };
    std::vector<Write> writes;
    unsigned reads[6]={};
    bool damage=false,lose=false,stuck=false,refuseRelease=false,failReads=false;
    bool autoEnable=true;
    unsigned driftAtRead=0;
    unsigned duty=0;
    Wire() {
        for (int i=0;i<6;i++) {
            auto &a=r[i];
            a[3]=9; a[4]=2; a[5]=i+1;
            a[11]=255; a[12]=15;
            a[13]=70; a[14]=74; a[15]=40;
            a[16]=a[48]=232; a[17]=a[49]=3;
            a[18]=108; a[19]=36; a[30]=1; a[35]=40; a[36]=80;
            a[42]=a[56]=232; a[43]=a[57]=3;
            a[55]=1; a[62]=60; a[63]=27;
            a[82]=50; a[83]=1; a[84]=150; a[85]=220;
        }
    }
    int available() { return int(rx.size()); }
    int read() {
        if (rx.empty()) return -1;
        int ch=rx.front();
        rx.pop_front();
        return ch;
    }
    void position(int axis,int pos) { r[axis][56]=pos&255; r[axis][57]=pos>>8; }
    void assertReleased() const {
        for (auto &a:r) { assert(!a[40]); assert(a[48]==232 && a[49]==3); }
    }
    size_t write(const uint8_t *p,unsigned n) {
        assert(rx.empty());
        assert(p[0]==255 && p[1]==255 && n==unsigned(p[3]+4));
        uint8_t checksum=0;
        for (unsigned i=2;i<n;i++) checksum+=p[i];
        assert(checksum==255);
        uint8_t reg=p[5], width=p[6];
        if (p[4]==2) {
            assert(n==8 && p[2]>=1 && p[2]<=6 && reg+width<=87);
#ifdef BM_RIGHT_SINGLE_THUMB
            assert(p[2]!=6); // R6 has no physical bus connection.
#endif
            if (lose || failReads) { lose=false; return n; }
            ++reads[p[2]-1];
            if (p[2]==1 && reads[0]==driftAtRead) position(0,999);
            auto &a=r[p[2]-1];
            a[60]=duty; a[61]=duty>>8;
            rx={255,255,p[2],uint8_t(width+2),0};
            uint8_t sum=p[2]+width+2;
            for (int i=0;i<width;i++) {
                rx.push_back(a[reg+i]);
                sum+=a[reg+i];
            }
            rx.push_back(damage?sum:uint8_t(~sum));
            damage=false;
        } else {
            assert(p[4]==0x83 && p[2]==254 && (reg==40 || reg==41 || reg==48));
            uint8_t mask=0;
            for (unsigned offset=7;offset<n-1;offset+=1+width) {
                unsigned i=p[offset]-1;
                assert((i==0 || i==1 || i==4 || i==5) && !(mask&(1u<<i)));
#ifdef BM_RIGHT_SINGLE_THUMB
                assert(i!=5);
#endif
                mask|=1u<<i;
                auto &a=r[i];
                if (reg==40 && !p[offset+1] && refuseRelease) continue;
                memcpy(a+reg,p+offset+1,width);
                if (reg==41) {
                    assert(width==7 && a[48]<=100 && !a[49]);
                    if (autoEnable) a[40]=1;
                    if (!stuck) { a[56]=a[42]; a[57]=a[43]; }
                }
            }
            writes.push_back({millis(),reg,mask});
        }
        return n;
    }
};
static Wire Serial1;

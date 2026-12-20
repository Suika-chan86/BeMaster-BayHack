#pragma once
#include <Arduino.h>
#include "channels.h"

// One task owns the half-duplex 1 Mbit/s TTL bus. Reads are unicast. The only
// broadcast is a SYNC_WRITE explicitly listing a subset of the active IDs.
class ServoBus {
    bool transmit(uint8_t *packet, unsigned size) {
        for (unsigned i=0;i<256 && Serial1.available();++i) Serial1.read();
        uint8_t sum=0;
        for (unsigned i=2;i+1<size;++i) sum+=packet[i];
        packet[size-1]=uint8_t(~sum);
        return Serial1.write(packet,size)==size;
    }
public:
    uint32_t now() const { return millis(); }
    void sleep(uint32_t ms) const { delay(ms); }

    const char *read(int id, uint8_t reg, uint8_t n, uint8_t *bytes) {
        if (id<1 || id>hand::COUNT || n>40 || !n) return "read_range";
        uint8_t packet[]={255,255,uint8_t(id),4,2,reg,n,0};
        if (!transmit(packet,sizeof(packet))) return "uart_write";
        uint8_t response[46];
        unsigned got=0;
        uint32_t since=micros();
        while (got<n+6u) {
            if (micros()-since>=4000u) return "uart_timeout";
            int c=Serial1.read();
            if (c<0) delayMicroseconds(20);
            else response[got++]=uint8_t(c);
        }
        uint8_t sum=0;
        for (unsigned i=2;i<got;++i) sum+=response[i];
        if (response[0]!=255 || response[1]!=255 || response[2]!=id ||
            response[3]!=n+2 || sum!=255) return "uart_packet";
        if (response[4]) return "servo_alarm";
        memcpy(bytes,response+5,n);
        return nullptr;
    }
    bool sync(uint8_t reg, uint8_t width, uint8_t mask, const uint8_t data[6][7]) {
        if (!mask || (mask & ~hand::ACTIVE) || !((reg==40 && width==1) ||
            (reg==41 && width==7) || (reg==48 && width==2))) return false;
        uint8_t packet[56]={255,255,254,0,0x83,reg,width};
        unsigned at=7;
        for (int i=0;i<hand::COUNT;++i) if (mask & (1u<<i)) {
            if (reg==40 && data[i][0]>1) return false;
            packet[at++]=i+1;
            memcpy(packet+at,data[i],width);
            at+=width;
        }
        packet[3]=at-3;
        return transmit(packet,at+1);
    }
};

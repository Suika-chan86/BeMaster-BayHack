#pragma once
#include <Preferences.h>

// This namespace holds only the operator-provisioned hotspot and device pairing.
struct Saved {
    uint8_t version;
    char mac[13], ssid[33], pass[64];
    uint8_t master[32];
};
static uint8_t master[32];
static String bootId;
static bool sameTag(const String &expect, const char *actual) {
    if (expect.length()!=64 || strlen(actual)!=64) return false;
    uint8_t v=0;
    for (int i=0;i<64;i++) v|=expect[i]^actual[i];
    return v==0;
}
static bool joinSaved(const Saved &v) {
    if (v.version!=2 || v.mac[12] || identity!=v.mac || !v.ssid[0] || v.ssid[32] ||
        v.pass[63] || strlen(v.pass)<8) return false;
    memcpy(master,v.master,32);
    WiFi.persistent(false);
    WiFi.setHostname(("BM-"+identity.substring(6)).c_str());
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.setAutoReconnect(true);
    WiFi.begin(v.ssid,v.pass);
    // RF is enabled. Never retain a command key or authorization across boots.
    uint8_t rnd[16];
    esp_fill_random(rnd,sizeof(rnd));
    char nonce[33];
    for (int i=0;i<16;i++) sprintf(nonce+2*i,"%02x",rnd[i]);
    bootId=String(nonce);
    String derived=macTag("SESSION "+identity+" "+bootId,master);
    if (decode(derived.c_str(),key,32)!=32) return false;
    paired=true;
    Serial.println("BM JOIN");
    return true;
}
static bool storedConfig(Saved *write=nullptr) {
    Preferences prefs;
    if (!prefs.begin("bm_hotspot",false)) return false;
    Saved v={};
    bool ok=(!write || prefs.putBytes("config",write,sizeof(v))==sizeof(v))
        && prefs.getBytesLength("config")==sizeof(v)
        && prefs.getBytes("config",&v,sizeof(v))==sizeof(v)
        && (!write || memcmp(write,&v,sizeof(v))==0);
    prefs.end();
    ok=ok && joinSaved(v);
    memset(&v,0,sizeof(v));
    return ok;
}
// Only a physically attached host may replace or forget this board's provisioning.
// Ignore serial provisioning while a movement is being prepared or supervised.
static void serialConfig() {
    static char buf[300];
    static size_t pos=0;
    while (Serial.available()) {
        char c=Serial.read();
        if (c!='\n') {
            if (pos<sizeof(buf)-1) buf[pos++]=c;
            continue;
        }
        buf[pos]=0; pos=0;
        if (String("FORGET ")+identity==buf) {
            Preferences prefs;
            if (prefs.begin("bm_hotspot",false)) {
                bool ok=prefs.clear();
                prefs.end();
                if (ok) {
                    Serial.println("BM CLEARED"); Serial.flush();
                    delay(60); ESP.restart();
                }
            }
            continue;
        }
        Saved v={}; v.version=2;
        char a[65],b[127],k[65];
        bool valid=sscanf(buf,"BM2 %12s %64s %126s %64s",v.mac,a,b,k)==4 &&
            identity==v.mac && decode(a,(uint8_t*)v.ssid,32)>0 &&
            decode(b,(uint8_t*)v.pass,63)>=8 && decode(k,v.master,32)==32;
        memset(buf,0,sizeof(buf));
        if (!valid) continue;
        if (paired) {
            Preferences prefs;
            if (prefs.begin("bm_hotspot",false)) {
                bool ok=prefs.putBytes("config",&v,sizeof(v))==sizeof(v);
                prefs.end();
                if (ok) { Serial.println("BM SAVED"); Serial.flush(); delay(60); ESP.restart(); }
            }
        } else if (storedConfig(&v)) Serial.println("BM SAVED");
        else Serial.println("BM STORE_FAILED");
        memset(&v,0,sizeof(v));
    }
}
static void discover(const char *msg,const char *tag) {
    String request(msg);
    String prefix="FIND "+identity+" ";
    if (!request.startsWith(prefix) || request.length()!=prefix.length()+32 ||
        !sameTag(macTag(request,master),tag)) return;
    String resp="HERE "+identity+" "+request.substring(prefix.length())+" "+bootId;
    String packet=resp+" "+macTag(resp,master);
    IPAddress dest=udp.remoteIP(); uint16_t targetPort=udp.remotePort();
    if (udp.beginPacket(dest,targetPort)) {
        udp.write((const uint8_t*)packet.c_str(),packet.length());
        udp.endPacket();
    }
}

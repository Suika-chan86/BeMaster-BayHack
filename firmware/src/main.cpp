// BeMaster Wi-Fi v3, Waveshare 21593. No motor command on boot or reconnect.
// The driver is exclusively for a calibrated, unoccupied bench fixture.
#include <Arduino.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <mbedtls/md.h>
#include <esp_system.h>
#include <atomic>
#include "servo_bus.h"
#include "controller.h"

static constexpr uint16_t port=39073;
static WiFiUDP udp;
static String identity;
static bool paired=false;
static uint8_t key[32];
static uint64_t sequence=0;

static int hexDigit(char c) {
    return c>='0' && c<='9' ? c-'0' : c>='a' && c<='f' ? c-'a'+10 : -1;
}
static int decode(const char *s,uint8_t *out,int limit) {
    int n=strlen(s);
    if (!n || n%2 || n>2*limit) return -1;
    for (int i=0;i<n;i+=2) {
        int a=hexDigit(s[i]), b=hexDigit(s[i+1]);
        if (a<0 || b<0) return -1;
        out[i/2]=a*16+b;
    }
    return n/2;
}
static String macTag(const String &data,const uint8_t *secret=key) {
    uint8_t out[32];
    char tag[65];
    if (mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),secret,32,
                        (const uint8_t*)data.c_str(),data.length(),out)!=0) return "";
    for (int i=0;i<32;i++) sprintf(tag+2*i,"%02x",out[i]);
    return String(tag);
}
#include "standalone.h"

struct Peer { uint64_t seq; uint32_t address; uint16_t port; };
struct Query { Peer peer; uint32_t at; char body[192]; };
struct Response { Peer peer; hand::Reply reply; };
static QueueHandle_t pending, replies;
static std::atomic<bool> online{false}, busy{false};
static ServoBus uart;
static hand::Controller<ServoBus> controller(uart);

// The high-priority owner runs the 20 ms sampling timer, command clock and
// heartbeat watchdog even when the network task is waiting on Wi-Fi.
static void motorTask(void*) {
    Query q;
    Response a;
    for (;;) {
        if (xQueueReceive(pending,&q,0)==pdTRUE) {
            a.peer=q.peer;
            a.reply.used=0;
            bool stop=!strncmp(q.body,"STOP ",5);
            if (!stop) controller.tick(online);
            if (!stop && (!online || millis()-q.at>150)) a.reply.error("expired");
            else controller.handle(q.body,a.reply);
            // A lost response must never block safety supervision.
            xQueueSend(replies,&a,0);
        }
        controller.tick(online);
        busy=controller.busy();
        vTaskDelay(1);
    }
}

static void sendReply(const Peer &peer,const String &body) {
    char ref[24];
    snprintf(ref,sizeof(ref),"%llu",(unsigned long long)peer.seq);
    String msg=String(ref)+" "+body;
    String packet=msg+" "+macTag("A "+msg);
    if (udp.beginPacket(IPAddress(peer.address),peer.port)) {
        udp.write((const uint8_t*)packet.c_str(),packet.length());
        udp.endPacket();
    }
}

static void receivePacket() {
    int n=udp.parsePacket();
    if (n<=0) return;
    char buf[288];
    if (n<68 || n>=int(sizeof(buf))) { udp.flush(); return; }
    if (udp.read((uint8_t*)buf,n)!=n) return;
    buf[n]=0;
    if (strlen(buf)!=size_t(n) || buf[n-65]!=' ') return;
    buf[n-65]=0;
    if (!strncmp(buf,"FIND ",5)) { discover(buf,buf+n-64); return; }
    if (!sameTag(macTag(String("Q ")+buf),buf+n-64)) return;
    char *end=nullptr;
    if (buf[0]<'1' || buf[0]>'9') return;
    uint64_t id=strtoull(buf,&end,10);
    if (!id || id<=sequence || id==UINT64_MAX || !end || *end!=' ') return;
    sequence=id;
    const char *op=end+1;
    Query q;
    q.peer={id,uint32_t(udp.remoteIP()),udp.remotePort()};
    q.at=millis();
    if (!strcmp(op,"PING")) sendReply(q.peer,"PONG "+identity);
    else if (!strcmp(op,"CAPS")) sendReply(q.peer,hand::CAPS);
    else if (!strcmp(op,"CLOCK")) sendReply(q.peer,String("CLOCK ")+q.at);
    else if (!strcmp(op,"BOOT")) sendReply(q.peer,"BOOT "+bootId+" "+q.at+" ONLINE");
    else if (!*op || strlen(op)>=sizeof(q.body)) sendReply(q.peer,"ERR arguments");
    else {
        strcpy(q.body,op);
        // Keep one queue slot for STOP. Ordered delivery prevents an older ARM
        // from executing after the terminal STOP on the same transaction.
        bool stop=!strncmp(op,"STOP ",5);
        if ((!stop && uxQueueSpacesAvailable(pending)<2) || xQueueSend(pending,&q,0)!=pdTRUE)
            sendReply(q.peer,"ERR busy");
    }
}

void setup() {
    Serial.begin(115200);
    Serial1.begin(1000000,SERIAL_8N1,18,19);
    uint8_t mac[6];
    if (esp_read_mac(mac,ESP_MAC_WIFI_STA)!=ESP_OK) return;
    char id[13];
    for (int i=0;i<6;i++) sprintf(id+2*i,"%02x",mac[i]);
    identity=String(id);
    pending=xQueueCreate(8,sizeof(Query));
    replies=xQueueCreate(8,sizeof(Response));
    if (!pending || !replies ||
        xTaskCreatePinnedToCore(motorTask,"servo",6144,nullptr,3,nullptr,1)!=pdPASS) {
        pending=nullptr;
        return;
    }
    storedConfig();
}

void loop() {
    if (!pending) { delay(500); return; }
    static uint32_t last=0,retry=0;
    if (!busy && !uxQueueMessagesWaiting(pending)) serialConfig();
    if (paired && WiFi.status()==WL_CONNECTED) {
        if (!online) online=udp.begin(port)==1;
        if (online) {
            Response a;
            while (xQueueReceive(replies,&a,0)==pdTRUE) sendReply(a.peer,a.reply.text);
            receivePacket();
        }
    } else {
        if (online) { online=false; udp.stop(); }
        if (paired && millis()-retry>15000) { retry=millis(); WiFi.reconnect(); }
    }
    if (!busy && millis()-last>1200) {
        last=millis();
        if (online) Serial.printf("BM READY %s %s\n",identity.c_str(),WiFi.localIP().toString().c_str());
        else if (!paired) Serial.printf("BM USB %s\n",identity.c_str());
        else Serial.printf("BM STATUS %d\n",(int)WiFi.status());
    }
    delay(1);
}

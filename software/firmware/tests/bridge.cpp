// Deterministic clock and in-memory STS registers for the Python wire-contract test.
#include <iostream>
#include <string>
#include <cstdlib>
#include <sstream>
#include "../src/servo_bus.h"
#include "../src/controller.h"

int main() {
    ServoBus bus;
    hand::Controller<ServoBus> ctrl(bus);
    unsigned ms;
    std::string request;
    while (std::cin>>ms && std::getline(std::cin,request)) {
        if (ms>1000000 || request.size()>=192) return 1;
        while (millis()<ms) { delay(1); ctrl.tick(true); }
        // Test fixture only. Move passive encoders between scans, independently
        // of the controller's queues. Never exposed by the ESP32 build.
        if (request.find(" INPUT ")==0) {
            assert(!hand::PAIRED_THUMB && Serial1.writes.empty());
            Serial1.assertReleased();
            std::istringstream values(request.substr(7));
            for (int axis:{0,1,4}) {
                int p=-1;
                values>>p;
                assert(p==1000 || p==1020);
                Serial1.position(axis,p);
            }
            std::cout<<"SET"<<std::endl;
            continue;
        }
        if (request==" CLOCK") {
            std::cout<<"CLOCK "<<millis()<<std::endl;
            continue;
        }
        if (request==" CAPS") {
            std::cout<<hand::CAPS<<std::endl;
            continue;
        }
        char line[192];
        strcpy(line,request.c_str());
        hand::Reply reply;
        ctrl.handle(line,reply);
        ctrl.tick(true);
        if (request.find(" STOP ")==0) Serial1.assertReleased();
        if (request.find(" FETCH ")==0) assert(Serial1.writes.empty());
        std::cout<<reply.text<<std::endl;
    }
    assert(!ctrl.busy());
    return EXIT_SUCCESS;
}

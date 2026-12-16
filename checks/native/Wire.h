#pragma once
#include <cstdlib>

struct WireStub {
    int reg = 0, remaining = 0;
    bool begin(int sda, int scl, int hz) {
        assert(sda==47 && scl==21 && hz==100000);
        return true;
    }
    void setTimeOut(int) {}
    void beginTransmission(int address) { assert(address==0x40); }
    void write(int value) { reg = value; }
    int endTransmission(bool) { return getenv("FAKE_INA") ? 0 : 2; }
    int requestFrom(int, int n) { return remaining=n; }
    int read() {
        unsigned value = reg==0x3e ? 0x5449 : reg==0x3f ? 0x2281 :
                         reg==0x0b ? 2 : 20480u << 4;
        return (value >> (8 * --remaining)) & 255;
    }
};
inline WireStub Wire;

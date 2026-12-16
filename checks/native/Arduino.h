#pragma once
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <unistd.h>
#include <poll.h>
#include <thread>

constexpr int SERIAL_8N1 = 0, ADC_11db = 3, INPUT = 1;
inline void pinMode(int pin, int mode) { assert(pin == 40 && mode == INPUT); }
inline void analogReadResolution(int bits) { assert(bits == 12); }
inline void analogSetAttenuation(int value) { assert(value == 3); }
inline int32_t analogReadMilliVolts(int pin) { return pin * 100; }
inline int digitalRead(int pin) { assert(pin == 40); return 1; }
inline void delay(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }
inline uint64_t esp_timer_get_time() {
    using namespace std::chrono;
    static auto t0 = steady_clock::now();
    return duration_cast<microseconds>(steady_clock::now()-t0).count();
}
inline uint32_t millis() { return esp_timer_get_time()/1000; }

struct SerialStub {
    void begin(int baud, int, int rx, int tx) {
        assert(baud == 115200 && rx == 44 && tx == 43);
        setbuf(stdout, nullptr);
    }
    int available() {
        pollfd fds{0, POLLIN, 0};
        return poll(&fds, 1, 0) > 0;
    }
    int read() {
        uint8_t c;
        if (::read(0, &c, 1) != 1) _exit(0);
        return c;
    }
    template<typename... Args> void printf(const char *format, Args... args) {
        std::printf(format, args...);
    }
    void print(const char *s) { std::fputs(s, stdout); }
    void print(int n) { std::printf("%d",n); }
};
inline SerialStub Serial0;

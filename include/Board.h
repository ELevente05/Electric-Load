#pragma once
#include <stdint.h>

// IC2 GPIO numbers, not package pad numbers. See dummyload_mc.kicad_pcb.
namespace board {
constexpr int inhibit = 8;    // FLT_ESP, Q4/Q17 clamp J12/J14 and Q6 sinks FLT_TOR
constexpr int relay = 9;      // RELAY_D, Q8 low-side switch
constexpr int dacSelect = 10; // DAC81401 /SYNC. Never select or clock it.
constexpr int dacFault = 40;
constexpr int sda = 47, scl = 21;
constexpr int rx = 44, tx = 43;
constexpr uint8_t inaAddress = 0x40; // U2 A0 and A1 tied to GNDA
struct Input {
    const char *name;
    uint8_t pin;
};
constexpr Input analog[] = {
    {"control_mv", 1}, {"shunt1_mv", 2}, {"overc_mv", 6},
    {"combined_mv", 7}, {"flt_tor_mv", 14},
    {"ts1_mv", 15}, {"ts2_mv", 17}, {"ts3_mv", 16}, {"ts4_mv", 18}
};
} // namespace board

// Monitor firmware. No transition to an enabled output exists in this build.
#include <Arduino.h>
#include <Wire.h>
#include <cJSON.h>
#include <driver/gpio.h>
#include <esp_timer.h>
#include "Board.h"

namespace {
constexpr char hello[] =
    R"({"type":"hello","protocol":1,"device":"Discharge PCB","firmware":"monitor-1.0","calibration":"pending","ready":false,"modes":[],"channels":[],"monitor_only":true})";
constexpr char denied[] =
    R"({"type":"error","code":"inhibited","reason":"Monitor only. Cannot arm or start."})";
constexpr char invalid[] = R"({"type":"error","code":"invalid_request"})";

bool i2cStarted = false;
bool identified = false;
uint32_t lastProbe = 0;
uint32_t lastSample = 0;

void hold(int pin, int level) {
    // Preload the output latch before enabling the driver.
    const auto gpio = static_cast<gpio_num_t>(pin);
    gpio_set_level(gpio, level);
    gpio_set_direction(gpio, GPIO_MODE_OUTPUT);
}

void inhibit() {
    hold(board::relay, 0);
    hold(board::inhibit, 1);
    hold(board::dacSelect, 1);
}

// Only select a register and read it. Never program U2 or use a cached bus voltage.
bool readRegister(uint8_t reg, uint8_t count, uint32_t &value) {
    Wire.beginTransmission(board::inaAddress);
    Wire.write(reg);
    if (Wire.endTransmission(false) != 0 ||
        Wire.requestFrom(board::inaAddress, count) != count) return false;
    value = 0;
    for (uint8_t i = 0; i < count; ++i) value = (value << 8) | Wire.read();
    return true;
}

const char *readBus(uint32_t now, char *volts, size_t size) {
    snprintf(volts, size, "null");
    if (!i2cStarted) return "bus_error";
    uint32_t manufacturer, device, diagnostics, raw;
    if (!identified) {
        if (now - lastProbe < 1000) return "unavailable";
        lastProbe = now;
        if (!readRegister(0x3e, 2, manufacturer) || manufacturer != 0x5449 ||
            !readRegister(0x3f, 2, device) || (device >> 4) != 0x228)
            return "unavailable";
        identified = true;
    }
    // Reading DIAG_ALRT clears CNVRF. VBUS is unsigned bits 23:4, 195.3125 uV/LSB.
    if (readRegister(0x0b, 2, diagnostics)) {
        if (!(diagnostics & 2)) return "no_conversion";
        if (readRegister(0x05, 3, raw) && !(raw & 0x800000)) {
            snprintf(volts, size, "%.6f", (raw >> 4) / 5120.0);
            return "unverified";
        }
    }
    identified = false;
    lastProbe = now;
    return "read_error";
}

void sample(uint32_t now) {
    char vbus[20];
    const char *sensor = readBus(now, vbus, sizeof vbus);
    Serial0.printf(
        "{\"type\":\"sample\",\"state\":\"idle\",\"run_id\":\"\",\"interlocks_ok\":false,"
        "\"reason\":\"Monitor only\",\"device_ms\":%llu,\"elapsed_s\":0,\"step\":0,"
        "\"voltage_v\":null,\"current_a\":null,\"requested_a\":null,\"peak_a\":null,"
        "\"power_w\":null,\"capacity_mah\":null,\"energy_wh\":null,\"cell_c\":null,"
        "\"switch_c\":null,\"min_group_v\":null,\"ina228\":\"%s\",\"vbus_v\":%s,"
        "\"dac_flt_n\":%d", (unsigned long long)(esp_timer_get_time() / 1000),
        sensor, vbus, digitalRead(board::dacFault));
    for (auto input : board::analog) {
        int32_t mv = analogReadMilliVolts(input.pin);
        Serial0.printf(",\"%s\":", input.name);
        if (mv < 0) Serial0.print("null");
        else Serial0.print(mv);
    }
    Serial0.print("}\n");
}

void command(const char *line) {
    cJSON *root = cJSON_ParseWithOpts(line, nullptr, true);
    const char *op = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(root, "op"));
    if (!op) Serial0.printf("%s\n", invalid);
    else if (!strcmp(op, "stop")) {
        inhibit();
        Serial0.print("{\"type\":\"ack\",\"op\":\"stop\",\"state\":\"idle\",\"ready\":false}\n");
    } else if (!strcmp(op, "hello")) {
        auto version = cJSON_GetObjectItemCaseSensitive(root, "protocol");
        Serial0.printf("%s\n", cJSON_GetNumberValue(version) == 1 ? hello : invalid);
    } else if (strcmp(op, "heartbeat")) {
        Serial0.printf("%s\n", denied);
    }
    cJSON_Delete(root);
}
} // namespace

void setup() {
    inhibit();
    pinMode(board::dacFault, INPUT);
    Serial0.begin(115200, SERIAL_8N1, board::rx, board::tx);
    analogReadResolution(12);
    analogSetAttenuation(ADC_11db);
    i2cStarted = Wire.begin(board::sda, board::scl, 100000);
    Wire.setTimeOut(10);
}

void loop() {
    // Discard a malformed/oversized frame through its LF, never parse its tail.
    static char line[256];
    static size_t used = 0;
    for (int budget = 64; budget && Serial0.available(); --budget) {
        int c = Serial0.read();
        if (c == '\n') {
            if (used < sizeof line) {
                line[used] = 0;
                command(line);
            } else Serial0.printf("%s\n", invalid);
            used = 0;
        } else if (c <= 0 || used >= sizeof line - 1) used = sizeof line;
        else line[used++] = char(c);
    }
    const uint32_t now = millis();
    if (now - lastSample >= 100) {
        lastSample = now;
        sample(now);
    }
    delay(1);
}

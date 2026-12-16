#include "driver/gpio.h"
void setup();
void loop();
int main() {
    setup();
    assert(held == ((1 << 8) | (1 << 9) | (1 << 10)));
    while (true) loop();
}

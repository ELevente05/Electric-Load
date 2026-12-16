#include <cassert>
#pragma once
using gpio_num_t = int;
constexpr int GPIO_MODE_OUTPUT=1;
inline int held = 0;
inline void gpio_set_level(int pin, int level) {
    assert((pin==8 && level==1) || (pin==9 && level==0) || (pin==10 && level==1));
    held |= 1 << pin;
}
inline void gpio_set_direction(int pin, int mode) {
    assert(mode==GPIO_MODE_OUTPUT && (held & (1 << pin)));
}

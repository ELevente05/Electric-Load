#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
core=${PLATFORMIO_CORE_DIR:-"$HOME/.platformio"}
headers="$core/packages/framework-arduinoespressif32-esp32s3-libs/include/espressif__cjson/cJSON"
binary=$(mktemp)
trap 'rm -f "$binary"' EXIT
g++ -std=c++17 -Wall -Wextra -Iinclude -Ichecks/native -I"$headers" \
    checks/native/main.cpp src/main.cpp -l:libcjson.so.1 -o "$binary"
python3 checks/serial_test.py "$binary"

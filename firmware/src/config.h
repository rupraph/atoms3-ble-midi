#pragma once

// ---------------------------------------------------------------------------
// Hardware: M5Stack AtomS3 Lite + "MIDI TRS" shield
// ---------------------------------------------------------------------------

// Front button (active low, external pull-up on the AtomS3)
constexpr uint8_t PIN_BUTTON = 41;
// WS2812C status LED
constexpr uint8_t PIN_STATUS_LED = 35;
// UART TX towards the shield's MIDI driver (bottom header, pin "G5")
constexpr int8_t PIN_MIDI_TX = 5;
// Unused UART RX (bottom header "G6"), kept free for a future MIDI input
constexpr int8_t PIN_MIDI_RX = -1;

// ---------------------------------------------------------------------------
// Behaviour
// ---------------------------------------------------------------------------

// Hold the button this long to forget the stored device and pair the first
// BLE MIDI device found.
constexpr unsigned long LONG_PRESS_MS = 2000;
// Default duration of the "scan" serial command.
constexpr unsigned long LIST_SCAN_MS = 5000;
// LED brightness (0-255), the WS2812 is very bright at full power.
constexpr uint8_t LED_BRIGHTNESS = 24;

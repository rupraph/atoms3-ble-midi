/**
 * AtomS3 BLE MIDI receiver
 * ========================
 *
 * The AtomS3 Lite connects (as BLE central) to a BLE MIDI keyboard or
 * controller and forwards its MIDI messages to:
 *   - USB MIDI (class compliant, the AtomS3 shows up as "AtomS3 BLE MIDI"),
 *   - a 3.5 mm TRS MIDI output (type A) on the shield.
 * MIDI from the computer (USB) is sent to the BLE device and to the TRS output.
 * MIDI from the shield's TRS input is sent to USB and to the BLE device.
 *
 * Connection logic
 * ----------------
 *   - Boot: reconnect to the stored device, keep scanning until it shows up.
 *     With no stored device, connect to the first BLE MIDI device found.
 *   - Long press (2 s): forget the stored device and connect to the first
 *     BLE MIDI device found. It is stored once connected.
 *   - Serial commands (USB CDC, 115200): type "help".
 *
 * LED
 * ---
 *   blue, slow blink     looking for the stored device
 *   purple, fast blink   looking for any BLE MIDI device (pairing)
 *   yellow, fast blink   "scan" command running
 *   green                connected (white flash on MIDI activity)
 *   orange               button held long enough, release to pair
 *   red                  idle ("forget" command) or BLE not ready
 */

#include <Arduino.h>
#include <Control_Surface.h>
#include <Preferences.h>

#include "BleMidiCentral.hpp"
#include "config.h"

// -------------------------------------------------------------------------- //
// MIDI interfaces and routing (Control-Surface)
// -------------------------------------------------------------------------- //

BLEMIDICentral_Interface midi_ble;
USBMIDI_Interface midi_usb;
HardwareSerialMIDI_Interface midi_trs {Serial1, MIDI_BAUD};

/// Sink that only records when MIDI went through, for the LED.
struct ActivitySink : TrueMIDI_Sink {
    unsigned long last = 0;
    void touch() { last = millis(); }
    void sinkMIDIfromPipe(ChannelMessage) override { touch(); }
    void sinkMIDIfromPipe(SysExMessage) override { touch(); }
    void sinkMIDIfromPipe(SysCommonMessage) override { touch(); }
    void sinkMIDIfromPipe(RealTimeMessage msg) override {
        // Ignore clock and active sensing, they would keep the LED on
        if (msg.message != 0xF8 && msg.message != 0xFE)
            touch();
    }
} activity;

MIDI_PipeFactory<8> pipes;

// -------------------------------------------------------------------------- //
// Storage of the paired device
// -------------------------------------------------------------------------- //

Preferences prefs;

struct StoredDevice {
    bool valid = false;
    ble_addr_t addr {};
    char name[32] {};
};

StoredDevice loadDevice() {
    StoredDevice d;
    prefs.begin("blemidi", true);
    if (prefs.getBytesLength("addr") == sizeof(d.addr)) {
        prefs.getBytes("addr", &d.addr, sizeof(d.addr));
        prefs.getString("name", d.name, sizeof(d.name));
        d.valid = true;
    }
    prefs.end();
    return d;
}

void saveDevice(const ble_addr_t &addr, const char *name) {
    prefs.begin("blemidi", false);
    prefs.putBytes("addr", &addr, sizeof(addr));
    prefs.putString("name", name);
    prefs.end();
}

void forgetDevice() {
    prefs.begin("blemidi", false);
    prefs.clear();
    prefs.end();
}

String formatAddr(const ble_addr_t &a) {
    char buf[24];
    snprintf(buf, sizeof(buf), "%02X:%02X:%02X:%02X:%02X:%02X", a.val[5],
             a.val[4], a.val[3], a.val[2], a.val[1], a.val[0]);
    return buf;
}

// Called from the BLE task when a device is connected and subscribed.
// Only raise a flag here: flash writes and printing happen in the loop.
volatile bool connectedFlag = false;
void onBleConnected(const ble_addr_t &, const char *) { connectedFlag = true; }

void pairFirstDevice() {
    forgetDevice();
    BleMidiCentral::instance().connectFirst();
    Serial.println(F("Forgot the stored device, connecting to the first BLE "
                     "MIDI device found..."));
}

// -------------------------------------------------------------------------- //
// Status LED
// -------------------------------------------------------------------------- //

bool buttonLongHeld = false;

void setLed(uint8_t r, uint8_t g, uint8_t b) {
    static uint32_t prev = 0xFFFFFFFF;
    uint32_t rgb = (uint32_t(r) << 16) | (uint32_t(g) << 8) | b;
    if (rgb == prev)
        return;
    prev = rgb;
    auto scale = [](uint8_t c) { return uint8_t(c * LED_BRIGHTNESS / 255); };
    rgbLedWrite(PIN_STATUS_LED, scale(r), scale(g), scale(b));
}

void updateLed() {
    using State = BleMidiCentral::State;
    using Mode = BleMidiCentral::Mode;
    auto &ble = BleMidiCentral::instance();
    unsigned long now = millis();
    bool slow = (now / 500) % 2, fast = (now / 125) % 2;

    if (buttonLongHeld)
        return setLed(255, 100, 0);
    if (ble.isListScanning())
        return fast ? setLed(255, 200, 0) : setLed(0, 0, 0);
    switch (ble.state()) {
        case State::Connected:
            if (now - activity.last < 30)
                return setLed(255, 255, 255);
            return setLed(0, 255, 0);
        case State::Starting:
        case State::Idle: return setLed(255, 0, 0);
        default:
            if (ble.mode() == Mode::FirstFound)
                return fast ? setLed(160, 0, 255) : setLed(0, 0, 0);
            return slow ? setLed(0, 0, 255) : setLed(0, 0, 0);
    }
}

// -------------------------------------------------------------------------- //
// Button
// -------------------------------------------------------------------------- //

AH::Button button {PIN_BUTTON};

void updateButton() {
    switch (button.update()) {
        case AH::Button::Pressed:
            if (button.stableTime() >= LONG_PRESS_MS)
                buttonLongHeld = true;
            break;
        case AH::Button::Rising:
            if (buttonLongHeld)
                pairFirstDevice();
            buttonLongHeld = false;
            break;
        default: break;
    }
}

// -------------------------------------------------------------------------- //
// Serial commands
// -------------------------------------------------------------------------- //

void printHelp() {
    Serial.println(F(
        "Commands:\n"
        "  status       connection state and stored device\n"
        "  scan [s]     list BLE MIDI devices for s seconds (default 5)\n"
        "  list         show the last scan results\n"
        "  connect <n>  connect to device n of the list and store it\n"
        "  pair         forget the stored device, connect to the first found\n"
        "  forget       forget the stored device and stop connecting\n"
        "  help         this text"));
}

void printStatus() {
    auto &ble = BleMidiCentral::instance();
    Serial.printf("BLE: %s\n", BleMidiCentral::stateName(ble.state()));
    FoundDevice dev;
    if (ble.connectedDevice(dev))
        Serial.printf("Connected to: \"%s\" %s\n", dev.name,
                      formatAddr(dev.addr).c_str());
    StoredDevice stored = loadDevice();
    if (stored.valid)
        Serial.printf("Stored device: \"%s\" %s\n", stored.name,
                      formatAddr(stored.addr).c_str());
    else
        Serial.println(F("Stored device: none"));
}

void printList() {
    auto &ble = BleMidiCentral::instance();
    size_t shown = 0;
    for (size_t i = 0; i < ble.deviceCount(); ++i) {
        FoundDevice d = ble.device(i);
        if (!d.midi)
            continue;
        Serial.printf("  %u: \"%s\" %s  %d dBm\n", unsigned(i),
                      d.name[0] ? d.name : "(no name)",
                      formatAddr(d.addr).c_str(), d.rssi);
        ++shown;
    }
    if (!shown)
        Serial.println(F("  no BLE MIDI device found"));
}

unsigned long listScanEnd = 0;

void handleCommand(String line) {
    line.trim();
    int space = line.indexOf(' ');
    String cmd = space < 0 ? line : line.substring(0, space);
    String arg = space < 0 ? String() : line.substring(space + 1);
    arg.trim();
    cmd.toLowerCase();
    auto &ble = BleMidiCentral::instance();

    if (cmd.isEmpty()) {
        return;
    } else if (cmd == "help" || cmd == "?") {
        printHelp();
    } else if (cmd == "status") {
        printStatus();
    } else if (cmd == "scan") {
        unsigned long ms = arg.isEmpty() ? LIST_SCAN_MS : arg.toInt() * 1000UL;
        ms = constrain(ms, 1000UL, 60000UL);
        Serial.printf("Scanning for %lu s...\n", ms / 1000);
        ble.startListScan(ms);
        listScanEnd = millis() + ms + 200;
    } else if (cmd == "list") {
        printList();
    } else if (cmd == "connect") {
        long n = arg.toInt();
        FoundDevice d = ble.device(n);
        if (arg.isEmpty() || n < 0 || !d.midi || !ble.connectListed(n))
            Serial.println(F("Unknown device, run \"scan\" first"));
        else
            Serial.printf("Connecting to \"%s\"...\n", d.name);
    } else if (cmd == "pair") {
        pairFirstDevice();
    } else if (cmd == "forget") {
        forgetDevice();
        ble.stop();
        Serial.println(F("Forgot the stored device. Use \"pair\", \"connect\" "
                         "or a long press to connect again."));
    } else {
        Serial.printf("Unknown command \"%s\"\n", cmd.c_str());
        printHelp();
    }
}

void updateSerial() {
    static String line;
    while (Serial.available()) {
        char c = Serial.read();
        if (c == '\r' || c == '\n') {
            if (!line.isEmpty())
                handleCommand(line);
            line = "";
        } else if (line.length() < 64) {
            line += c;
        }
    }
    if (listScanEnd && millis() > listScanEnd &&
        !BleMidiCentral::instance().isListScanning()) {
        listScanEnd = 0;
        Serial.println(F("BLE MIDI devices found:"));
        printList();
    }
}

// -------------------------------------------------------------------------- //

void setup() {
    Serial.begin(115200);
    setLed(255, 0, 0);

    // MIDI routing
    midi_ble >> pipes >> midi_usb; // keyboard -> computer
    midi_ble >> pipes >> midi_trs; // keyboard -> TRS output
    midi_usb >> pipes >> midi_ble; // computer -> keyboard
    midi_usb >> pipes >> midi_trs; // computer -> TRS output
    midi_trs >> pipes >> midi_usb; // TRS input -> computer
    midi_trs >> pipes >> midi_ble; // TRS input -> BLE device
    midi_ble >> pipes >> activity; // LED
    midi_trs >> pipes >> activity; // LED

    Serial1.setPins(PIN_MIDI_RX, PIN_MIDI_TX);
    MIDI_Interface::beginAll();
    button.begin();

    auto &ble = BleMidiCentral::instance();
    ble.onConnected(onBleConnected);
    StoredDevice stored = loadDevice();
    if (stored.valid)
        ble.connectSaved(stored.addr, stored.name);
    else
        ble.connectFirst();
}

void loop() {
    MIDI_Interface::updateAll();
    updateButton();
    updateSerial();
    updateLed();

    if (connectedFlag) {
        connectedFlag = false;
        FoundDevice dev;
        if (BleMidiCentral::instance().connectedDevice(dev)) {
            StoredDevice stored = loadDevice();
            if (!stored.valid || ble_addr_cmp(&stored.addr, &dev.addr) != 0 ||
                strcmp(stored.name, dev.name) != 0)
                saveDevice(dev.addr, dev.name);
            Serial.printf("Connected to \"%s\" %s\n", dev.name,
                          formatAddr(dev.addr).c_str());
        }
    }
}

#pragma once

/**
 * BLE MIDI *central* for Control-Surface.
 *
 * Control-Surface only implements the BLE MIDI peripheral role. This file adds
 * the central role (the AtomS3 scans for and connects to a BLE MIDI keyboard or
 * controller) on top of the ESP-IDF NimBLE host bundled with arduino-esp32.
 *
 * It plugs into Control-Surface as a backend "Impl" for ESP32BLEBackend, so the
 * resulting interface is a regular Control-Surface MIDI interface: BLE MIDI
 * packet parsing, packet building, the sender thread and pipes all come from
 * the library.
 */

#include <Control_Surface.h>
#include <MIDI_Interfaces/BLEMIDI/ESP32Backend.hpp>
#include <MIDI_Interfaces/GenericBLEMIDI_Interface.hpp>

#include <host/ble_hs.h>
#include <MIDI_Interfaces/BLEMIDI/ESP32-NimBLE/ble-macro-fix.h>

#include <atomic>

/// A BLE MIDI device seen while scanning.
struct FoundDevice {
    ble_addr_t addr {};
    char name[32] {};
    int8_t rssi = 0;
    bool midi = false; ///< Advertises the BLE MIDI service.
};

class BleMidiCentral {
  public:
    enum class State : uint8_t {
        Starting,    ///< NimBLE host not synced yet.
        Idle,        ///< Nothing to do.
        Scanning,    ///< Looking for the target device.
        Connecting,  ///< Connection request sent.
        Discovering, ///< Connected, looking for the MIDI characteristic.
        Connected,   ///< Subscribed to MIDI notifications.
    };
    enum class Mode : uint8_t {
        Off,        ///< Don't connect to anything.
        Saved,      ///< Connect to the stored device only.
        FirstFound, ///< Connect to the first BLE MIDI device found.
    };
    /// Called (from the BLE task) when a device was connected successfully.
    using ConnectedCallback = void (*)(const ble_addr_t &id_addr,
                                       const char *name);

    static BleMidiCentral &instance();

    /// Keep scanning until the given device shows up, then connect to it.
    void connectSaved(const ble_addr_t &addr, const char *name);
    /// Connect to the first BLE MIDI device found.
    void connectFirst();
    /// Connect to an entry of the device list (see @ref startListScan).
    bool connectListed(size_t index);
    /// Stop connecting and drop the current connection.
    void stop();
    /// Scan for @p ms milliseconds and fill the device list, without
    /// connecting. Automatic connection resumes afterwards.
    void startListScan(uint32_t ms);
    bool isListScanning() const { return listScan.load(); }

    State state() const { return state_.load(); }
    Mode mode() const { return mode_.load(); }
    static const char *stateName(State s);
    size_t deviceCount() const;
    FoundDevice device(size_t index) const;
    /// Name and identity address of the connected device.
    bool connectedDevice(FoundDevice &out) const;

    void onConnected(ConnectedCallback cb) { connectedCb = cb; }

    // ---- Backend "Impl" interface used by cs::ESP32BLEBackend ---------- //
    static bool init(cs::MIDIBLEInstance &inst, cs::BLESettings settings);
    static void notify(cs::BLEConnectionHandle conn,
                       cs::BLECharacteristicHandle chr, cs::BLEDataView data);

  private:
    BleMidiCentral() = default;

    // NimBLE callbacks (run in the NimBLE host task)
    static void onSync();
    static void onReset(int reason);
    static int gapEvent(struct ble_gap_event *event, void *arg);
    static int onService(uint16_t conn, const struct ble_gatt_error *error,
                         const struct ble_gatt_svc *service, void *arg);
    static int onCharacteristic(uint16_t conn,
                                const struct ble_gatt_error *error,
                                const struct ble_gatt_chr *chr, void *arg);
    static int onDescriptor(uint16_t conn, const struct ble_gatt_error *error,
                            uint16_t chr_val_handle,
                            const struct ble_gatt_dsc *dsc, void *arg);
    static int onSubscribed(uint16_t conn, const struct ble_gatt_error *error,
                            struct ble_gatt_attr *attr, void *arg);

    void handleAdvertisement(const struct ble_gap_disc_desc &disc);
    void connectTo(const ble_addr_t &addr);
    void startScan();
    void restart();
    void subscribe();
    void resetConnection();
    bool isTarget(const FoundDevice &dev) const;

    cs::MIDIBLEInstance *midi = nullptr;
    std::atomic<State> state_ {State::Starting};
    std::atomic<Mode> mode_ {Mode::Off};
    std::atomic<bool> synced {false};
    std::atomic<bool> listScan {false};
    uint8_t ownAddrType = BLE_OWN_ADDR_PUBLIC;
    ConnectedCallback connectedCb = nullptr;

    // Target device for Mode::Saved
    ble_addr_t targetAddr {};
    char targetName[32] {};

    // Devices seen while scanning (protected by `lock`)
    static constexpr size_t MaxDevices = 16;
    FoundDevice devices[MaxDevices];
    size_t numDevices = 0;
    mutable portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;

    // Current connection
    uint16_t connHandle = BLE_HS_CONN_HANDLE_NONE;
    uint16_t svcStart = 0, svcEnd = 0;
    uint16_t chrValHandle = 0, cccdHandle = 0;
    bool securityTried = false;
    FoundDevice current;
};

/// Low-level BLE stack adapter, plugged into Control-Surface's ESP32 backend.
struct BleMidiCentralImpl {
    static bool init(cs::MIDIBLEInstance &inst, cs::BLESettings settings) {
        return BleMidiCentral::init(inst, settings);
    }
    static void notify(cs::BLEConnectionHandle conn,
                       cs::BLECharacteristicHandle chr, cs::BLEDataView data) {
        BleMidiCentral::notify(conn, chr, data);
    }
};

/// Control-Surface MIDI interface for the BLE MIDI central.
using BLEMIDICentral_Interface =
    cs::GenericBLEMIDI_Interface<cs::ESP32BLEBackend<BleMidiCentralImpl>>;

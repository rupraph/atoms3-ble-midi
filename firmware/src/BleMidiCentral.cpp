#include "BleMidiCentral.hpp"

#include <esp32-hal-log.h>
#include <host/ble_hs.h>
#include <host/util/util.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>
#include <services/gap/ble_svc_gap.h>

// Reuse Control-Surface's controller + NimBLE port initialization.
#include <MIDI_Interfaces/BLEMIDI/ESP32-NimBLE/init.hpp>
#include <MIDI_Interfaces/BLEMIDI/ESP32-NimBLE/ble-macro-fix.h>

#include <cstring>

extern "C" void ble_store_config_init(void);

// arduino-esp32 releases the BLE controller memory at boot unless a BLE
// library says it is in use. We talk to NimBLE directly, so say it here.
extern "C" bool bleInUse(void) { return true; }

static const char *TAG = "BLEMIDI";

// BLE MIDI service 03B80E5A-EDE8-4B33-A751-6CE34EC4C700 (little endian)
static const ble_uuid128_t MIDI_SERVICE_UUID =
    BLE_UUID128_INIT(0x00, 0xc7, 0xc4, 0x4e, 0xe3, 0x6c, 0x51, 0xa7, 0x33,
                     0x4b, 0xe8, 0xed, 0x5a, 0x0e, 0xb8, 0x03);
// BLE MIDI I/O characteristic 7772E5DB-3868-4112-A1A9-F2669D106BF3
static const ble_uuid128_t MIDI_CHAR_UUID =
    BLE_UUID128_INIT(0xf3, 0x6b, 0x10, 0x9d, 0x66, 0xf2, 0xa9, 0xa1, 0x12,
                     0x41, 0x68, 0x38, 0xdb, 0xe5, 0x72, 0x77);
static const ble_uuid16_t CCCD_UUID = BLE_UUID16_INIT(0x2902);

static bool isResolvablePrivate(const ble_addr_t &a) {
    // Random address with the two most significant bits equal to 0b01
    return a.type == BLE_ADDR_RANDOM && (a.val[5] & 0xC0) == 0x40;
}

BleMidiCentral &BleMidiCentral::instance() {
    static BleMidiCentral central;
    return central;
}

const char *BleMidiCentral::stateName(State s) {
    switch (s) {
        case State::Starting: return "starting";
        case State::Idle: return "idle";
        case State::Scanning: return "scanning";
        case State::Connecting: return "connecting";
        case State::Discovering: return "discovering";
        case State::Connected: return "connected";
    }
    return "?";
}

// -------------------------------------------------------------------------- //
// Control-Surface backend interface
// -------------------------------------------------------------------------- //

bool BleMidiCentral::init(cs::MIDIBLEInstance &inst, cs::BLESettings) {
    auto &self = instance();
    self.midi = &inst;
    if (!cs::midi_ble_nimble::init_hardware())
        return false;

    ble_hs_cfg.reset_cb = onReset;
    ble_hs_cfg.sync_cb = onSync;
    ble_hs_cfg.store_status_cb = ble_store_util_status_rr;
    // "Just works" bonding, keys stored in NVS so bonded devices reconnect.
    ble_hs_cfg.sm_io_cap = BLE_SM_IO_CAP_NO_IO;
    ble_hs_cfg.sm_bonding = 1;
    ble_hs_cfg.sm_mitm = 0;
    ble_hs_cfg.sm_sc = 1;
    ble_hs_cfg.sm_our_key_dist |= BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_hs_cfg.sm_their_key_dist |= BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_store_config_init();
    ble_svc_gap_device_name_set("AtomS3 BLE MIDI");

    nimble_port_freertos_init([](void *) {
        nimble_port_run(); // Returns only when nimble_port_stop() is called
        nimble_port_freertos_deinit();
    });
    return true;
}

void BleMidiCentral::notify(cs::BLEConnectionHandle conn,
                            cs::BLECharacteristicHandle chr,
                            cs::BLEDataView data) {
    // Central -> peripheral: BLE MIDI uses "write without response".
    int rc = ble_gattc_write_no_rsp_flat(conn.conn, chr.characteristic,
                                         data.data, data.length);
    if (rc != 0)
        ESP_LOGW(TAG, "write failed rc=%d", rc);
}

// -------------------------------------------------------------------------- //
// Public API (called from the Arduino loop)
// -------------------------------------------------------------------------- //

void BleMidiCentral::connectSaved(const ble_addr_t &addr, const char *name) {
    portENTER_CRITICAL(&lock);
    targetAddr = addr;
    strlcpy(targetName, name ? name : "", sizeof(targetName));
    portEXIT_CRITICAL(&lock);
    mode_ = Mode::Saved;
    restart();
}

void BleMidiCentral::connectFirst() {
    mode_ = Mode::FirstFound;
    restart();
}

bool BleMidiCentral::connectListed(size_t index) {
    FoundDevice dev;
    portENTER_CRITICAL(&lock);
    bool ok = index < numDevices;
    if (ok)
        dev = devices[index];
    portEXIT_CRITICAL(&lock);
    if (!ok)
        return false;
    connectSaved(dev.addr, dev.name);
    return true;
}

void BleMidiCentral::stop() {
    mode_ = Mode::Off;
    restart();
}

void BleMidiCentral::startListScan(uint32_t ms) {
    if (!synced)
        return;
    portENTER_CRITICAL(&lock);
    numDevices = 0;
    portEXIT_CRITICAL(&lock);
    ble_gap_disc_cancel();
    if (state_ == State::Connecting) {
        ble_gap_conn_cancel();
        state_ = State::Idle;
    }
    listScan = true;
    ble_gap_disc_params params {};
    params.passive = 0; // active scan: we also want the scan responses
    params.filter_duplicates = 0;
    int rc = ble_gap_disc(ownAddrType, ms, &params, gapEvent, nullptr);
    if (rc != 0) {
        ESP_LOGE(TAG, "list scan failed rc=%d", rc);
        listScan = false;
    }
}

size_t BleMidiCentral::deviceCount() const {
    portENTER_CRITICAL(&lock);
    size_t n = numDevices;
    portEXIT_CRITICAL(&lock);
    return n;
}

FoundDevice BleMidiCentral::device(size_t index) const {
    FoundDevice dev;
    portENTER_CRITICAL(&lock);
    if (index < numDevices)
        dev = devices[index];
    portEXIT_CRITICAL(&lock);
    return dev;
}

bool BleMidiCentral::connectedDevice(FoundDevice &out) const {
    if (state_ != State::Connected)
        return false;
    portENTER_CRITICAL(&lock);
    out = current;
    portEXIT_CRITICAL(&lock);
    return true;
}

// -------------------------------------------------------------------------- //
// Connection state machine
// -------------------------------------------------------------------------- //

/// Drop whatever is going on, then follow the current mode.
void BleMidiCentral::restart() {
    if (!synced)
        return; // onSync() will start things
    listScan = false;
    ble_gap_disc_cancel();
    if (state_ == State::Connecting)
        ble_gap_conn_cancel();
    if (connHandle != BLE_HS_CONN_HANDLE_NONE) {
        // The disconnect event will call startScan()
        ble_gap_terminate(connHandle, BLE_ERR_REM_USER_CONN_TERM);
        return;
    }
    startScan();
}

void BleMidiCentral::startScan() {
    if (mode_ == Mode::Off || connHandle != BLE_HS_CONN_HANDLE_NONE) {
        if (connHandle == BLE_HS_CONN_HANDLE_NONE)
            state_ = State::Idle;
        return;
    }
    portENTER_CRITICAL(&lock);
    numDevices = 0;
    portEXIT_CRITICAL(&lock);
    ble_gap_disc_params params {};
    params.passive = 0;
    params.filter_duplicates = 0;
    // Scan 50 % of the time so a pending reconnection doesn't hog the radio
    params.itvl = 160;  // 100 ms
    params.window = 80; // 50 ms
    int rc = ble_gap_disc(ownAddrType, BLE_HS_FOREVER, &params, gapEvent,
                          nullptr);
    if (rc == 0 || rc == BLE_HS_EALREADY) {
        state_ = State::Scanning;
        ESP_LOGI(TAG, "scanning (%s)",
                 mode_ == Mode::Saved ? "stored device" : "first MIDI device");
    } else {
        ESP_LOGE(TAG, "scan failed rc=%d", rc);
        state_ = State::Idle;
    }
}

bool BleMidiCentral::isTarget(const FoundDevice &dev) const {
    switch (mode_.load()) {
        case Mode::FirstFound: return dev.midi;
        case Mode::Saved:
            if (ble_addr_cmp(&dev.addr, &targetAddr) == 0)
                return true;
            // Bonded devices using privacy show up with a random resolvable
            // address: fall back to the name, the identity address is checked
            // once connected.
            return dev.midi && isResolvablePrivate(dev.addr) &&
                   targetName[0] && strcmp(dev.name, targetName) == 0;
        default: return false;
    }
}

void BleMidiCentral::handleAdvertisement(const ble_gap_disc_desc &disc) {
    ble_hs_adv_fields fields {};
    if (ble_hs_adv_parse_fields(&fields, disc.data, disc.length_data) != 0)
        return;
    bool midi = false;
    for (int i = 0; i < fields.num_uuids128; ++i)
        if (ble_uuid_cmp(&fields.uuids128[i].u, &MIDI_SERVICE_UUID.u) == 0)
            midi = true;

    // Merge advertisement and scan response data per address
    FoundDevice dev;
    portENTER_CRITICAL(&lock);
    size_t i = 0;
    while (i < numDevices && ble_addr_cmp(&devices[i].addr, &disc.addr) != 0)
        ++i;
    if (i == numDevices && numDevices < MaxDevices) {
        devices[i] = {};
        devices[i].addr = disc.addr;
        ++numDevices;
    }
    if (i < numDevices) {
        auto &d = devices[i];
        d.rssi = disc.rssi;
        d.midi |= midi;
        if (fields.name && fields.name_len > 0) {
            size_t n = std::min<size_t>(fields.name_len, sizeof(d.name) - 1);
            memcpy(d.name, fields.name, n);
            d.name[n] = '\0';
        }
        dev = d;
    }
    portEXIT_CRITICAL(&lock);

    if (listScan || i >= MaxDevices || state_ != State::Scanning)
        return;
    if (isTarget(dev))
        connectTo(dev.addr);
}

void BleMidiCentral::connectTo(const ble_addr_t &addr) {
    ble_gap_disc_cancel();
    // BLE MIDI asks for a short connection interval (7.5 - 15 ms)
    ble_gap_conn_params params {};
    params.scan_itvl = 16;
    params.scan_window = 16;
    params.itvl_min = 6;  // 7.5 ms
    params.itvl_max = 12; // 15 ms
    params.latency = 0;
    params.supervision_timeout = 200; // 2 s
    params.min_ce_len = 0;
    params.max_ce_len = 0;
    state_ = State::Connecting;
    int rc = ble_gap_connect(ownAddrType, &addr, 5000, &params, gapEvent,
                             nullptr);
    if (rc != 0) {
        ESP_LOGE(TAG, "connect failed rc=%d", rc);
        startScan();
    }
}

void BleMidiCentral::resetConnection() {
    connHandle = BLE_HS_CONN_HANDLE_NONE;
    svcStart = svcEnd = chrValHandle = cccdHandle = 0;
    securityTried = false;
}

void BleMidiCentral::subscribe() {
    static const uint8_t enable[2] {0x01, 0x00}; // notifications
    int rc = ble_gattc_write_flat(connHandle, cccdHandle, enable,
                                  sizeof(enable), onSubscribed, nullptr);
    if (rc != 0) {
        ESP_LOGE(TAG, "subscribe failed rc=%d", rc);
        ble_gap_terminate(connHandle, BLE_ERR_REM_USER_CONN_TERM);
    }
}

// -------------------------------------------------------------------------- //
// NimBLE callbacks
// -------------------------------------------------------------------------- //

void BleMidiCentral::onSync() {
    auto &self = instance();
    ble_hs_util_ensure_addr(0);
    ble_hs_id_infer_auto(0, &self.ownAddrType);
    self.synced = true;
    ESP_LOGI(TAG, "BLE host ready");
    self.startScan();
}

void BleMidiCentral::onReset(int reason) {
    auto &self = instance();
    self.synced = false;
    self.state_ = State::Starting;
    ESP_LOGE(TAG, "BLE host reset, reason=%d", reason);
}

int BleMidiCentral::gapEvent(ble_gap_event *event, void *) {
    auto &self = instance();
    switch (event->type) {
        case BLE_GAP_EVENT_DISC: self.handleAdvertisement(event->disc); break;

        case BLE_GAP_EVENT_DISC_COMPLETE:
            if (self.listScan) {
                self.listScan = false;
                if (self.state_ == State::Scanning ||
                    self.state_ == State::Idle)
                    self.startScan();
            }
            break;

        case BLE_GAP_EVENT_CONNECT: {
            if (event->connect.status != 0) {
                ESP_LOGW(TAG, "connection failed, status=%d",
                         event->connect.status);
                self.resetConnection();
                self.startScan();
                break;
            }
            self.connHandle = event->connect.conn_handle;
            self.state_ = State::Discovering;
            ble_gap_conn_desc desc;
            ble_gap_conn_find(self.connHandle, &desc);
            // Check the identity address of a device found by name only
            if (self.mode_ == Mode::Saved &&
                ble_addr_cmp(&desc.peer_id_addr, &self.targetAddr) != 0 &&
                ble_addr_cmp(&desc.peer_ota_addr, &self.targetAddr) != 0) {
                // Not bonded yet (identity unknown): accept the name match,
                // pairing below will reveal the identity address.
                if (isResolvablePrivate(desc.peer_id_addr)) {
                    ESP_LOGI(TAG, "connected by name match");
                } else {
                    ESP_LOGW(TAG, "not the stored device, disconnecting");
                    ble_gap_terminate(self.connHandle,
                                      BLE_ERR_REM_USER_CONN_TERM);
                    break;
                }
            }
            portENTER_CRITICAL(&self.lock);
            self.current = {};
            self.current.addr = desc.peer_id_addr;
            for (size_t i = 0; i < self.numDevices; ++i)
                if (ble_addr_cmp(&self.devices[i].addr,
                                 &desc.peer_ota_addr) == 0)
                    self.current = self.devices[i];
            self.current.addr = desc.peer_id_addr;
            portEXIT_CRITICAL(&self.lock);
            self.midi->handleConnect(cs::BLEConnectionHandle {self.connHandle});
            ESP_LOGI(TAG, "connected to \"%s\"", self.current.name);
            ble_gattc_exchange_mtu(self.connHandle, nullptr, nullptr);
            ble_gattc_disc_svc_by_uuid(self.connHandle, &MIDI_SERVICE_UUID.u,
                                       onService, nullptr);
        } break;

        case BLE_GAP_EVENT_DISCONNECT:
            ESP_LOGI(TAG, "disconnected, reason=%d", event->disconnect.reason);
            if (self.midi)
                self.midi->handleDisconnect(
                    cs::BLEConnectionHandle {event->disconnect.conn.conn_handle});
            self.resetConnection();
            self.startScan();
            break;

        case BLE_GAP_EVENT_MTU:
            ESP_LOGI(TAG, "MTU=%d", event->mtu.value);
            self.midi->handleMTU(cs::BLEConnectionHandle {event->mtu.conn_handle},
                                 event->mtu.value);
            break;

        case BLE_GAP_EVENT_NOTIFY_RX: {
            if (event->notify_rx.attr_handle != self.chrValHandle)
                break;
            auto data_gen = [om {event->notify_rx.om}]() mutable {
                if (!om)
                    return cs::BLEDataView {};
                cs::BLEDataView data {om->om_data, om->om_len};
                om = SLIST_NEXT(om, om_next);
                return data;
            };
            self.midi->handleData(
                cs::BLEConnectionHandle {event->notify_rx.conn_handle},
                cs::BLEDataGenerator {cs::compat::in_place, std::move(data_gen)},
                cs::BLEDataLifetime::ConsumeImmediately);
        } break;

        case BLE_GAP_EVENT_ENC_CHANGE:
            ESP_LOGI(TAG, "encryption change, status=%d",
                     event->enc_change.status);
            if (event->enc_change.status == 0 && self.cccdHandle &&
                self.state_ == State::Discovering) {
                // Identity address is known now that we are bonded
                ble_gap_conn_desc desc;
                if (ble_gap_conn_find(self.connHandle, &desc) == 0) {
                    portENTER_CRITICAL(&self.lock);
                    self.current.addr = desc.peer_id_addr;
                    portEXIT_CRITICAL(&self.lock);
                }
                self.subscribe();
            }
            break;

        case BLE_GAP_EVENT_REPEAT_PAIRING: {
            // The peer lost its bond: forget ours and pair again
            ble_gap_conn_desc desc;
            ble_gap_conn_find(event->repeat_pairing.conn_handle, &desc);
            ble_store_util_delete_peer(&desc.peer_id_addr);
            return BLE_GAP_REPEAT_PAIRING_RETRY;
        }

        default: break;
    }
    return 0;
}

int BleMidiCentral::onService(uint16_t conn, const ble_gatt_error *error,
                              const ble_gatt_svc *service, void *) {
    auto &self = instance();
    if (error->status == 0) {
        self.svcStart = service->start_handle;
        self.svcEnd = service->end_handle;
    } else if (error->status == BLE_HS_EDONE) {
        if (self.svcStart == 0) {
            ESP_LOGW(TAG, "no MIDI service");
            ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
        } else {
            ble_gattc_disc_chrs_by_uuid(conn, self.svcStart, self.svcEnd,
                                        &MIDI_CHAR_UUID.u, onCharacteristic,
                                        nullptr);
        }
    } else {
        ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
    }
    return 0;
}

int BleMidiCentral::onCharacteristic(uint16_t conn, const ble_gatt_error *error,
                                     const ble_gatt_chr *chr, void *) {
    auto &self = instance();
    if (error->status == 0) {
        self.chrValHandle = chr->val_handle;
    } else if (error->status == BLE_HS_EDONE) {
        if (self.chrValHandle == 0) {
            ESP_LOGW(TAG, "no MIDI characteristic");
            ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
        } else {
            ble_gattc_disc_all_dscs(conn, self.chrValHandle, self.svcEnd,
                                    onDescriptor, nullptr);
        }
    } else {
        ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
    }
    return 0;
}

int BleMidiCentral::onDescriptor(uint16_t conn, const ble_gatt_error *error,
                                 uint16_t, const ble_gatt_dsc *dsc, void *) {
    auto &self = instance();
    if (error->status == 0) {
        if (self.cccdHandle == 0 && ble_uuid_cmp(&dsc->uuid.u, &CCCD_UUID.u) == 0)
            self.cccdHandle = dsc->handle;
    } else if (error->status == BLE_HS_EDONE) {
        if (self.cccdHandle == 0) {
            ESP_LOGW(TAG, "no CCCD, assuming handle %d", self.chrValHandle + 1);
            self.cccdHandle = self.chrValHandle + 1;
        }
        self.subscribe();
    } else {
        ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
    }
    return 0;
}

int BleMidiCentral::onSubscribed(uint16_t conn, const ble_gatt_error *error,
                                 ble_gatt_attr *, void *) {
    auto &self = instance();
    uint16_t status = error->status;
    if (status == 0) {
        self.state_ = State::Connected;
        self.midi->handleSubscribe(cs::BLEConnectionHandle {conn},
                                   cs::BLECharacteristicHandle {self.chrValHandle},
                                   true);
        FoundDevice dev;
        portENTER_CRITICAL(&self.lock);
        dev = self.current;
        // From now on, reconnect to this device only
        self.targetAddr = dev.addr;
        strlcpy(self.targetName, dev.name, sizeof(self.targetName));
        portEXIT_CRITICAL(&self.lock);
        self.mode_ = Mode::Saved;
        ESP_LOGI(TAG, "MIDI ready");
        if (self.connectedCb)
            self.connectedCb(dev.addr, dev.name);
    } else if (!self.securityTried &&
               (status == BLE_HS_ATT_ERR(BLE_ATT_ERR_INSUFFICIENT_AUTHEN) ||
                status == BLE_HS_ATT_ERR(BLE_ATT_ERR_INSUFFICIENT_ENC))) {
        // The device wants an encrypted (bonded) link: pair, then retry
        // from the BLE_GAP_EVENT_ENC_CHANGE handler.
        ESP_LOGI(TAG, "pairing requested by the device");
        self.securityTried = true;
        ble_gap_security_initiate(conn);
    } else {
        ESP_LOGE(TAG, "subscription refused, status=%d", status);
        ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
    }
    return 0;
}

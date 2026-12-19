#!/usr/bin/env python3
"""Generate the KiCad 7 schematic of the AtomS3 MIDI TRS shield.

The schematic is the reference: after the first generation, edit it in KiCad
directly. Re-running this script overwrites it.
"""
import sys, uuid, copy
from pathlib import Path
from kiutils.schematic import Schematic
from kiutils.symbol import SymbolLib
from kiutils.items.common import Position, Property, Effects, Font, Justify, Stroke, PageSettings, TitleBlock
from kiutils.items.schitems import (SchematicSymbol, LocalLabel, Connection, NoConnect, Text,
                                    SymbolProjectInstance, SymbolProjectPath)

SYMLIB = Path("/usr/share/kicad/symbols")
OUT = Path(sys.argv[1])
PROJECT = OUT.stem

sch = Schematic.create_new()
sch.version = 20230121
sch.generator = "eeschema"
sch.uuid = str(uuid.uuid4())
sch.paper = PageSettings(paperSize="A4")
sch.titleBlock = TitleBlock(title="AtomS3 MIDI TRS shield (IN + OUT)", date="2026-12-19", revision="2.0",
                            comments={1: "MIDI 1.0 3.3 V output (MIDI Association electrical spec update, 2014)",
                                      2: "TRS type A input and output on 3.5 mm jacks",
                                      3: "MIDI IN: H11L1 optocoupler, 3.3 V supply"})
lib_cache = {}

def lib_symbol(lib, name):
    key = f"{lib}:{name}"
    if key not in lib_cache:
        L = SymbolLib.from_file(str(SYMLIB / f"{lib}.kicad_sym"))
        s = copy.deepcopy([x for x in L.symbols if x.entryName == name][0])
        s.libraryNickname = lib
        lib_cache[key] = s
        sch.libSymbols.append(s)
    return lib_cache[key]

G = 1.27
def snap(v): return round(round(v / G) * G, 4)

def place(lib, name, ref, value, footprint, x, y, angle=0, datasheet="~",
          ref_at=(0, -5.08), val_at=(0, 5.08), justify=None):
    ls = lib_symbol(lib, name)
    s = SchematicSymbol()
    s.libraryNickname, s.entryName = lib, name
    s.position = Position(X=x, Y=y, angle=angle)
    s.unit = 1
    power = ref.startswith("#")
    s.inBom = s.onBoard = not power
    s.uuid = str(uuid.uuid4())
    props = [("Reference", ref, ref_at, power), ("Value", value, val_at, name == "PWR_FLAG"),
             ("Footprint", footprint, (0, 0), True), ("Datasheet", datasheet, (0, 0), True)]
    for i, (k, v, (dx, dy), hide) in enumerate(props):
        eff = Effects(font=Font(height=1.27, width=1.27), hide=hide)
        if justify:
            eff.justify = Justify(horizontally=justify)
        s.properties.append(Property(key=k, value=v, id=i, position=Position(X=round(x + dx, 4), Y=round(y + dy, 4), angle=0), effects=eff))
    s.pins = {p.number: str(uuid.uuid4()) for u in ls.units for p in u.pins}
    s.instances = [SymbolProjectInstance(name=PROJECT, paths=[SymbolProjectPath(sheetInstancePath=f"/{sch.uuid}", reference=ref, unit=1)])]
    sch.schematicSymbols.append(s)
    return s

def pin_point(sym, number):
    ls = lib_cache[f"{sym.libraryNickname}:{sym.entryName}"]
    p = [p for u in ls.units for p in u.pins if p.number == number][0]
    # library: y up ; schematic: y down. Only 0/180 symbol rotations used here.
    px, py = p.position.X, -p.position.Y
    if sym.position.angle == 180: px, py = -px, -py
    if sym.position.angle == 90: px, py = py, -px
    if sym.position.angle == 270: px, py = -py, px
    pa = (p.position.angle + sym.position.angle) % 360
    return snap(sym.position.X + px), snap(sym.position.Y + py), pa

def wire(x1, y1, x2, y2):
    w = Connection(type="wire", points=[Position(X=x1, Y=y1), Position(X=x2, Y=y2)], stroke=Stroke(width=0, type="default"), uuid=str(uuid.uuid4()))
    sch.graphicalItems.append(w)

pwr_count = [0]
def connect(sym, number, net, stub=5.08):
    """Draw a stub out of the pin and put a label / power symbol on its end."""
    x, y, pa = pin_point(sym, number)
    # pin angle: direction from the connection point towards the body
    dx, dy = {0: (-1, 0), 180: (1, 0), 90: (0, 1), 270: (0, -1)}[pa]
    ex, ey = snap(x + dx * stub), snap(y + dy * stub)
    wire(x, y, ex, ey)
    if net in ("+3V3", "GND"):
        pwr_count[0] += 1
        if net == "GND" and dy < 0:   # stub going up: flip the GND symbol
            place("power", net, f"#PWR0{pwr_count[0]:02d}", net, "", ex, ey, angle=180, val_at=(0, -3.81))
        elif net == "+3V3" and dy > 0:
            place("power", net, f"#PWR0{pwr_count[0]:02d}", net, "", ex, ey, angle=180, val_at=(0, 3.81))
        else:
            place("power", net, f"#PWR0{pwr_count[0]:02d}", net, "", ex, ey,
                  val_at=(0, 3.81) if net == "GND" else (0, -3.81))
    else:
        angle = {(-1, 0): 180, (1, 0): 0, (0, 1): 270, (0, -1): 90}[(dx, dy)]
        lab = LocalLabel(text=net, position=Position(X=ex, Y=ey, angle=angle),
                         effects=Effects(font=Font(height=1.27, width=1.27), justify=Justify(horizontally="right" if angle in (180, 270) else "left")),
                         uuid=str(uuid.uuid4()))
        sch.labels.append(lab)

def nc(sym, number):
    x, y, _ = pin_point(sym, number)
    sch.noConnects.append(NoConnect(position=Position(X=x, Y=y), uuid=str(uuid.uuid4())))

def note(text, x, y, size=1.27):
    sch.texts.append(Text(text=text.replace("\n", "\\n"), position=Position(X=x, Y=y, angle=0),
                          effects=Effects(font=Font(height=size, width=size), justify=Justify(horizontally="left")), uuid=str(uuid.uuid4())))

FP_HDR = "Connector_PinHeader_2.54mm:PinHeader_1x{n:02d}_P2.54mm_Vertical"
# --- AtomS3 Lite bottom headers -------------------------------------------
J2 = place("Connector_Generic", "Conn_01x05", "J2", "AtomS3 G5-G8 side", FP_HDR.format(n=5), 50.8, 63.5,
           ref_at=(3.81, -2.54), val_at=(3.81, 0), justify="left")
J3 = place("Connector_Generic", "Conn_01x04", "J3", "AtomS3 G39-GND side", FP_HDR.format(n=4), 50.8, 91.44,
           ref_at=(3.81, -1.27), val_at=(3.81, 1.27), justify="left")
connect(J2, "1", "+3V3"); connect(J2, "2", "MIDI_TX"); connect(J2, "3", "MIDI_RX")
for n in ("4", "5"): nc(J2, n)
for n in ("1", "2", "3"): nc(J3, n)
connect(J3, "4", "GND")
note("AtomS3 Lite bottom headers (male pins on the shield)\nJ2: 3V3, G5 (MIDI TX), G6 (MIDI RX), G7, G8\nJ3: G39, G38, 5V, GND", 30.48, 109.22)

# --- Idle pull-up and buffer ------------------------------------------------
R3 = place("Device", "R", "R3", "10k", "Resistor_SMD:R_0805_2012Metric", 83.82, 60.96,
           ref_at=(2.54, -1.27), val_at=(2.54, 1.27), justify="left")
connect(R3, "1", "+3V3"); connect(R3, "2", "MIDI_TX")
U1 = place("74xGxx", "74LVC1G125", "U1", "74LVC1G125", "Package_TO_SOT_SMD:SOT-23-5", 114.3, 83.82,
           datasheet="https://www.ti.com/lit/ds/symlink/sn74lvc1g125.pdf",
           ref_at=(5.08, -8.89), val_at=(5.08, -6.35), justify="left")
connect(U1, "2", "MIDI_TX"); connect(U1, "1", "GND"); connect(U1, "3", "GND"); connect(U1, "5", "+3V3")
C1 = place("Device", "C", "C1", "100n", "Capacitor_SMD:C_0805_2012Metric", 93.98, 109.22,
           ref_at=(2.54, -1.27), val_at=(2.54, 1.27), justify="left")
connect(C1, "1", "+3V3"); connect(C1, "2", "GND")
note("U1 buffers the GPIO (OE tied low = always on).\nR3 keeps the line idle (high) while the ESP32 boots.\nC1 close to U1.", 101.6, 124.46)

# --- MIDI 3.3 V output (MIDI 1.0 electrical spec update) --------------------
R1 = place("Device", "R", "R1", "33R", "Resistor_SMD:R_0805_2012Metric", 152.4, 63.5, angle=90,
           ref_at=(0, -2.54), val_at=(0, 2.54))
connect(R1, "2", "MIDI_SOURCE"); connect(R1, "1", "+3V3")
R2 = place("Device", "R", "R2", "10R", "Resistor_SMD:R_0805_2012Metric", 152.4, 83.82, angle=90,
           ref_at=(0, -2.54), val_at=(0, 2.54))
connect(R2, "2", "MIDI_SINK")
x1, y1, _ = pin_point(U1, "4"); x2, y2, _ = pin_point(R2, "1"); wire(x1, y1, x2, y2)
sch.labels.append(LocalLabel(text="BUF_OUT", position=Position(X=snap((x1 + x2) / 2), Y=y1, angle=0),
                             effects=Effects(font=Font(height=1.27, width=1.27), justify=Justify(horizontally="left", vertically="bottom")),
                             uuid=str(uuid.uuid4())))
note("3.3 V MIDI output:\nRA = 33R to the current source (DIN pin 4)\nRC = 10R to the current sink (DIN pin 5)", 139.7, 45.72)

# --- Jack -------------------------------------------------------------------
J1 = place("Connector_Audio", "AudioJack3", "J1", "MIDI OUT TRS 3.5 mm (PJ-3136-B)", "atoms3-midi-shield:Jack_3.5mm_XKB_PJ-3136-B_Horizontal",
           203.2, 76.2, angle=180, datasheet="https://www.lcsc.com/datasheet/C381131.pdf",
           ref_at=(-2.54, -10.16), val_at=(-2.54, -7.62), justify="left")
connect(J1, "T", "MIDI_SINK"); connect(J1, "R", "MIDI_SOURCE"); connect(J1, "S", "GND")
note("TRS type A (MIDI Association RP-054):\n  Tip = sink (DIN 5), Ring = source (DIN 4), Sleeve = DIN 2\nType B devices: use a type B adapter cable.\nJ1: XKB PJ-3136-B, LCSC C381131 (T = pin 2, R = pin 3, S = pin 4)", 165.1, 101.6)

# --- MIDI IN (MIDI 1.0 receiver, optocoupler on 3.3 V) ----------------------
J4 = place("Connector_Audio", "AudioJack3", "J4", "MIDI IN TRS 3.5 mm (PJ-3136-B)", "atoms3-midi-shield:Jack_3.5mm_XKB_PJ-3136-B_Horizontal",
           45.72, 157.48, angle=0, datasheet="https://www.lcsc.com/datasheet/C381131.pdf",
           ref_at=(0, -10.16), val_at=(0, -7.62))
connect(J4, "T", "MIDI_IN_SINK"); connect(J4, "R", "MIDI_IN_SOURCE"); nc(J4, "S")
R4 = place("Device", "R", "R4", "220R", "Resistor_SMD:R_0805_2012Metric", 81.28, 147.32, angle=90,
           ref_at=(0, -2.54), val_at=(0, 2.54))
connect(R4, "1", "MIDI_IN_SOURCE"); connect(R4, "2", "OPTO_A")
D1 = place("Device", "D", "D1", "1N4148W", "Diode_SMD:D_SOD-123", 81.28, 170.18,
           datasheet="https://www.vishay.com/docs/85748/1n4148w.pdf", ref_at=(0, -2.54), val_at=(0, 2.54))
connect(D1, "1", "OPTO_A"); connect(D1, "2", "MIDI_IN_SINK")
U2 = place("Isolator", "H11L1", "U2", "H11L1 (3.3 V)", "Package_DIP:SMDIP-6_W9.53mm", 129.54, 157.48,
           datasheet="https://www.onsemi.com/pdf/datasheet/h11l3m-d.pdf",
           ref_at=(8.89, -6.35), val_at=(8.89, -3.81), justify="left")
connect(U2, "1", "OPTO_A"); connect(U2, "2", "MIDI_IN_SINK"); nc(U2, "3")
connect(U2, "4", "MIDI_RX", stub=7.62); connect(U2, "5", "GND"); connect(U2, "6", "+3V3")
R5 = place("Device", "R", "R5", "470R", "Resistor_SMD:R_0805_2012Metric", 157.48, 147.32,
           ref_at=(2.54, -1.27), val_at=(2.54, 1.27), justify="left")
connect(R5, "1", "+3V3"); connect(R5, "2", "MIDI_RX")
C2 = place("Device", "C", "C2", "100n", "Capacitor_SMD:C_0805_2012Metric", 175.26, 152.4,
           ref_at=(2.54, -1.27), val_at=(2.54, 1.27), justify="left")
connect(C2, "1", "+3V3"); connect(C2, "2", "GND")
note("MIDI IN, TRS type A: Ring = source (DIN 4), Tip = sink (DIN 5), Sleeve not connected.\nR4 limits the LED current, D1 protects the LED against reverse voltage.\nH11L1: Schmitt trigger output, open collector, VCC 3 to 15 V. R5 pulls MIDI_RX up\n(idle high, matches the UART). C2 close to U2. J4: XKB PJ-3136-B, LCSC C381131.", 30.48, 190.5)

# --- Power flags -------------------------------------------------------------
F1 = place("power", "PWR_FLAG", "#FLG01", "PWR_FLAG", "", 30.48, 40.64)
F2 = place("power", "PWR_FLAG", "#FLG02", "PWR_FLAG", "", 40.64, 40.64)
for f, net in ((F1, "+3V3"), (F2, "GND")):
    x, y, _ = pin_point(f, "1")
    wire(x, y, x, snap(y + 5.08))
    pwr_count[0] += 1
    place("power", net, f"#PWR0{pwr_count[0]:02d}", net, "", x, snap(y + 5.08),
          angle=0 if net == "GND" else 180, val_at=(0, 3.81))

sch.sheetInstances = []
from kiutils.items.schitems import HierarchicalSheetInstance
sch.sheetInstances.append(HierarchicalSheetInstance(instancePath="/", page="1"))
sch.to_file(str(OUT))
print("written", OUT)

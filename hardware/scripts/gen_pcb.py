#!/usr/bin/env python3
"""Place the AtomS3 MIDI TRS shield PCB (KiCad 7 pcbnew API).

Usage: gen_pcb.py <project.kicad_sch> <netlist.net> <out.kicad_pcb>

Places footprints, board outline, GND pours and silkscreen. Tracks are then
routed with Freerouting (see route.sh), the board is the reference afterwards.

Coordinates: front (F) side faces the AtomS3. All components except the
headers are on the back (B) side. The AtomS3 USB-C end is at the bottom (+y).
"""
import re
import sys
import pcbnew
from kiutils.schematic import Schematic

SCH, NET, OUT = sys.argv[1:4]
FPLIB = "/usr/share/kicad/footprints"
import os
PROJLIB = os.path.join(os.path.dirname(os.path.abspath(OUT)), "atoms3-midi-shield.pretty")
mm = pcbnew.FromMM

# ---------------------------------------------------------------- geometry ---
X0, Y0, W, H = 100.0, 100.0, 24.0, 24.0  # board = AtomS3 footprint
CX = X0 + W / 2
COL = 15.24 / 2        # header columns: 6 x 2.54 mm apart, centred
ROW0 = Y0 + 7.0        # first row (3V3), measured from the end opposite USB
P = 2.54
JACK_ROT = 90
RV = 90

board = pcbnew.BOARD()
ds = board.GetDesignSettings()
ds.SetBoardThickness(mm(1.6))
ds.m_TrackMinWidth = mm(0.2)
ds.m_MinClearance = mm(0.2)
ds.m_ViasMinSize = mm(0.6)
ds.m_MinThroughDrill = mm(0.3)
ds.m_CopperEdgeClearance = mm(0.3)
ds.m_MinSilkTextHeight = mm(0.5)
nc = ds.m_NetSettings.m_DefaultNetClass
nc.SetClearance(mm(0.2)); nc.SetTrackWidth(mm(0.3))
nc.SetViaDiameter(mm(0.6)); nc.SetViaDrill(mm(0.3))

# ---------------------------------------------------------------- netlist ---
sch = Schematic.from_file(SCH)
sym_uuid = {}
for s in sch.schematicSymbols:
    ref = [p.value for p in s.properties if p.key == "Reference"][0]
    if not ref.startswith("#"):
        sym_uuid[ref] = s.uuid
values = {}
for s in sch.schematicSymbols:
    props = {p.key: p.value for p in s.properties}
    values[props["Reference"]] = (props["Value"], props["Footprint"])

net_of = {}  # (ref, pad) -> net name
for m in re.finditer(r'\(net \(code "?\d+"?\) \(name "([^"]+)"\)((?:\s*\(node[^\n]*\))*)', open(NET).read()):
    name = m.group(1)
    if name.startswith("unconnected"):
        continue
    for ref, pin in re.findall(r'\(ref "([^"]+)"\) \(pin "([^"]+)"\)', m.group(2)):
        net_of[(ref, pin)] = name
nets = {}
for name in sorted(set(net_of.values())):
    ni = pcbnew.NETINFO_ITEM(board, name)
    board.Add(ni)
    nets[name] = ni

# ---------------------------------------------------------------- parts ---
def add(ref, x, y, rot=0, back=True):
    value, fpid = values[ref]
    lib, name = fpid.split(":")
    path = f"{PROJLIB}" if lib == "atoms3-midi-shield" else f"{FPLIB}/{lib}.pretty"
    fp = pcbnew.FootprintLoad(path, name)
    fp.SetReference(ref)
    fp.SetValue(value)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetPath(pcbnew.KIID_PATH(f"/{sym_uuid[ref]}"))
    board.Add(fp)
    fp.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
    fp.SetOrientationDegrees(rot)
    if back:
        fp.Flip(fp.GetPosition(), False)
    for pad in fp.Pads():
        n = net_of.get((ref, pad.GetNumber()))
        if n:
            pad.SetNet(nets[n])
    fp.Value().SetVisible(False)
    return fp

# Headers, male pins on the front towards the AtomS3 (bottom view of the
# AtomS3 is mirrored: its 3V3/G5-G8 side is on the right seen from the front).
add("J2", CX + COL, ROW0, back=False)            # 3V3, G5, G6, G7, G8
add("J3", CX - COL, ROW0 + P, back=False)        # G39, G38, 5V, GND
# TRS jack on the back, entirely on the board, opening flush with the edge
# opposite the USB-C connector
JACK_Y = Y0 + 4.45          # pin T row; the nozzle tip is 4.4 mm before it
add("J1", CX, JACK_Y, rot=JACK_ROT)
# Small parts below the jack, on the back
add("C1", 106.3, 116.6, rot=270)
add("U1", 109.0, 116.6, rot=90)
add("R2", 111.7, 116.6, rot=270)
add("R1", 113.7, 116.6, rot=270)
add("R3", 115.9, 116.6, rot=270)
for fp in board.GetFootprints():
    r = fp.Reference()
    r.SetTextSize(pcbnew.VECTOR2I(mm(0.6), mm(0.6)))
    r.SetTextThickness(mm(0.1))
    if fp.GetReference() in ("R1", "R2", "R3", "C1", "U1"):
        r.SetVisible(False)     # no room: see the fab layer / assembly drawing
    elif fp.GetReference() == "J1":
        r.SetPosition(pcbnew.VECTOR2I(mm(CX), mm(Y0 + 8.0)))
    elif fp.GetReference() in ("J2", "J3"):
        r.SetVisible(False)

# ---------------------------------------------------------------- tracks ---
def track(net, layer, pts, w=0.3):
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(pcbnew.VECTOR2I(mm(xa), mm(ya)))
        t.SetEnd(pcbnew.VECTOR2I(mm(xb), mm(yb)))
        t.SetWidth(mm(w)); t.SetLayer(layer); t.SetNet(nets[net])
        board.Add(t)

def via(net, x, y):
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
    v.SetWidth(mm(0.6)); v.SetDrill(mm(0.3)); v.SetNet(nets[net])
    board.Add(v)

F, B = pcbnew.F_Cu, pcbnew.B_Cu
# +3V3 (front): header -> right channel -> trunk along y=119.4, vias to R1, R3, U1/C1
track("+3V3", F, [(119.62, 107.0), (118.0, 108.62), (118.0, 119.4), (107.6, 119.4)], w=0.4)
for x in (113.7, 115.9):
    track("+3V3", F, [(x, 119.4), (x, 118.8)], w=0.4)
    via("+3V3", x, 118.8)
    track("+3V3", B, [(x, 118.8), (x, 117.51)], w=0.4)
via("+3V3", 107.6, 119.4)
track("+3V3", B, [(107.6, 119.4), (108.05, 118.95), (108.05, 117.74)], w=0.4)
track("+3V3", B, [(106.3, 117.55), (106.5, 117.74), (108.05, 117.74)], w=0.4)
# MIDI_TX: header (back) -> right channel -> R3 pull-up; front trunk y=113 -> U1 input
track("/MIDI_TX", B, [(119.62, 109.54), (117.2, 111.96), (117.2, 113.0)])
via("/MIDI_TX", 117.2, 113.0)
track("/MIDI_TX", B, [(117.2, 113.0), (115.9, 114.3), (115.9, 115.69)])
track("/MIDI_TX", F, [(117.2, 113.0), (109.0, 113.0), (109.0, 113.6)])
via("/MIDI_TX", 109.0, 113.6)
track("/MIDI_TX", B, [(109.0, 113.6), (109.0, 115.46)])
# BUF_OUT: U1 output -> R2 (10R)
track("/BUF_OUT", B, [(109.95, 117.74), (110.4, 117.74), (110.63, 117.51), (111.7, 117.51)])
# MIDI_SINK: R2 -> jack tip (left T pad), under the jack body
track("/MIDI_SINK", B, [(111.7, 115.69), (111.7, 114.0), (110.6, 112.9), (110.6, 105.5), (109.55, 104.45), (108.85, 104.45)])
# MIDI_SOURCE: R1 -> jack ring (right R pad)
track("/MIDI_SOURCE", B, [(113.7, 115.69), (113.7, 114.6), (113.43, 114.33), (113.43, 108.6), (114.38, 107.65), (115.15, 107.65)])
# The jack has two legs per contact: tie them on the front
track("/MIDI_SINK", F, [(108.85, 104.45), (109.9, 103.4), (114.1, 103.4), (115.15, 104.45)])
track("/MIDI_SOURCE", F, [(108.85, 107.65), (115.15, 107.65)])
# GND
track("GND", B, [(108.05, 115.46), (107.4, 115.65), (106.3, 115.65)])
track("GND", B, [(109.95, 115.46), (110.4, 114.9)])
via("GND", 110.4, 114.9)
for x, y in ((102.2, 121.0), (121.8, 121.0), (102.2, 104.0), (121.8, 104.0), (106.0, 121.5), (118.0, 121.5), (112.0, 123.0)):
    via("GND", x, y)

# ---------------------------------------------------------------- outline ---
def seg(layer, x1, y1, x2, y2, w=0.1):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pcbnew.VECTOR2I(mm(x1), mm(y1)))
    s.SetEnd(pcbnew.VECTOR2I(mm(x2), mm(y2)))
    s.SetLayer(layer); s.SetWidth(mm(w))
    board.Add(s)

def arc(layer, sx, sy, mx, my, ex, ey, w=0.1):
    a = pcbnew.PCB_SHAPE(board)
    a.SetShape(pcbnew.SHAPE_T_ARC)
    a.SetArcGeometry(pcbnew.VECTOR2I(mm(sx), mm(sy)), pcbnew.VECTOR2I(mm(mx), mm(my)),
                     pcbnew.VECTOR2I(mm(ex), mm(ey)))
    a.SetLayer(layer); a.SetWidth(mm(w))
    board.Add(a)

R = 2.0  # corner radius, close to the AtomS3 case
E = pcbnew.Edge_Cuts
x1, y1, x2, y2 = X0, Y0, X0 + W, Y0 + H
seg(E, x1 + R, y1, x2 - R, y1); seg(E, x2, y1 + R, x2, y2 - R)
seg(E, x2 - R, y2, x1 + R, y2); seg(E, x1, y2 - R, x1, y1 + R)
import math
k = R * (1 - math.sqrt(0.5))
arc(E, x2 - R, y1, x2 - k, y1 + k, x2, y1 + R); arc(E, x2, y2 - R, x2 - k, y2 - k, x2 - R, y2)
arc(E, x1 + R, y2, x1 + k, y2 - k, x1, y2 - R); arc(E, x1, y1 + R, x1 + k, y1 + k, x1 + R, y1)

# ---------------------------------------------------------------- pours ---
for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(nets["GND"])
    z.SetLocalClearance(mm(0.3))
    z.SetMinThickness(mm(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THT_THERMAL)  # SMD pads solid
    z.SetThermalReliefGap(mm(0.3))
    z.SetThermalReliefSpokeWidth(mm(0.4))
    o = z.Outline(); o.NewOutline()
    for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
        o.Append(mm(x), mm(y))
    board.Add(z)

# ---------------------------------------------------------------- silk ---
def text(s, x, y, size=0.8, layer=pcbnew.B_SilkS, rot=0):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s)
    t.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
    t.SetLayer(layer)
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(size * 0.15))
    t.SetTextAngleDegrees(rot)
    if layer in (pcbnew.B_SilkS, pcbnew.B_Fab):
        t.SetMirrored(True)
    board.Add(t)

text("MIDI", X0 + 3.0, Y0 + 2.6, 0.8)
text("OUT", X0 + 3.0, Y0 + 3.8, 0.8)
text("AtomS3 BLE MIDI", CX, Y0 + 20.6, 0.8)
text("TRS type A", CX, Y0 + 21.9, 0.8)
text("USB-C side", CX, Y0 + H - 1.0, 0.7, layer=pcbnew.F_SilkS)

pcbnew.SaveBoard(OUT, board)
# Fill the zones on the reloaded board (filling a board built in memory crashes)
board = pcbnew.LoadBoard(OUT)
filler = pcbnew.ZONE_FILLER(board)
filler.Fill(board.Zones())
pcbnew.SaveBoard(OUT, board)
print("saved", OUT)

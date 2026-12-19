#!/usr/bin/env python3
"""Build the AtomS3 MIDI IN/OUT TRS shield PCB (KiCad 7 pcbnew API).

Usage: gen_pcb.py <project.kicad_sch> <netlist.net> <out.kicad_pcb>

Places footprints, routes the tracks, draws the outline, GND pours and
silkscreen. The generated board is the reference afterwards: edit it in KiCad.

Coordinates: front (F) side faces the AtomS3. All components except the
headers are on the back (B) side. The AtomS3 USB-C end is at the bottom (+y).
The board extends EXT mm beyond the AtomS3 at the top for the two jacks.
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
X0, Y0, W, H = 100.0, 100.0, 24.0, 24.0  # AtomS3 footprint
EXT = 15.0             # extension beyond the AtomS3 for the jacks
YT = Y0 - EXT          # top edge of the board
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
# TRS jacks on the back, entirely on the board, openings flush with the top
# edge (opposite the USB-C connector): J4 = MIDI IN (left), J1 = MIDI OUT (right)
JACK_Y = YT + 4.45          # pin T row; the nozzle tip is 4.4 mm before it
JDX = 5.5
add("J4", CX - JDX, JACK_Y, rot=JACK_ROT)
add("J1", CX + JDX, JACK_Y, rot=JACK_ROT)
# MIDI IN: optocoupler just below the jacks, R4/D1 on its left, R5/C2 on its right
add("U2", CX, 104.5, rot=0)
add("R4", 101.6, 104.0, rot=90)
add("D1", 104.0, 105.8, rot=270)
add("R5", 119.3, 103.6, rot=270)
add("C2", 122.2, 103.6, rot=270)
# MIDI OUT parts at the USB-C end, on the back
add("C1", 106.3, 116.6, rot=270)
add("U1", 109.0, 116.6, rot=90)
add("R2", 111.7, 116.6, rot=270)
add("R1", 113.7, 116.6, rot=270)
add("R3", 115.9, 116.6, rot=270)
for fp in board.GetFootprints():
    r = fp.Reference()
    r.SetTextSize(pcbnew.VECTOR2I(mm(0.6), mm(0.6)))
    r.SetTextThickness(mm(0.1))
    r.SetVisible(False)     # no room: see the fab layer / assembly drawing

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
JT, JR = JACK_Y, JACK_Y + 3.2          # T and R pad rows of both jacks
I_L, I_R = CX - JDX - 3.15, CX - JDX + 3.15   # J4 pad columns (103.35, 109.65)
O_L, O_R = CX + JDX - 3.15, CX + JDX + 3.15   # J1 pad columns (114.35, 120.65)
PEG_TIE = YT + 3.2                     # tie tracks pass above the jack pegs

# ---- MIDI OUT --------------------------------------------------------------
# +3V3 (front): header -> right channel -> trunk along y=119.4, vias to R1, R3, U1/C1
track("+3V3", F, [(119.62, 107.0), (118.0, 108.62), (118.0, 119.4), (107.6, 119.4)], w=0.4)
for x in (113.7, 115.9):
    track("+3V3", F, [(x, 119.4), (x, 118.8)], w=0.4)
    via("+3V3", x, 118.8)
    track("+3V3", B, [(x, 118.8), (x, 117.51)], w=0.4)
via("+3V3", 107.6, 119.4)
track("+3V3", B, [(107.6, 119.4), (108.05, 118.95), (108.05, 117.74)], w=0.4)
track("+3V3", B, [(106.3, 117.55), (106.5, 117.74), (108.05, 117.74)], w=0.4)
# MIDI_TX (back): header -> R3 pull-up and U1 input along y=113
track("/MIDI_TX", B, [(119.62, 109.54), (117.2, 111.96), (117.2, 113.0), (115.9, 114.3), (115.9, 115.69)])
track("/MIDI_TX", B, [(117.2, 113.0), (109.0, 113.0), (109.0, 115.46)])
# BUF_OUT: U1 output -> R2 (10R)
track("/BUF_OUT", B, [(109.95, 117.74), (110.4, 117.74), (110.63, 117.51), (111.7, 117.51)])
# MIDI_SINK / MIDI_SOURCE: via next to R2 / R1, then up on the front through
# the channel between the two jacks
via("/MIDI_SINK", 111.7, 114.3)
track("/MIDI_SINK", B, [(111.7, 115.69), (111.7, 114.3)])
track("/MIDI_SINK", F, [(111.7, 114.3), (111.5, 114.1), (111.5, JT), (O_L, JT)])
via("/MIDI_SOURCE", 113.7, 114.3)
track("/MIDI_SOURCE", B, [(113.7, 115.69), (113.7, 114.3)])
track("/MIDI_SOURCE", F, [(113.7, 114.3), (112.5, 113.1), (112.5, JR), (O_L, JR)])
# The jacks have two legs per contact: tie them on the front
track("/MIDI_SINK", F, [(O_L, JT), (O_L + 1.25, PEG_TIE), (O_R - 1.25, PEG_TIE), (O_R, JT)])
track("/MIDI_SOURCE", F, [(O_L, JR), (O_R, JR)])
track("/MIDI_IN_SINK", F, [(I_L, JT), (I_L + 1.25, PEG_TIE), (I_R - 1.25, PEG_TIE), (I_R, JT)])
track("/MIDI_IN_SOURCE", F, [(I_L, JR), (I_R, JR)])
# GND of the output stage
track("GND", B, [(108.05, 115.46), (107.4, 115.65), (106.3, 115.65)])
track("GND", B, [(109.95, 115.46), (110.4, 114.9)])
via("GND", 110.4, 114.9)

# ---- MIDI IN ---------------------------------------------------------------
# Ring (source) -> R4 along the left edge
track("/MIDI_IN_SOURCE", B, [(I_L, JR), (101.6, JR), (101.6, 103.09)])
# R4 -> OPTO_A -> D1 cathode -> U2 pin 1 (LED anode)
track("/OPTO_A", B, [(101.6, 104.91), (101.6, 106.6), (102.45, 107.45), (104.0, 107.45)])
track("/OPTO_A", B, [(104.0, 107.45), (105.0, 107.45), (105.41, 107.04), (107.24, 107.04)])
# Tip (sink) -> between the jacks -> under U2 -> U2 pin 2 (LED cathode), D1 anode
track("/MIDI_IN_SINK", B, [(I_R, JT), (CX, JT), (CX, 104.5), (107.24, 104.5)])
track("/MIDI_IN_SINK", B, [(104.0, 104.15), (104.35, 104.5), (107.24, 104.5)])
# U2 output -> R5 pull-up -> via -> front, right of J2 -> J2 pin 3 (G6)
track("/MIDI_RX", B, [(116.76, 101.96), (118.57, 101.96), (119.3, 102.69), (119.3, 100.6)])
via("/MIDI_RX", 119.3, 100.6)
track("/MIDI_RX", F, [(119.3, 100.6), (121.9, 100.6), (121.9, 111.0), (120.82, 112.08), (119.62, 112.08)])
# +3V3 of the input stage (back): J2 pin 1 -> U2 pin 6, R5, C2
track("+3V3", B, [(116.76, 107.04), (119.62, 107.0)], w=0.4)
track("+3V3", B, [(119.3, 104.51), (119.62, 107.0)], w=0.4)
track("+3V3", B, [(122.2, 104.51), (122.2, 105.2), (120.4, 107.0), (119.62, 107.0)], w=0.4)
# GND: U2 pin 5 -> via under the package
track("GND", B, [(116.76, 104.5), (114.6, 104.5)], w=0.4)
via("GND", 114.6, 104.5)

for x, y in ((102.2, 121.0), (121.8, 121.0), (106.0, 121.5), (118.0, 121.5), (112.0, 123.0),
             (101.1, 86.6), (122.9, 86.6), (122.8, 99.0), (CX, YT + 1.2)):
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
x1, y1, x2, y2 = X0, YT, X0 + W, Y0 + H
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

text("MIDI IN", CX - JDX, Y0 - 1.7, 0.8, layer=pcbnew.F_SilkS)
text("MIDI OUT", CX + JDX, Y0 - 1.7, 0.8, layer=pcbnew.F_SilkS)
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

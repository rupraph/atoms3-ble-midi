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
mm = pcbnew.FromMM

# ---------------------------------------------------------------- geometry ---
X0, Y0, W, H = 100.0, 100.0, 24.0, 24.0  # board = AtomS3 footprint
CX = X0 + W / 2
COL = 15.24 / 2        # header columns: 6 x 2.54 mm apart, centred
ROW0 = Y0 + 7.0        # first row (3V3), measured from the end opposite USB
P = 2.54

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
    fp = pcbnew.FootprintLoad(f"{FPLIB}/{lib}.pretty", name)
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
# TRS jack on the back, opening on the edge opposite the USB-C connector
j1 = add("J1", CX, Y0 + 4.5, rot=0)
for g in list(j1.GraphicalItems()):
    if g.GetLayer() == pcbnew.B_SilkS and min(pcbnew.ToMM(g.GetStart())[1], pcbnew.ToMM(g.GetEnd())[1]) < Y0 + 1.5:
        g.SetLayer(pcbnew.B_Fab)   # nozzle outline: keep it off the silkscreen
# Small parts under the jack, on the back (x is mirrored when seen from the back)
add("R3", 108.6, 113.6, rot=0)
add("U1", 109.1, 116.8, rot=90)
add("C1", 106.3, 116.8, rot=270)
add("R2", 112.1, 116.6, rot=270)
add("R1", 114.3, 116.6, rot=90)
add("JP2", 108.6, 122.3, rot=0)     # ring
add("JP1", 115.4, 122.3, rot=0)     # tip
for fp in board.GetFootprints():
    r = fp.Reference()
    r.SetTextSize(pcbnew.VECTOR2I(mm(0.6), mm(0.6)))
    r.SetTextThickness(mm(0.1))
    if fp.GetReference() in ("R1", "R2", "R3", "C1", "U1"):
        r.SetVisible(False)     # no room: see the fab layer / assembly drawing
    elif fp.GetReference() in ("JP1", "JP2"):
        r.SetPosition(pcbnew.VECTOR2I(fp.GetPosition().x, fp.GetPosition().y - mm(2.0)))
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
# MIDI_TX: header G5 -> pull-up R3 -> buffer input
track("/MIDI_TX", B, [(119.62, 109.54), (118.3, 110.86), (118.3, 112.0), (117.5, 112.8), (110.3, 112.8), (109.51, 113.6)])
track("/MIDI_TX", B, [(109.51, 113.6), (109.1, 114.01), (109.1, 115.66)])
# +3V3: front trunk from the header, vias down to R3, C1/U1 and R1
track("+3V3", F, [(119.62, 107.0), (105.9, 107.0), (105.9, 118.9)], w=0.4)
via("+3V3", 105.9, 112.6)
track("+3V3", B, [(105.9, 112.6), (106.9, 113.6), (107.69, 113.6)], w=0.4)
via("+3V3", 105.9, 118.9)
track("+3V3", B, [(105.9, 118.9), (106.3, 118.5), (106.3, 117.75), (106.5, 117.94), (108.15, 117.94)], w=0.4)
track("+3V3", F, [(114.6, 107.0), (114.6, 113.9), (115.0, 114.3)], w=0.4)
via("+3V3", 115.0, 114.3)
track("+3V3", B, [(115.0, 114.3), (114.3, 115.0), (114.3, 115.69)], w=0.4)
# BUF_OUT: buffer output -> R2 (10R)
track("/BUF_OUT", B, [(110.05, 117.94), (110.5, 117.94), (110.93, 117.51), (112.1, 117.51)])
# MIDI_SINK: R2 -> JP2.3 (ring, B) and JP1.1 (tip, A)
track("/MIDI_SINK", B, [(112.1, 115.69), (113.2, 115.69), (113.2, 120.8)])
track("/MIDI_SINK", B, [(113.2, 120.8), (110.4, 120.8), (109.9, 121.3), (109.9, 122.3)])
track("/MIDI_SINK", B, [(113.2, 120.8), (113.6, 120.8), (114.1, 121.3), (114.1, 122.3)])
# MIDI_SOURCE: R1 (33R) -> JP1.3 (tip, B), then along the bottom edge on the front to JP2.1 (ring, A)
track("/MIDI_SOURCE", B, [(114.3, 117.51), (115.3, 118.5), (116.7, 118.5), (117.4, 119.2), (117.4, 121.6), (116.7, 122.3)])
via("/MIDI_SOURCE", 117.4, 120.4)
track("/MIDI_SOURCE", F, [(117.4, 120.4), (117.4, 123.1), (106.2, 123.1), (106.2, 122.7)])
via("/MIDI_SOURCE", 106.2, 122.7)
track("/MIDI_SOURCE", B, [(106.2, 122.7), (106.6, 122.3), (107.3, 122.3)])
# TRS_TIP: jack tip -> JP1.2
track("/TRS_TIP", F, [(117.0, 109.5), (117.0, 111.2), (115.9, 112.3), (115.9, 120.4)])
via("/TRS_TIP", 115.9, 120.4)
track("/TRS_TIP", B, [(115.9, 120.4), (115.4, 120.9), (115.4, 122.3)])
# TRS_RING: jack ring -> JP2.2
track("/TRS_RING", F, [(107.0, 109.5), (107.0, 120.3), (107.6, 120.9), (108.6, 120.9)])
via("/TRS_RING", 108.6, 120.9)
track("/TRS_RING", B, [(108.6, 120.9), (108.6, 122.3)])
track("GND", B, [(108.15, 115.66), (107.4, 115.85), (106.3, 115.85)])
track("GND", B, [(110.05, 115.66), (110.6, 114.8)])
via("GND", 110.6, 114.8)
# GND stitching
for x, y in ((102.2, 121.0), (121.8, 121.0), (112.0, 122.2), (102.2, 104.0), (121.8, 104.0), (110.6, 119.6)):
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
seg(E, x1 + R, y1, CX - 6.5, y1); seg(E, CX + 6.5, y1, x2 - R, y1); seg(E, x2, y1 + R, x2, y2 - R)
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
text("TRS A:1-2", CX + 3.4, Y0 + 18.5, 0.55)
text("TRS B:2-3", CX + 3.4, Y0 + 19.6, 0.55)
text("AtomS3 MIDI v1", CX, Y0 + 11.5, 0.7)
text("USB-C side", CX, Y0 + H - 1.0, 0.7, layer=pcbnew.F_SilkS)

pcbnew.SaveBoard(OUT, board)
# Fill the zones on the reloaded board (filling a board built in memory crashes)
board = pcbnew.LoadBoard(OUT)
filler = pcbnew.ZONE_FILLER(board)
filler.Fill(board.Zones())
pcbnew.SaveBoard(OUT, board)
print("saved", OUT)

#!/bin/sh
# render.sh <board.kicad_pcb> <out-prefix> : PNG previews of both sides
set -e
kicad-cli pcb export svg "$1" -o "$2_back.svg" --layers B.Cu,B.Mask,B.SilkS,B.Fab,Edge.Cuts --mirror --exclude-drawing-sheet --page-size-mode 2 >/dev/null
kicad-cli pcb export svg "$1" -o "$2_front.svg" --layers F.Cu,F.Mask,F.SilkS,F.Fab,Edge.Cuts --exclude-drawing-sheet --page-size-mode 2 >/dev/null
python3 -c "
import cairosvg,sys
for s in ('back','front'):
    cairosvg.svg2png(url=sys.argv[1]+'_'+s+'.svg', write_to=sys.argv[1]+'_'+s+'.png', output_width=700, background_color='white')" "$2"

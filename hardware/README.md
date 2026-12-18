# Shield MIDI TRS pour AtomS3 Lite

Petit circuit 24 × 24 mm qui se branche sous l'AtomS3 Lite (dans ses connecteurs
femelles du dessous) et ajoute une **sortie MIDI sur jack 3,5 mm TRS**.

![Schéma](docs/schematic.png)

| Dessous (côté composants) | Dessus (côté AtomS3) |
|---|---|
| ![dessous](docs/pcb-back.png) | ![dessus](docs/pcb-front.png) |

## Circuit

- Sortie MIDI **3,3 V** selon la mise à jour de la spécification électrique MIDI 1.0
  (MIDI Association, 2014) : 33 Ω vers la broche « source » (DIN 4), 10 Ω vers la
  broche « sink » (DIN 5), masse sur le corps du jack (DIN 2).
- Un buffer **74LVC1G125** entre le GPIO et la ligne protège l'ESP32-S3 (court-circuit,
  décharges) et fournit le courant. R3 (10 k) tient la ligne au repos pendant le boot.
- **Type TRS sélectionnable** par deux ponts de soudure :
  - JP1 et JP2 pontés 1-2 (par défaut) : **type A**, le standard de la MIDI Association :
    pointe = sink, anneau = source.
  - Couper la piste 1-2 de JP1 et JP2 et ponter 2-3 : **type B** (pointe et anneau inversés). Le type dépend
    de l'appareil, même au sein d'une marque : vérifie sa notice ou utilise un adaptateur.
- Alimentation 3,3 V et masse prises sur l'AtomS3. Le MIDI sort sur **G5**.

## Nomenclature

| Réf. | Valeur | Boîtier | Exemple de référence |
|---|---|---|---|
| U1 | 74LVC1G125 | SOT-23-5 | TI SN74LVC1G125DBVR |
| R1 | 33 Ω | 0805 | |
| R2 | 10 Ω | 0805 | |
| R3 | 10 kΩ | 0805 | |
| C1 | 100 nF | 0805 | |
| J1 | Jack 3,5 mm stéréo, traversant | CUI SJ1-3523N | CUI Devices SJ1-3523N |
| J2 | Barrette mâle 1×5, pas 2,54 mm | | |
| J3 | Barrette mâle 1×4, pas 2,54 mm | | |

Tous les CMS et le jack sont **sur la face du dessous**. Les barrettes mâles sont
montées sur le dessus, broches longues vers l'AtomS3.

## Fabrication

- Gerbers et perçages : [`docs/atoms3-midi-shield-gerbers.zip`](docs/atoms3-midi-shield-gerbers.zip)
  (2 couches, 1,6 mm, pistes ≥ 0,3 mm, isolation ≥ 0,2 mm, vias 0,6/0,3 mm : OK chez JLCPCB, PCBWay, Aisler…).
- Fichier de placement : `atoms3-midi-shield/fab/atoms3-midi-shield-pos.csv`.
- Le bord supérieur comporte l'encoche du jack (empreinte KiCad du SJ1-3523N).

## À vérifier avant de commander

La documentation M5Stack ne donne pas de plan coté de l'AtomS3 Lite. Les cotes
utilisées viennent du brochage officiel et d'une mesure communautaire :

1. **Écart entre les deux rangées de connecteurs : 15,24 mm** (6 pas de 2,54 mm), d'axe en axe.
2. **Première broche (3V3) à 7,0 mm du bord opposé à l'USB-C.** Si ta mesure diffère,
   change `ROW0` dans [`scripts/gen_pcb.py`](scripts/gen_pcb.py) et relance la génération,
   ou déplace les deux barrettes dans KiCad : la carte sera juste décalée par rapport au boîtier.
3. Ordre des broches (vu du dessous de l'AtomS3, USB en bas) : colonne de 5 à gauche
   `3V3 G5 G6 G7 G8`, colonne de 4 à droite `G39 G38 5V GND`, alignée sur G5…G8.

## Fichiers

- `atoms3-midi-shield/` : projet KiCad (créé sous KiCad 7, s'ouvre dans KiCad 7, 8 et 9).
- `scripts/gen_schematic.py`, `scripts/gen_pcb.py` : scripts qui ont généré le schéma et
  le PCB (placement et routage). Le projet KiCad fait foi : modifie-le directement,
  relancer les scripts écrase les fichiers.
- `scripts/render.sh` : aperçus PNG des deux faces.
- `docs/` : schéma en PDF, aperçus, archive Gerber.

Contrôles faits : netlist du schéma vérifiée, DRC KiCad sans erreur ni connexion manquante.
L'ERC n'a pas pu être lancé en ligne de commande (KiCad 7) : à lancer une fois dans l'éditeur.

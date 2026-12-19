# AtomS3 BLE MIDI

Récepteur MIDI Bluetooth Low Energy basé sur un **M5Stack AtomS3 Lite**.
L'AtomS3 se connecte (en *central*) à un clavier ou contrôleur BLE MIDI et renvoie
tout ce qu'il reçoit :

- en **USB MIDI** (class compliant, apparaît comme « AtomS3 BLE MIDI »),
- sur une **sortie MIDI mini-jack 3,5 mm TRS type A**, via un petit shield.

Le shield a aussi une **entrée MIDI** sur mini-jack TRS type A (optocoupleur).

| Source | Destinations |
|---|---|
| Périphérique BLE | USB, jack MIDI OUT |
| Ordinateur (USB) | périphérique BLE, jack MIDI OUT |
| Jack MIDI IN | USB, périphérique BLE |

```
 Clavier BLE MIDI ))) AtomS3 Lite ──USB-C──> ordinateur (USB MIDI + port série)
                          │
                       shield ──> jack MIDI OUT 3,5 mm TRS (type A) ──> synthé
                              <── jack MIDI IN  3,5 mm TRS (type A) <── séquenceur, clavier…
```

## Utilisation

| Action | Effet |
|---|---|
| Démarrage | Reconnexion au périphérique enregistré, recherche en boucle tant qu'il n'est pas là. Sans périphérique enregistré : connexion au premier BLE MIDI trouvé. |
| Appui long (2 s) sur le bouton | Oublie le périphérique enregistré et se connecte au premier BLE MIDI trouvé, qui devient le périphérique enregistré. |
| Commandes série | Voir ci-dessous. |

### LED

| Couleur | État |
|---|---|
| bleu, clignotement lent | recherche du périphérique enregistré |
| violet, clignotement rapide | recherche du premier périphérique BLE MIDI (appairage) |
| jaune, clignotement rapide | commande `scan` en cours |
| vert | connecté (flash blanc à chaque message MIDI reçu en BLE ou sur le jack IN) |
| orange | bouton tenu assez longtemps, relâcher pour appairer |
| rouge | inactif (après `forget`) ou BLE pas prêt |

### Commandes série

Port série USB de l'AtomS3, 115200 bauds (n'importe quel terminal, ou le moniteur
série de PlatformIO / Arduino). Terminer chaque commande par Entrée.

```
status       état de la connexion et périphérique enregistré
scan [s]     liste les périphériques BLE MIDI pendant s secondes (5 par défaut)
list         ré-affiche le résultat du dernier scan
connect <n>  se connecte au périphérique n de la liste et l'enregistre
pair         oublie le périphérique enregistré, se connecte au premier trouvé
forget       oublie le périphérique enregistré et arrête de se connecter
help         aide
```

Exemple, avec deux claviers allumés :

```
> scan
Scanning for 5 s...
BLE MIDI devices found:
  0: "KORG microKEY" C4:12:...  -58 dBm
  2: "WIDI Master" 48:B0:...  -71 dBm
> connect 2
Connecting to "WIDI Master"...
Connected to "WIDI Master" 48:B0:...
```

## Firmware

Dossier [`firmware/`](firmware), projet PlatformIO.

- Plateforme [pioarduino](https://github.com/pioarduino/platform-espressif32)
  (arduino-esp32 ≥ 3.3, NimBLE inclus).
- Bibliothèque [Control-Surface](https://github.com/tttapa/Control-Surface) :
  interfaces MIDI USB et série, parseur et émetteur BLE MIDI, routage par *pipes*,
  gestion du bouton.
- Control-Surface ne gère le BLE MIDI qu'en mode périphérique. Le mode **central**
  est ajouté dans [`BleMidiCentral.cpp`](firmware/src/BleMidiCentral.cpp) avec l'API
  NimBLE d'ESP-IDF, sous la forme d'un *backend* Control-Surface : le reste de la
  bibliothèque (parsing BLE MIDI, thread d'envoi, pipes) est utilisé tel quel.
- L'appairage (*bonding*, « just works ») est géré : les périphériques qui exigent
  une liaison chiffrée sont appairés automatiquement et les clés sont gardées en flash.

Compiler et flasher :

```sh
cd firmware
pio run -t upload        # AtomS3 en mode download : maintenir le bouton reset ~2 s au branchement si besoin
pio device monitor       # commandes série
```

Pour voir les logs BLE, ajouter `-DCORE_DEBUG_LEVEL=3` dans `build_flags`.

Brochage utilisé (dans [`config.h`](firmware/src/config.h)) :

| Fonction | GPIO | Broche Atom |
|---|---|---|
| MIDI TX (vers le shield) | 5 | G5 |
| MIDI RX (depuis le shield) | 6 | G6 |
| Bouton | 41 | bouton de façade |
| LED RGB | 35 | LED de façade |

## Shield

Dossier [`hardware/`](hardware), projet KiCad. Voir [`hardware/README.md`](hardware/README.md).

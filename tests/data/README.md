# Données de test

| Fichier | Contenu | Provenance |
|---------|---------|------------|
| `sitl_3drones_10s.bin` | 10 s de trafic MAVLink2 brut (47 Ko, 1244 messages), 3 drones sysid 1/2/3, non signé | Labo Chergui (`./lab/up.sh`, ArduCopter SITL 4.7.3), octets lus sur `tcp:127.0.0.1:5760` le 2026-12-09, sans rien écrire sur la socket |

Format « brut » : les octets exactement tels que reçus, sans en-tête ni
horodatage (≠ `.tlog` de MAVProxy, qui ajoute 8 octets d'horodatage par trame).
Ces données viennent du simulateur : aucune information réelle (position,
identifiant) n'y figure.

Pour régénérer : lancer le labo, puis enregistrer le flux TCP 10 secondes
(voir la tâche « Tests unitaires » dans docs/JOURNAL.md). Les tests vérifient
des propriétés (3 drones, ~1 HEARTBEAT/s, aucune trame invalide), pas des
valeurs exactes : un nouvel enregistrement doit les satisfaire aussi.

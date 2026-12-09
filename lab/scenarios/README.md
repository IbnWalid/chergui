# Scénarios du labo

Chaque script provoque **une** anomalie dans le labo, puis attend l'alerte
correspondante du capteur (`✔`) ou échoue (`✘`, code de sortie 1). Labo lancé
au préalable : `./lab/up.sh`.

| Script | Règle attendue | Ce que fait le scénario |
|---|---|---|
| `01-identifiant-duplique.sh` | CHG-002 | démarre `drone4`, un 4e SITL configuré avec `SYSID=2` (déjà pris par drone2) |
| `02-station-sol-inconnue.sh` | CHG-001 | connecte MAVProxy au routeur avec `--source-system=200` (hors `lab/fleet.yaml`) |
| `03-commande-non-signee.sh` | CHG-003 | la station sol officielle (255) envoie `mode GUIDED` au drone 1, sans signature |
| `04-glitch-gps.sh` | CHG-004 | règle `SIM_GPS1_GLTCH_X = 0.01` (≈ 1,1 km) sur le **simulateur** du drone 1, puis le remet à 0 |

## Pourquoi c'est conforme à la charte

- Seules des **configurations du simulateur** (SYSID d'un SITL, paramètre
  `SIM_GPS1_GLTCH_X` qui n'existe que dans SITL) et la **station sol standard**
  d'ArduPilot (MAVProxy) sont utilisées. Aucun outil d'injection, d'usurpation
  ou de brouillage n'est écrit ni installé.
- Les cibles sont les drones simulés du réseau Docker `internal` du labo ;
  MAVProxy se connecte au routeur (`tcp:172.28.0.10:5760`), adresse interne.
- Le capteur, lui, reste passif : il ne fait qu'observer (ADR-0003, ADR-0005).

## Détails

- Les deux services de scénario (`drone4`, `gcs`) sont dans le profil Compose
  `scenarios` : `./lab/up.sh` ne les démarre pas.
- Image `gcs` : MAVProxy 1.8.75 installé avec `--require-hashes --no-deps`
  (`lab/gcs/requirements.txt`), sans les modules graphiques (vtk, opencv, matplotlib).
- Scénario 2 : MAVProxy demande aussi la position de départ au drone
  (`MAV_CMD_GET_HOME_POSITION`) : commande de **lecture**, elle ne déclenche plus
  CHG-003 depuis la v0.5 (ADR-0007).
- Scénarios 3 et 4 : la station sol officielle déclenche aussi CHG-005 (posture,
  niveau 4) : sa liaison n'est pas signée. Le scénario 4 produit en plus une
  CHG-003 critique : le réglage du glitch passe par un `PARAM_SET` non signé.
- Scénario 4 : `param forceload` envoie le paramètre sans télécharger toute la
  liste (`param set` refuse un paramètre inconnu de MAVProxy). Le script remet
  d'abord le glitch à 0 pour partir d'un état connu.
- Les alertes sont lues dans `/var/log/chergui/alerts.json` du conteneur capteur.

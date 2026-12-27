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
| `05-rejeu-enregistre.sh` | CHG-006 | **hors ligne** : le capteur analyse `tests/data/signed_replay.bin` (trames signées dont une partie est rejouée), dans un conteneur sans réseau. Rien n'est réémis |
| `06-incoherence-drone.sh` | CHG-007 (et pas CHG-008) | `SIM_GPS1_ALT_OFS = 60` sur le drone 2 seul : altitude GPS contre baromètre ; anomalie individuelle |
| `07-leurrage-flotte.sh` | CHG-008 (`spoofing`) | `SIM_GPS1_GLTCH_X = 0.01` sur les 3 drones en même temps : même décalage, même direction |
| `08-brouillage-flotte.sh` | CHG-008 (`jamming`) | `SIM_GPS1_NUMSATS = 4` sur les 3 drones en même temps (au lieu de 10) |
| `09-coupure-siem.sh` | CHG-001, puis la même alerte **une fois** dans Wazuh | coupe le réseau du relais vers Wazuh (`docker network disconnect`), connecte une station sol au sysid 201 pendant la coupure, rétablit le réseau, puis compare le compte Wazuh au capteur (`check.sh --expect`). Ignoré si Wazuh ne tourne pas (ADR-0012) |
| `10-capteur-arrete.sh` | Wazuh 100295, puis 100290 | arrête le capteur ; la veille Wazuh doit signaler l'absence de signe de vie (60 à 120 s), puis le capteur est relancé et son signe de vie doit revenir. Ignoré si Wazuh ne tourne pas |
| `11-liaison-perdue.sh` | CHG-009 (perte, puis retour) | arrête le drone simulé 3 (`docker compose stop`) ; après 10 s sans `HEARTBEAT`, perte signalée ; drone relancé, retour signalé |

## Pourquoi c'est conforme à la charte

- Seules des **configurations du simulateur** (SYSID d'un SITL, paramètres
  `SIM_GPS1_*` qui n'existent que dans SITL) et la **station sol standard**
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
- Le **rejeu** (scénario 5) ne passe jamais par le réseau du labo : il se teste sur
  un enregistrement, comme dans les tests unitaires (`tests/test_rule_replay.py`).
- Scénarios 7 et 8 : une seule station règle les trois drones par un `PARAM_SET` en
  diffusion (`target_system` 0) : ils changent au même instant, et le banc produit une
  CHG-003 au lieu de trois (v0.7).
- Deux réglages du banc sont espacés d'au moins 25 s (`SETTING_GAP_S`), au-delà de
  l'anti-répétition du labo (15 s) : le nombre d'alertes ne dépend plus de la vitesse
  de la machine.
- Les scénarios de position (4, 6, 7) déclenchent aussi les règles voisines : un
  glitch est à la fois un saut (CHG-004) et une incohérence durable (CHG-007).

# Format des alertes Chergui

`chergui watch` écrit **une alerte par ligne**, en JSON (format « JSON Lines »),
sur la sortie standard et, avec `--alerts-file`, à la fin d'un fichier lu par
Wazuh. Le format est versionné par `format_version` ; tout changement
incompatible incrémente ce numéro.

## Exemple

```json
{
  "timestamp": "2026-12-09T10:15:02.417+00:00",
  "sensor": "chergui",
  "format_version": 1,
  "rule": {"id": "CHG-001", "name": "unknown_emitter", "level": 10, "category": "detection"},
  "description": "Émetteur inconnu : sysid 200, compid 230 absent de la liste blanche",
  "sysid": 200,
  "compid": 230,
  "evidence": {"message_type": "HEARTBEAT", "known_sysid": false, "suppressed": 41}
}
```

(Une alerte réelle tient sur une seule ligne.)

## Champs

| Champ | Type | Sens |
|-------|------|------|
| `timestamp` | texte ISO 8601, UTC, à la milliseconde | Heure de **réception** du message qui a déclenché l'alerte (horloge du capteur) |
| `sensor` | texte, toujours `"chergui"` | Permet au SIEM de reconnaître la source |
| `format_version` | entier | Version de ce format (actuellement `1`) |
| `rule.id` | texte `CHG-NNN` | Identifiant stable de la règle (catalogue ci-dessous) |
| `rule.name` | texte | Nom de la règle, identique à sa section dans le YAML de la flotte |
| `rule.level` | entier 0-15 | Gravité, sur l'échelle des niveaux Wazuh (voir plus bas) ; peut varier selon le contexte pour une même règle (CHG-003, CHG-005) |
| `rule.category` | `"detection"`, `"posture"` ou `"health"` | `detection` : comportement anormal observé ; `posture` : faiblesse de configuration, présente même en fonctionnement normal (ajouté en v0.5, compatible : une alerte sans ce champ est une détection) ; `health` : santé du capteur lui-même, CHG-000 (v0.6) |
| `description` | texte (français) | Résumé lisible de cette alerte précise |
| `sysid` | entier 0-255 | Identifiant système MAVLink de l'**émetteur** observé ; 0 pour une alerte de flotte (CHG-008), les drones concernés sont dans `evidence.drones` |
| `compid` | entier 0-255 | Identifiant de composant MAVLink de l'émetteur observé |
| `evidence` | objet | **Preuves** : valeurs observées qui justifient l'alerte, propres à chaque règle |
| `evidence.suppressed` | entier, facultatif | Nombre d'alertes identiques tues depuis la précédente (anti-répétition) |
| `evidence.storm`, `evidence.storm_suppressed` | booléen / entier, facultatifs | Plafond d'alertes de la règle atteint ; nombre d'alertes tues par ce plafond |

Le `sysid`/`compid` est celui **annoncé dans la trame**. MAVLink n'authentifie
pas l'émetteur (sauf signature vérifiée) : il peut être usurpé
(voir [threat-model.md](threat-model.md), TM-004).

## Niveaux

Échelle de Wazuh (0 à 15), pour que les alertes s'intègrent sans conversion :

| Niveau | Usage dans Chergui |
|--------|--------------------|
| 4 | Posture : faiblesse connue et acceptée (liaison non signée, signature non attendue) |
| 6 | Commande de contrôle non signée, signature non attendue |
| 8 | Commande critique non signée, signature non attendue |
| 10 | Anomalie probable d'origine externe (émetteur inconnu, saut GPS) |
| 10 | Écart à une politique déclarée : commande de contrôle ou liaison non signée alors que la signature est attendue |
| 12 | Forte présomption d'attaque : identifiant dupliqué, commande critique non signée alors que la signature est attendue |

## Catalogue des règles

| `rule.id` | `rule.name` | Niveau | Déclencheur | Preuves (`evidence`) |
|-----------|-------------|--------|-------------|----------------------|
| CHG-000 | `sensor_health` | 3 / 10 | Santé du capteur (catégorie `health`, sysid 0). **Signe de vie** (niveau 3, `event` = `heartbeat`) : au démarrage puis toutes les `--heartbeat` secondes (60 par défaut, 30 dans le labo ; sources réseau seulement), même sans trafic. Son **absence** est le signal : la veille Wazuh (règle 100295) alerte après 90 s sans signe de vie. **Alertes abandonnées** (niveau 10, `event` = `backlog_dropped`) : écrit par le relais `chergui forward` quand le retard dépasse sa taille maximale, ou pour une ligne de plus de 1 Mio (ADR-0012). **Paquets perdus** (niveau 10, `event` = `packet_loss`) : le noyau a jeté des paquets avant que le capteur les lise, pendant 3 périodes de 10 s de suite ; une alerte par épisode, au plus une toutes les 5 min (source `capture:` seulement). Aucun des trois n'est compté dans le bilan des alertes | `event` ; signe de vie : `interval_s`, `uptime_s`, `messages`, `alerts`, `bad_frames`, `lost_packets` (total depuis le démarrage) ; abandon : `dropped` ; pertes : `lost`, `duration_s`, `lost_total` |
| CHG-001 | `unknown_emitter` | 10 | Couple sysid/compid absent de la liste blanche | `message_type` ; `known_sysid` (sysid déclaré avec d'autres compids ?) ; si oui : `emitter_name`, `allowed_compids` |
| CHG-002 | `duplicate_id` | 12 | ≥ `min_anomalies` (5) écarts de `seq` hors de 1..`max_gap` (10) en `window_s` (10 s), pour un même sysid/compid | `anomalies`, `window_s`, `last_gap`, `recent_seq` (12 derniers numéros), `message_type` |
| CHG-003 | `unsigned_command` | 6 / 8 / 10 / 12 | Commande de **contrôle** ou **critique** (`src/chergui/criticality.py`) sans bloc de signature, **ou avec un bloc que la cible n'attend pas** (invérifiable, donc sans valeur : v0.6.1), destinée à un véhicule (cible ≠ station sol déclarée). Les commandes de lecture (ex. `GET_HOME_POSITION`) sont ignorées. Niveau : contrôle 6, critique 8 ; 10 et 12 si la cible déclare `signing_expected` | `message_type`, `criticality`, `signing_expected`, `signature` (`absent` ou `unexpected`), `target_system`, `target_component`, `target_name` ; selon le type : `command` + `command_name`, `base_mode` + `custom_mode`, `param_id`, `mission_seq` |
| CHG-004 | `gps_jump` | 10 | Entre deux GLOBAL_POSITION_INT du même émetteur : vitesse > `max_speed_mps` (50) et distance ≥ `min_distance_m` (20) | `from`, `to` (lat/lon en degrés), `distance_m`, `interval_s`, `time_source` (`vehicle` ou `reception`), `speed_mps`, `max_speed_mps` |

| CHG-005 | `unsigned_link` | 4 / 10 (posture) | Liaison déclarée (sysid/compid de la liste blanche) avec ≥ `min_messages` (10) trames non signées ; une alerte par liaison, au plus toutes les `repeat_s` (3600 s). Niveau 10 si `signing_expected` | `emitter_name`, `signing_expected`, `period_s`, `messages`, `unsigned`, `mavlink1`, `unsigned_types` (5 types les plus fréquents) |
| CHG-006 | `replay` | 10 / 12 | (a) répétition **anormale** d'une trame identique signalée par le dédoublonnage (`--dedup-window` : chemin déjà vu ou émetteur tiers ; les recopies du routeur sont écartées) : 10, ou 12 si la trame est signée ; (b) trame signée dont l'horodatage de signature est ≤ au dernier vu sur son flux (sysid, compid, link_id) : 12 ; (c) horodatage de signature en avance de plus d'un jour : 12, et il ne sert pas de référence (v0.6.1) | `indicator` (`identical_frame`, `signature_timestamp` ou `future_signature_timestamp`), `message_type` ; (a) `seq`, `signed`, `interval_s` ; (b) `link_id`, `signature_timestamp`, `last_timestamp`, `signature_time`, `backwards_s` |
| CHG-007 | `internal_consistency` | 10 | Divergence **durable** (≥ `hold_s`, 5 s) entre la mesure GPS (`GPS_RAW_INT`) et une référence : position estimée (`position`, > 50 m), vitesse sol estimée (`speed`, > 5 m/s), variation de l'écart altitude GPS − altitude baro (`altitude`, > 20 m). Une alerte par épisode et par contrôle (ADR-0008) | `check`, `value`, `threshold`, `unit`, `held_s` (mesuré sur l'horloge du drone), `clock` (`vehicle` : `time_boot_ms` ; `reception` en repli), `gps` (lat, lon, alt_m, satellites, hdop), `estimate` (lat, lon, alt_m) ; pour `altitude` : `altitude_source` (`baro` ou `estimate`) |
| CHG-008 | `fleet_gnss` | 12 | **Alerte de flotte** (`sysid` = `compid` = 0). Dans `window_s` (10 s), au moins `min_drones` (2) drones avec : un décalage GPS brusque (> 50 m/s implicites, ≥ 20 m) de même direction (≤ 30°) et de même ampleur (rapport ≤ 1,5) → leurrage probable ; ou une dégradation (satellites ≥ 4 sous la référence du drone, ou HDOP > 2,5 et ≥ 2 × la référence) → brouillage probable. L'alerte part `gather_s` (5 s) après la formation du consensus, ou dès que toute la flotte déclarée est touchée, et cite **tous** les drones touchés entre-temps. Un seul drone touché : pas de CHG-008 (anomalie individuelle, voir CHG-004 et CHG-007) | `kind` (`spoofing` ou `jamming`), `drones` (sysid, name, et `shift_m` (m, entier) + `bearing_deg` ou `satellites` + `eph` (HDOP × 100, entier, comme `GPS_RAW_INT.eph`) ; **entiers seulement** dans ce tableau, voir la note sur les types), `unaffected` (sysid restés cohérents), `zone` (lat, lon, radius_m : centre et rayon des positions d'avant l'événement), `window_s` |
| CHG-009 | `link_lost` | 8 / 3 | Un drone déclaré (rôle `vehicle`) n'a envoyé aucun `HEARTBEAT` depuis `timeout_s` (10 s) : alerte de **perte** (niveau 8, `state` = `lost`). Au premier `HEARTBEAT` suivant : alerte de **retour** (niveau 3, `state` = `restored`). Un drone jamais entendu est signalé après `startup_grace_s` (60 s) suivant le démarrage du capteur. Mesuré à l'heure de réception, y compris sans trafic (le moteur reçoit l'heure chaque seconde) ; en analyse de fichier, mesuré à l'heure de **capture** (`.pcap`, `.tlog`) ; muette sur un fichier brut, sans heure | `state`, `silence_s` ; pour `lost` : `timeout_s`, `last_heartbeat` (ISO 8601, ou `null` si jamais entendu) |
| CHG-010 | `radio_link` | 6 | `RADIO_STATUS` d'une radio de télémétrie : marge de fondu (signal − bruit) / `units_per_db` de l'extrémité la plus faible sous `min_margin_db` (10 dB), ou erreurs de réception au-dessus de `max_errors_per_min` (30) sur `window_s` (30 s), pendant `hold_s` (10 s). Une alerte par épisode et par contrôle (ADR-0011). La liaison est désignée par l'émetteur du `RADIO_STATUS` (la radio) | `check` (`margin` ou `errors`), `value` (entier), `threshold`, `unit`, `held_s`, et les valeurs brutes `rssi`, `remrssi`, `noise`, `remnoise`, `rxerrors`, `fixed` |
| CHG-011 | `remote_id` | 10 | La position Remote ID d'un drone (`OPEN_DRONE_ID_LOCATION`, même sysid) s'écarte de sa télémétrie (`GLOBAL_POSITION_INT` reçue il y a moins de `max_age_s`, 2 s) de plus de max(`min_distance_m` (30 m), 2 × précision annoncée) + vitesse × écart de réception, pendant `hold_s` (3 s) : Remote ID usurpé ou falsifié, module mal configuré. Une alerte par épisode. Position 0/0 (inconnue) ignorée. Seul le Remote ID transporté par MAVLink est vu, pas la diffusion radio | `distance_m`, `tolerance_m`, `held_s` (entiers), `remote_id` et `telemetry` (`lat`, `lon`), `horizontal_accuracy` (`MAV_ODID_HOR_ACC`), `remote_id_compid` |

Les seuils entre parenthèses sont les valeurs par défaut, réglables dans la
section `rules.<nom>` du YAML de la flotte (voir `src/chergui/rules/`).

## Anti-répétition

Une même alerte — même règle, même `sysid`, même `compid` et, pour certaines
règles, même clé complémentaire (ex. le type de commande) — n'est émise qu'une
fois par période `alerts.cooldown_s` (60 s par défaut, 0 pour tout émettre).
L'alerte suivante porte `evidence.suppressed`. Les répétitions qui ne sont
suivies d'aucune alerte ne sont comptées que dans le bilan de fin
d'exécution du capteur.

**Plafond par règle (v0.6.1).** Un émetteur qui change d'identifiant à chaque trame
échappe à l'anti-répétition. Chaque règle émet donc au plus 50 alertes par période,
puis une seule alerte de synthèse (`evidence.storm` = `true`). La première alerte
suivant la fin de la période porte `evidence.storm_suppressed`, le nombre d'alertes
tues. Les émetteurs déclarés et les inconnus ont des quotas séparés : inonder le
capteur d'inconnus ne cache pas une alerte sur un identifiant de la flotte.

## Ce que l'alerte n'est pas

Une alerte décrit une **observation**. Le capteur ne bloque, ne filtre et ne
corrige rien : il n'émet jamais sur le réseau MAVLink (charte du projet).

## Note sur les types numériques (v0.5.2)

Le décodeur JSON de Wazuh réécrit un nombre décimal rond sans sa partie décimale
(`1112.0` devient `1112`). Dans un **tableau d'objets**, un même champ qui serait entier
pour un élément et décimal pour un autre fait échouer le mapping dynamique de
l'indexeur : le document entier est rejeté (« cannot be changed from type [float] to
[long] ») et l'alerte n'apparaît jamais dans le tableau de bord. Règle du format : les
nombres rangés dans un tableau d'objets sont des **entiers** (unités choisies en
conséquence : mètres, HDOP × 100). Un test le vérifie (`tests/test_rule_fleet_gnss.py`).

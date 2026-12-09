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
  "rule": {"id": "CHG-001", "name": "unknown_emitter", "level": 10},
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
| `rule.level` | entier 0-15 | Gravité, sur l'échelle des niveaux Wazuh (voir plus bas) |
| `description` | texte (français) | Résumé lisible de cette alerte précise |
| `sysid` | entier 0-255 | Identifiant système MAVLink de l'**émetteur** observé |
| `compid` | entier 0-255 | Identifiant de composant MAVLink de l'émetteur observé |
| `evidence` | objet | **Preuves** : valeurs observées qui justifient l'alerte, propres à chaque règle |
| `evidence.suppressed` | entier, facultatif | Nombre d'alertes identiques tues depuis la précédente (anti-répétition) |

Le `sysid`/`compid` est celui **annoncé dans la trame**. MAVLink n'authentifie
pas l'émetteur (sauf signature vérifiée) : il peut être usurpé
(voir [threat-model.md](threat-model.md), TM-004).

## Niveaux

Échelle de Wazuh (0 à 15), pour que les alertes s'intègrent sans conversion :

| Niveau | Usage dans Chergui |
|--------|--------------------|
| 8 | Anomalie de configuration ou de politique (ex. commande non signée) |
| 10 | Anomalie probable d'origine externe (émetteur inconnu, saut GPS) |
| 12 | Forte présomption d'attaque (identifiant usurpé ou dupliqué) |

## Catalogue des règles

| `rule.id` | `rule.name` | Niveau | Déclencheur | Preuves (`evidence`) |
|-----------|-------------|--------|-------------|----------------------|
| CHG-001 | `unknown_emitter` | 10 | Couple sysid/compid absent de la liste blanche | `message_type` ; `known_sysid` (sysid déclaré avec d'autres compids ?) ; si oui : `emitter_name`, `allowed_compids` |
| CHG-002 | `duplicate_id` | 12 | ≥ `min_anomalies` (5) écarts de `seq` hors de 1..`max_gap` (10) en `window_s` (10 s), pour un même sysid/compid | `anomalies`, `window_s`, `last_gap`, `recent_seq` (12 derniers numéros), `message_type` |
| CHG-003 | `unsigned_command` | 8 | Commande (COMMAND_LONG/INT, SET_MODE, MISSION_* qui modifient la mission) sans bloc de signature, destinée à un véhicule (cible ≠ station sol déclarée) | `message_type`, `target_system`, `target_component`, `target_name` ; selon le type : `command` + `command_name`, `base_mode` + `custom_mode`, `mission_seq` |
| CHG-004 | `gps_jump` | 10 | Entre deux GLOBAL_POSITION_INT du même émetteur : vitesse > `max_speed_mps` (50) et distance ≥ `min_distance_m` (20) | `from`, `to` (lat/lon en degrés), `distance_m`, `interval_s`, `time_source` (`vehicle` ou `reception`), `speed_mps`, `max_speed_mps` |

Les seuils entre parenthèses sont les valeurs par défaut, réglables dans la
section `rules.<nom>` du YAML de la flotte (voir `src/chergui/rules/`).

## Anti-répétition

Une même alerte — même règle, même `sysid`, même `compid` et, pour certaines
règles, même clé complémentaire (ex. le type de commande) — n'est émise qu'une
fois par période `alerts.cooldown_s` (60 s par défaut, 0 pour tout émettre).
L'alerte suivante porte `evidence.suppressed`. Les répétitions qui ne sont
suivies d'aucune alerte ne sont comptées que dans le bilan de fin
d'exécution du capteur.

## Ce que l'alerte n'est pas

Une alerte décrit une **observation**. Le capteur ne bloque, ne filtre et ne
corrige rien : il n'émet jamais sur le réseau MAVLink (charte du projet).

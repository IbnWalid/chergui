# Intégration Wazuh de Chergui

Décodeur et règles pour afficher les alertes du capteur dans Wazuh 4.x.
Le labo les utilise tels quels (`lab/wazuh/`) ; ils s'installent aussi sur un
Wazuh existant.

| Fichier | Rôle |
|---|---|
| `decoders/chergui_decoders.xml` | décodeur `chergui` : reconnaît les lignes `… chergui: {JSON}` et extrait tous les champs |
| `rules/chergui_rules.xml` | règles 100200-100295 (groupe `chergui`) : une règle Wazuh par règle du capteur, et une règle enfant par niveau quand le capteur le fait varier |
| `tests/` | une alerte réelle par règle et par niveau, et `run.sh` qui les passe dans `wazuh-logtest` |

## Correspondance des règles

| Capteur | Règle Wazuh | Niveau | Groupe |
|---|---|---|---|
| (toute alerte non cartographiée, ex. future CHG-012) | 100200 | 6 | `chergui` |
| CHG-001 émetteur inconnu | 100201 | 10 | `chergui_unknown_emitter` |
| CHG-002 identifiant dupliqué | 100202 | 12 | `chergui_duplicate_id` |
| CHG-003 commande critique non signée | 100203 | 8 | `chergui_unsigned_command` |
| CHG-003 commande de contrôle non signée | 100213 | 6 | `chergui_unsigned_command` |
| CHG-003 contrôle, signature attendue | 100223 | 10 | `chergui_unsigned_command`, `chergui_signing_policy` |
| CHG-003 critique, signature attendue | 100233 | 12 | `chergui_unsigned_command`, `chergui_signing_policy` |
| CHG-004 saut GPS | 100204 | 10 | `chergui_gps_jump` |
| CHG-005 liaison sans signature (posture) | 100205 | 4 | `chergui_unsigned_link`, `chergui_posture` |
| CHG-005, signature attendue | 100215 | 10 | `chergui_unsigned_link`, `chergui_posture`, `chergui_signing_policy` |
| CHG-006 trame répétée à l'identique | 100206 | 10 | `chergui_replay` |
| CHG-006 trame signée rejouée | 100216 | 12 | `chergui_replay` |
| CHG-007 incohérence interne | 100207 | 10 | `chergui_internal_consistency`, `chergui_gnss` |
| CHG-008 leurrage GNSS (flotte) | 100218 | 12 | `chergui_fleet_gnss`, `chergui_gnss` |
| CHG-008 brouillage GNSS (flotte) | 100228 | 12 | `chergui_fleet_gnss`, `chergui_gnss` |
| CHG-009 liaison perdue | 100209 | 8 | `chergui_link_lost`, `chergui_link` |
| CHG-009 liaison rétablie | 100219 | 3 | `chergui_link_lost`, `chergui_link` |
| CHG-010 liaison radio dégradée | 100210 | 6 | `chergui_radio_link`, `chergui_link` |
| CHG-011 incohérence Remote ID | 100211 | 10 | `chergui_remote_id` |
| CHG-000 signe de vie du capteur | 100290 | 3 | `chergui_health` |
| CHG-000 alertes abandonnées par le relais | 100291 | 10 | `chergui_health` |
| **aucun signe de vie depuis 90 s** (veille du manager, `lab/wazuh/chergui-veille.sh`) | 100295 | 12 | `chergui_health`, `chergui_watchdog` |

Wazuh ne sait pas reprendre un niveau dans un champ de l'alerte : quand le capteur
fait varier le niveau selon le contexte, une règle enfant filtre `rule.level` et
reproduit ce niveau. Le groupe `chergui_signing_policy` réunit les écarts à la
politique de signature déclarée (`signing_expected`) : un bon filtre de tableau de
bord. Vérification : `./lab/wazuh/reload-rules.sh && ./wazuh/tests/run.sh`.

**Recharger les règles dans le labo** : `./lab/wazuh/reload-rules.sh`. Un simple
`docker restart` ne suffit pas, car l'image ne recopie `/wazuh-config-mount` que dans
un conteneur neuf (au redémarrage, son script d'initialisation s'arrête avant cette
étape). Constaté et expliqué dans docs/JOURNAL.md (E1).

Les niveaux reprennent ceux du capteur (`rule.level`, [docs/alert-format.md](../docs/alert-format.md)).
Les champs de l'alerte sont disponibles sous `data.*` : `data.sysid`,
`data.rule.id`, `data.evidence.target_system`, `data.evidence.speed_mps`…

Aucune **réponse active** n'est associée : Wazuh affiche et archive, il n'agit
pas sur la flotte (charte du projet).

## Installation sur un Wazuh existant

1. Copier les deux fichiers dans `/var/ossec/etc/decoders/` et `/var/ossec/etc/rules/`.
2. Faire entrer les alertes avec l'en-tête qui identifie l'origine, au choix :

   - **relais Chergui** (le labo, ADR-0012) : `chergui forward --from alerts.json
     --to tcp:MANAGER:514 --state état.json` sur l'hôte du capteur, et côté manager
     `<remote><connection>syslog</connection><port>514</port><protocol>tcp</protocol>
     <allowed-ips>IP-DU-RELAIS</allowed-ips></remote>` ; syslog **en clair** : à
     protéger par TLS hors d'un réseau isolé ;
   - **agent Wazuh** sur l'hôte du capteur (liaison chiffrée), qui lit le fichier :

   ```xml
   <localfile>
     <log_format>syslog</log_format>
     <location>/var/log/chergui/alerts.json</location>
     <out_format>$(timestamp) $(hostname) chergui: $(log)</out_format>
   </localfile>
   ```

3. Redémarrer le manager, puis tester : `/var/ossec/bin/wazuh-logtest`, et coller
   `Dec  9 01:01:24 hote chergui: ` suivi d'une ligne du fichier d'alertes.

### Pourquoi l'en-tête « chergui: » ?

Une ligne JSON brute serait captée par le décodeur `json` intégré de Wazuh
(chargé avant les décodeurs locaux) : les règles devraient alors reconnaître
Chergui à un champ du JSON, qu'une autre source pourrait imiter par hasard.
Avec `out_format` (ou l'en-tête ajouté par le relais), c'est la **chaîne de collecte** qui dit d'où vient
la ligne ; le décodeur `chergui` s'y accroche par `program_name`.

# Intégration Wazuh de Chergui

Décodeur et règles pour afficher les alertes du capteur dans Wazuh 4.x.
Le labo les utilise tels quels (`lab/wazuh/`) ; ils s'installent aussi sur un
Wazuh existant.

| Fichier | Rôle |
|---|---|
| `decoders/chergui_decoders.xml` | décodeur `chergui` : reconnaît les lignes `… chergui: {JSON}` et extrait tous les champs |
| `rules/chergui_rules.xml` | règles 100200-100204 (groupe `chergui`) : une règle Wazuh par règle du capteur |

## Correspondance des règles

| Capteur | Règle Wazuh | Niveau | Groupe |
|---|---|---|---|
| (toute alerte non cartographiée, ex. future CHG-005) | 100200 | 6 | `chergui` |
| CHG-001 émetteur inconnu | 100201 | 10 | `chergui_unknown_emitter` |
| CHG-002 identifiant dupliqué | 100202 | 12 | `chergui_duplicate_id` |
| CHG-003 commande non signée | 100203 | 8 | `chergui_unsigned_command` |
| CHG-004 saut GPS | 100204 | 10 | `chergui_gps_jump` |

Les niveaux reprennent ceux du capteur (`rule.level`, [docs/alert-format.md](../docs/alert-format.md)).
Les champs de l'alerte sont disponibles sous `data.*` : `data.sysid`,
`data.rule.id`, `data.evidence.target_system`, `data.evidence.speed_mps`…

Aucune **réponse active** n'est associée : Wazuh affiche et archive, il n'agit
pas sur la flotte (charte du projet).

## Installation sur un Wazuh existant

1. Copier les deux fichiers dans `/var/ossec/etc/decoders/` et `/var/ossec/etc/rules/`.
2. Faire lire le fichier d'alertes du capteur, avec l'en-tête qui identifie l'origine
   (dans `ossec.conf` du manager ou d'un agent) :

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
Avec `out_format`, c'est la **configuration du collecteur** qui dit d'où vient
la ligne ; le décodeur `chergui` s'y accroche par `program_name`.

# Test des règles Wazuh

`samples.txt` : une alerte réelle du labo par règle Chergui et par niveau possible
(les variantes de niveau de CHG-003, CHG-005 et CHG-006 sont des copies dont seul
`rule.level` change). Chaque ligne commence par l'identifiant de la règle Wazuh
attendue. Données du simulateur uniquement (positions du labo SITL).

```bash
./lab/wazuh/reload-rules.sh   # après une modification de wazuh/rules ou wazuh/decoders
./wazuh/tests/run.sh          # passe chaque alerte dans wazuh-logtest et compare
```

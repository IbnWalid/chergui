# ADR-0004 : moteur de règles en mémoire, alertes JSON Lines, flotte en YAML

- **Statut** : accepté
- **Date** : 2026-12-09

## Contexte

La phase 2 ajoute quatre règles (émetteur inconnu, identifiant dupliqué, commande
non signée, saut GPS) et l'envoi des alertes vers Wazuh. Il faut choisir où
vivent les règles, comment on les configure et quel format sort du capteur.

## Options étudiées

1. **Règles dans Wazuh uniquement** (le capteur envoie chaque message, Wazuh
   corrèle) : un message par ligne à ~120 msg/s pour 3 drones inonde le SIEM, et
   les règles à état (suite des `seq`, positions successives) sont difficiles à
   exprimer dans les règles XML de Wazuh.
2. **Moteur générique externe** (Sigma, Suricata, Zeek) : puissant, mais aucun
   ne décode MAVLink nativement ; dépendance lourde pour 4 règles.
3. **Petit moteur dans le capteur** : chaque règle est une classe Python qui
   reçoit les messages un par un et garde son état en mémoire ; le capteur
   n'envoie que les alertes.

## Décision

Option 3.

- `Rule.check(observation) → [Alert]` ; registre `RULES` (nom de configuration →
  classe) ; règle active par défaut, désactivable par `enabled: false`.
- Configuration YAML (`yaml.safe_load` uniquement), **validation stricte** : une
  clé ou une règle inconnue est refusée, pour qu'une faute de frappe ne
  désactive pas un réglage en silence.
- Anti-répétition dans le moteur (règle + émetteur + clé, `cooldown_s`), avec le
  nombre de répétitions tues dans l'alerte suivante.
- Une exception dans une règle est journalisée et comptée, sans arrêter le
  capteur : les règles lisent des champs contrôlés par un attaquant.
- Sortie JSON Lines (`docs/alert-format.md`), niveaux sur l'échelle Wazuh 0-15 ;
  Wazuh lit le fichier d'alertes et n'a qu'à classer et afficher.

## Conséquences

- **Positives** : règles testables sans SIEM ; volume vers Wazuh réduit aux
  alertes ; format stable et documenté, réutilisable par un autre SIEM.
- **Négatives** : l'état des règles est perdu au redémarrage du capteur ; la
  corrélation entre capteurs n'est pas possible (un seul point d'observation).
- **Mémoire bornée** : l'état est indexé par (sysid, compid), au plus 65 536 clés.
- **Dépendance** : PyYAML (MIT, référence en Python ; déjà présent via
  pre-commit). Alternative écartée : TOML (`tomllib`, sans dépendance), parce que
  la feuille de route demande du YAML, format habituel des équipes SOC.

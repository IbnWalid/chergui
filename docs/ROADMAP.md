# Feuille de route Chergui

## Fait — Phase 1 : laboratoire
- [x] Squelette du dépôt : uv, structure src/, pre-commit (gitleaks, ruff), README avec charte, SECURITY.md, licence Apache-2.0, test minimal
- [x] Labo : 3 drones simulés en SITL (choix PX4 ou ArduPilot justifié dans une ADR) + routeur MAVLink, lançables avec une seule commande (`./lab/up.sh`)
- [x] Capteur v0 : écoute passive du flux MAVLink (pymavlink), écrit une ligne JSON par message (horodatage, sysid, compid, type, signé ou non)
- [x] Tests unitaires du capteur sur des trames enregistrées (pas besoin du labo pour les lancer)
- [x] Documentation : démarrage rapide dans le README, ADR des choix, modèle de menaces (docs/threat-model.md)

## En cours — Phase 2 : capteur v0.1
- [x] Corrections de la revue de la phase 1 : renommer le champ signed en signature_present (code, tests, README, ADR) ; ajouter le contrôle de la charte comme hook local dans .pre-commit-config.yaml (TM-005) ; ajouter pip-audit à pre-commit ; ajouter une CI GitHub Actions (uv sync, pytest, pre-commit) avec des actions épinglées par SHA.
- [x] Robustesse du décodeur : tests de propriétés avec hypothesis (flux aléatoires, octets parasites, trames tronquées). Aucune exception, aucune trame valide perdue.
- [x] Moteur de règles et format d'alerte : alerte JSON documentée dans docs/alert-format.md (rule.id, rule.level, description, sysid, compid, preuves), configuration de la flotte en YAML (liste blanche des sysid/compid autorisés).
- [x] Règle « émetteur inconnu » : sysid/compid absent de la liste blanche.
- [x] Règle « identifiant dupliqué » : incohérences des numéros de séquence pour un même sysid/compid (voir le journal de la phase 1), pas la fréquence des HEARTBEAT.
- [x] Règle « commande non signée » : message de commande (COMMAND_LONG, COMMAND_INT, SET_MODE, MISSION_*) sans signature présente. Le capteur observe seulement et ne bloque rien.
- [x] Règle « saut GPS » : vitesse implicite entre deux GLOBAL_POSITION_INT au-delà d'un seuil configurable.
- [x] Scénarios de labo pour déclencher chaque règle, uniquement par configuration SITL et outils standard du labo : 4e drone simulé avec un sysid en double, station sol hors liste blanche, commande MAVProxy vers un drone simulé, paramètres de glitch GPS d'ArduPilot (SIM_GPS*). Aucun outil d'attaque.
- [ ] Wazuh en Docker single-node dans lab/, décodeur et règles Chergui dans wazuh/, alertes visibles dans le tableau de bord. Documente le réglage vm.max_map_count pour WSL2.
  - En attente d'Amine : lancer `./lab/wazuh/up.sh` (il génère les mots de passe, que Claude n'a pas le droit de créer), puis `./lab/wazuh/check.sh` et le tableau de bord. Le reste est fait et vérifié (voir JOURNAL).
- [x] Démo : ./lab/demo.sh lance les 4 scénarios l'un après l'autre et affiche les alertes, avec une section « Démo » dans le README.

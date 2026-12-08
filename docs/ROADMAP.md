# Feuille de route Chergui

## En cours — Phase 1 : laboratoire
- [x] Squelette du dépôt : uv, structure src/, pre-commit (gitleaks, ruff), README avec charte, SECURITY.md, licence Apache-2.0, test minimal
- [ ] Labo : 3 drones simulés en SITL (choix PX4 ou ArduPilot justifié dans une ADR) + routeur MAVLink, lançables avec une seule commande (`./lab/up.sh`)
- [ ] Capteur v0 : écoute passive du flux MAVLink (pymavlink), écrit une ligne JSON par message (horodatage, sysid, compid, type, signé ou non)
- [ ] Tests unitaires du capteur sur des trames enregistrées (pas besoin du labo pour les lancer)
- [ ] Documentation : démarrage rapide dans le README, ADR des choix, modèle de menaces (docs/threat-model.md)

## Suivant — Phase 2 : capteur v0.1 (démo entretiens)
- [ ] Règles : émetteur inconnu, identifiant dupliqué, commande non signée, saut GPS
- [ ] Scénarios de labo qui déclenchent chaque règle (configuration SITL, pas d'outil d'attaque)
- [ ] Wazuh en Docker + décodeur et règles Chergui, alertes visibles dans le tableau de bord
- [ ] Vidéo ou GIF de démo dans le README

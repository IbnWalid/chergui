# Feuille de route Chergui

## Fait — Phase 1 : laboratoire
- [x] Squelette du dépôt : uv, structure src/, pre-commit (gitleaks, ruff), README avec charte, SECURITY.md, licence Apache-2.0, test minimal
- [x] Labo : 3 drones simulés en SITL (choix PX4 ou ArduPilot justifié dans une ADR) + routeur MAVLink, lançables avec une seule commande (`./lab/up.sh`)
- [x] Capteur v0 : écoute passive du flux MAVLink (pymavlink), écrit une ligne JSON par message (horodatage, sysid, compid, type, signé ou non)
- [x] Tests unitaires du capteur sur des trames enregistrées (pas besoin du labo pour les lancer)
- [x] Documentation : démarrage rapide dans le README, ADR des choix, modèle de menaces (docs/threat-model.md)

## Fait — Phase 2 : capteur v0.1
- [x] Corrections de la revue de la phase 1 : renommer le champ signed en signature_present (code, tests, README, ADR) ; ajouter le contrôle de la charte comme hook local dans .pre-commit-config.yaml (TM-005) ; ajouter pip-audit à pre-commit ; ajouter une CI GitHub Actions (uv sync, pytest, pre-commit) avec des actions épinglées par SHA.
- [x] Robustesse du décodeur : tests de propriétés avec hypothesis (flux aléatoires, octets parasites, trames tronquées). Aucune exception, aucune trame valide perdue.
- [x] Moteur de règles et format d'alerte : alerte JSON documentée dans docs/alert-format.md (rule.id, rule.level, description, sysid, compid, preuves), configuration de la flotte en YAML (liste blanche des sysid/compid autorisés).
- [x] Règle « émetteur inconnu » : sysid/compid absent de la liste blanche.
- [x] Règle « identifiant dupliqué » : incohérences des numéros de séquence pour un même sysid/compid (voir le journal de la phase 1), pas la fréquence des HEARTBEAT.
- [x] Règle « commande non signée » : message de commande (COMMAND_LONG, COMMAND_INT, SET_MODE, MISSION_*) sans signature présente. Le capteur observe seulement et ne bloque rien.
- [x] Règle « saut GPS » : vitesse implicite entre deux GLOBAL_POSITION_INT au-delà d'un seuil configurable.
- [x] Scénarios de labo pour déclencher chaque règle, uniquement par configuration SITL et outils standard du labo : 4e drone simulé avec un sysid en double, station sol hors liste blanche, commande MAVProxy vers un drone simulé, paramètres de glitch GPS d'ArduPilot (SIM_GPS*). Aucun outil d'attaque.
- [x] Wazuh en Docker single-node dans lab/, décodeur et règles Chergui dans wazuh/, alertes visibles dans le tableau de bord. Documente le réglage vm.max_map_count pour WSL2.
  - Validé par Amine en conditions réelles : 10 alertes reçues dans Wazuh (100201 : 1, 100202 : 1, 100203 : 6, 100204 : 2).
- [x] Démo : ./lab/demo.sh lance les 4 scénarios l'un après l'autre et affiche les alertes, avec une section « Démo » dans le README.

## Fait — Phase 3 : vue flotte, posture, tableau de bord (v0.5)

### A. Finitions de la v0.1
- [x] Réduire le bruit de CHG-003 : commandes classées par criticité (lecture, contrôle, critique) ; signature attendue ou non par drone dans la flotte ; nouvelle règle CHG-005 « liaison sans signature » (une alerte de posture par liaison, au plus une fois par heure) ; CHG-003 réservée aux commandes de contrôle et critiques, plus grave si la signature était attendue. Le scénario 3 (DO_SET_MODE) reste détecté ; GET_HOME_POSITION ne produit plus d'alerte de niveau ≥ 8. ADR.
- [x] Durcir le conteneur du capteur : cap_drop ALL + NET_RAW seule, no-new-privileges, lecture seule (tmpfs si besoin), limites mémoire/CPU, utilisateur non root avec capacité de fichier si possible. Démo toujours verte. Mise à jour de TM-009 et de l'ADR-0005.
- [x] Dédoublonnage et rejeu : compter les copies écartées par --dedup-window, distinguer copies attendues du routeur et répétitions anormales ; pour les trames signées, horodatage de signature (48 bits) croissant par couple link_id/sysid. Règle CHG-006 « rejeu probable » ; angle mort documenté dans le modèle de menaces.

### B. Vue flotte
- [x] Cohérence interne d'un drone (CHG-007) : GPS_RAW_INT, GLOBAL_POSITION_INT, VFR_HUD et altitude baro ; divergence durable au-delà de seuils configurables, justifiés dans une ADR.
- [x] Consensus de flotte (CHG-008) : anomalie GPS simultanée de même direction et ampleur sur plusieurs drones, ou chute simultanée des satellites / de la précision (HDOP) → alerte de flotte « brouillage ou leurrage GNSS probable dans la zone » (drones concernés, zone) ; un seul drone qui dévie = anomalie individuelle.
- [x] Scénarios de labo pour CHG-006, CHG-007 et CHG-008, uniquement par paramètres SITL (glitch GPS sur un drone puis sur les 3, SIM_GPS* satellites ou bruit) et outils standards du labo. Rejeu testé sur des trames enregistrées dans les tests unitaires, jamais par réémission sur le réseau du labo. Ajout à ./lab/demo.sh.

### C. Audit de posture
- [x] Commande `chergui audit` : observation pendant N secondes (direct ou fichier), rapport par liaison (sysid/compid) : proportion MAVLink 1/2, proportion signée, link_id observés, commandes non signées par criticité, âge de la clé si une date de rotation est déclarée (le capteur n'a pas la clé, il le dit). Sorties JSON et Markdown, note de posture par liaison et recommandations.

### D. Tableau de bord web (lecture seule)
- [x] Tableau de bord local (FastAPI ou équivalent léger, ADR, supply-chain-guard) : écoute sur 127.0.0.1 seulement, aucune route qui écrit ou émet vers un drone ; carte des drones (bibliothèque embarquée, sans CDN), posture par liaison, dernières alertes, indicateur de flotte ; CSP stricte, X-Content-Type-Options, frame-ancestors none. Tests. Mode d'emploi dans le README.

### E. Version 0.5
- [x] Documentation : README (tableau CHG-001 à CHG-008, nouvelle démo, emplacements pour captures/GIF), docs/alert-format.md, modèle de menaces, règles et décodeur Wazuh pour les nouvelles règles.
- [x] Préparer la version : CHANGELOG.md (Keep a Changelog), 0.5.0 dans pyproject.toml, tag git local v0.5.0 sur dev. Ne pousser ni le tag ni les branches.
- [x] Brouillon d'article de blog docs/blog/2026-12-chergui-v0.5.md (~1 200 mots) : problème, approche passive, architecture, 8 règles, démo, limites, suite. Ton factuel, aucun détail utile pour attaquer un vrai drone.

## Fait — v0.5.1 : finitions

- [x] Tableau de bord : refuser toute requête dont l'en-tête Host n'est pas 127.0.0.1:PORT ou localhost:PORT (protection contre le DNS rebinding), avec des tests. Mise à jour de TM-012 et de l'ADR-0010 (http.server n'est pas prévu pour la production, d'où l'usage strictement local).
- [x] Volume d'alertes : mesurer la répartition des alertes par règle pendant la démo ; si une règle dépasse 20 alertes pour un même scénario, corriger l'agrégation. Objectif : moins de 40 alertes pour la démo complète. Résultat documenté.
- [x] CHG-007 en analyse de fichier : durées mesurées à partir des horodatages des messages (time_boot_ms) plutôt que de l'horloge, pour que la règle fonctionne aussi hors ligne. Tests.
- [x] Version écrite à un seul endroit, via importlib.metadata.
- [x] Exception pour .env.example dans les règles deny et dans le hook protect-files, puis création du fichier s'il est utile.
- [x] Article de blog : chaque affirmation factuelle sur MAVLink et la signature renvoie à une source (documentation MAVLink, publications), sinon elle est reformulée comme une observation du labo.
- [x] Si la CI GitHub a échoué : corriger. (État GitHub illisible d'ici ; flux rejoué dans un clone neuf : vert.)
- [x] lab/wazuh/check.sh --since <horodatage> : ne compter que les alertes postérieures à un instant donné ; demo.sh note l'heure de départ et affiche à la fin le nombre d'alertes de cette démo uniquement, par règle.
- [x] CHG-008 : au scénario 7, les 3 drones sont décalés mais l'alerte n'en cite que 2 ; au scénario 8, le drone 2 manque. Fenêtre de consensus corrigée pour regrouper tous les drones touchés, avec un test qui l'exige.
- [x] La démo annonce que les PARAM_SET non signés du banc de test déclenchent CHG-003 (comportement attendu) et les compte à part dans le bilan.
- [x] Expliquer le compteur CHG-005 « 54 alertes depuis le démarrage » à la ligne de base ; vérifier que la limite d'une alerte par heure et par liaison tient vraiment.
- [x] check.sh --since : la démo n'affiche que ses propres alertes.

## Fait — v0.5.2 : fiabilité du labo

- [x] check.sh attend que le compte de Wazuh se stabilise (deux lectures identiques à 5 s d'intervalle, 60 s au maximum), puis le compare au bilan du capteur et signale tout écart (le CHG-008 du scénario 8 manquait à chaque démo : 31 contre 32).
- [x] up.sh vérifie précisément les sysid 1, 2 et 3 et échoue s'il en manque un (« sysid 1, 3, 255 » a déjà été accepté).
- [x] Chaque attente de la démo a un délai maximum (60 s) et se termine par un échec explicite qui nomme le scénario (blocage indéfini déjà vu au scénario 4).
- [x] lab/wazuh/down.sh, avec une option --reset (suppression des volumes), documentée.

## Fait — v0.6 : résilience et Remote ID

- [x] CHG-009 « liaison perdue » : un drone de la liste blanche sans HEARTBEAT depuis N secondes (configurable). Une alerte de perte, puis une alerte de retour.
- [x] CHG-010 « qualité de liaison dégradée » à partir de RADIO_STATUS (RSSI, bruit, erreurs), seuils justifiés dans une ADR. Tests sur trames fabriquées dans les tests unitaires, jamais émises sur le réseau du labo.
- [x] Stockage et renvoi : si le SIEM est injoignable, les alertes sont gardées sur disque (taille maximale configurable) et renvoyées dans l'ordre, sans doublon. Scénario de démo : couper le réseau capteur → Wazuh, puis vérifier que toutes les alertes arrivent.
- [x] Signe de vie du capteur : un battement régulier, et une règle Wazuh qui alerte en son absence. Scénario : arrêter le capteur.
- [x] CHG-011 « incohérence Remote ID » : position annoncée par OPEN_DRONE_ID_LOCATION comparée à la position de télémétrie du même drone. Vérifier si ArduPilot SITL peut émettre ces messages (option opendroneid) ; sinon, tests sur trames fabriquées seulement.
- [x] Modèle de menaces (brouillage de la liaison d'alerte, usurpation de Remote ID), README, démo et Wazuh à jour.

## Fait — v0.7 : mesurer

- [x] Paquets perdus par le noyau comptés dans le signe de vie, CHG-000 si la perte dure.
- [x] Réglages du banc de démo espacés : nombre d'alertes stable, plafond gardé à 50.
- [x] CHG-009 hors ligne à l'heure de capture (`.pcap`, `.tlog`).
- [x] docs/datasets.md : jeux MAVLink publics, licence, format, étiquettes.
- [x] Convertisseurs vers `.tlog`, avec tests.
- [x] `chergui bench` : précision, rappel, faux positifs par heure, délai, par règle.
- [x] docs/benchmark.md : résultats reproductibles, y compris les mauvais.
- [x] Corpus Remote ID hors ligne pour CHG-011.

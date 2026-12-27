# Décisions d'architecture (ADR)

Chaque choix structurant est expliqué dans un court document : contexte,
options, décision, conséquences. Une ADR acceptée n'est pas réécrite : on en
écrit une nouvelle qui la remplace.

| ADR | Titre | Statut |
|-----|-------|--------|
| [0001](0001-simulateur-ardupilot-sitl.md) | ArduPilot SITL (et non PX4) pour le labo | accepté |
| [0002](0002-routeur-mavlink-et-reseau-du-labo.md) | mavlink-router et réseau Docker isolé | accepté |
| [0003](0003-conception-du-capteur-passif.md) | Capteur passif par construction, découpage des trames maison | accepté |
| [0004](0004-moteur-de-regles.md) | Moteur de règles en mémoire, alertes JSON Lines, flotte en YAML | accepté |
| [0005](0005-capteur-en-sonde-reseau.md) | Capteur en sonde réseau passive (source `capture:`) | accepté |
| [0006](0006-integration-wazuh.md) | Intégration Wazuh : collecte par fichier, décodeur par `program_name`, secrets générés | accepté |
| [0007](0007-criticite-des-commandes-et-posture.md) | Criticité des commandes et alertes de posture (CHG-003, CHG-005) | accepté |
| [0008](0008-seuils-de-coherence-interne.md) | Seuils de la cohérence interne d'un drone (CHG-007) | accepté |
| [0009](0009-bareme-audit-de-posture.md) | Barème de l'audit de posture (`chergui audit`) | accepté |
| [0010](0010-tableau-de-bord-bibliotheque-standard.md) | Tableau de bord web en lecture seule, bibliothèque standard seule | accepté |
| [0011](0011-seuils-qualite-de-liaison-radio.md) | Seuils de CHG-010, qualité de liaison radio (RADIO_STATUS) | accepté |
| [0012](0012-relais-siem-stockage-et-renvoi.md) | Relais des alertes vers le SIEM, stockage sur disque et renvoi | accepté |
| [0013](0013-angles-morts-du-capteur.md) | Angles morts : décodage par liaison, signature non attendue, plafond d'alertes, fragments | accepté |
| [0014](0014-captures-horodatees.md) | Captures horodatées `.pcap` et `.tlog` pour l'analyse hors ligne | accepté |
| [0015](0015-banc-evaluation.md) | Banc d'évaluation `chergui bench` : mesures par événement | accepté |

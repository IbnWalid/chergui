# Journal des modifications

Toutes les évolutions notables de Chergui. Format :
[Keep a Changelog](https://keepachangelog.com/fr/1.1.0/), versions
[sémantiques](https://semver.org/lang/fr/) (avant 1.0, une version mineure peut
changer le format de configuration ; le format des alertes reste `format_version: 1`).
Le détail tâche par tâche est dans [docs/JOURNAL.md](docs/JOURNAL.md).

## [Non publié]

Mesurer la détection : banc d'évaluation, jeux publics, et un capteur qui dit ce qu'il perd.

### Ajouté
- Paquets perdus par le noyau : total dans le signe de vie (`lost_packets`), et alerte
  CHG-000 (`packet_loss`, Wazuh 100292) si la perte dure 30 s.
- `file:` lit les captures horodatées `.pcap` et `.tlog` (ADR-0014).
- Démo : réglages du banc espacés de 25 s, un seul `PARAM_SET` en diffusion pour la flotte.
  Nombre d'alertes stable (43), plafond inchangé (50).
- `chergui bench` : précision, rappel, faux positifs par heure et délai de détection, par
  règle, sur des captures étiquetées (ADR-0015).
- `benchmark/convert.py` : MAVHoney-D46 et captures Open Drone ID vers `.tlog`.
- `benchmark/remote_id.py` : corpus Remote ID hors ligne et reproductible pour CHG-011.
- `docs/benchmark.md` : résultats, y compris ce que Chergui manque ; sessions étiquetées du
  labo simulé (`benchmark/lab-session.sh`, `benchmark/label.py`).

### Corrigé
- CHG-009 hors ligne : mesurée à l'heure de capture. Sur un gros fichier brut, la durée de
  lecture pouvait passer pour un silence du drone.

## [0.6.1] - 2026-12-26

Angles morts : ce qu'un émetteur hostile pouvait cacher au capteur (ADR-0013).

### Corrigé
- CHG-003 se taisait devant n'importe quel bloc de signature, même forgé. Il ne se
  tait plus que si la cible attend la signature (`evidence.signature`).
- Un seul décodeur servait à toutes les liaisons : un datagramme tronqué retardait les
  trames des autres émetteurs et faisait passer les recopies du routeur pour des
  rejeux (fausses CHG-006 à 0,00 s). Chaque liaison a maintenant le sien.
- Une trame signée dont la signature contient 0xFD ou 0xFE sortait après sa recopie par
  le routeur (fausse CHG-006), et un message hors dialecte seul dans son datagramme
  était perdu : une trame qui finit avec son datagramme est maintenant décodée aussitôt.
- Commande en diffusion avec un bloc de signature : CHG-003 ne se tait que si **tous** les
  véhicules attendent la signature, et non un seul.
- `lab/wazuh/init.sh` : l'indexeur et le tableau de bord ne démarraient pas si l'uid de
  l'utilisateur n'était pas 1000 (clés illisibles par les conteneurs).
- Labo sous Ubuntu 24.04 : le routeur n'envoyait rien à ses clients TCP (AppArmor refuse
  l'adresse tronquée que mavlink-router passe à `sendto`) ; correctif appliqué à la
  construction (`lab/router/tcp-sans-adresse.patch`).
- Le capteur perdait des paquets pendant les rafales (1,3 % mesuré dans le labo), d'où de
  fausses CHG-002 et CHG-006 : tampon de capture agrandi, limite du conteneur à 1 CPU.
- Un balayage d'identifiants produisait une alerte par identifiant (65 279 mesurées).
  Plafond de 50 alertes par règle et par période, puis une synthèse.
- Les paquets IPv4 fragmentés étaient ignorés par la source `capture:` ; ils sont recollés.
- Une seule trame signée datée du futur faisait passer toutes les suivantes pour des
  rejeux (CHG-006) ; elle est signalée et n'est plus prise comme référence.

## [0.6.0] - 2026-12-10

Résilience et Remote ID.

### Ajouté
- CHG-009 `link_lost` : un drone déclaré sans `HEARTBEAT` depuis 10 s (perte), puis son
  retour. Le moteur reçoit l'heure même sans trafic (sources réseau, `tick`).
- CHG-010 `radio_link` : liaison radio dégradée d'après `RADIO_STATUS` (marge de fondu,
  erreurs de réception), seuils dans l'ADR-0011.
- CHG-011 `remote_id` : position `OPEN_DRONE_ID_LOCATION` en désaccord avec la
  télémétrie du même drone. Les drones du labo émettent leur Remote ID (`lab.parm`).
- `chergui forward` (service `relais`) : alertes transmises à Wazuh en syslog TCP, avec
  stockage sur disque et renvoi dans l'ordre, sans doublon, après une coupure ; taille
  maximale du retard (ADR-0012).
- Signe de vie du capteur (CHG-000, `--heartbeat`) et veille Wazuh qui alerte sur son
  absence (règle 100295).
- Scénarios 9 (coupure de la liaison d'alertes), 10 (capteur arrêté), 11 (liaison perdue) ;
  `lab/wazuh/wait-rule.sh`.
- Modèle de menaces : TM-014 (liaison d'alertes, syslog non chiffré), TM-015 (Remote ID),
  TM-016 (liaison des drones).

### Modifié
- Wazuh ne lit plus le fichier d'alertes : il reçoit le syslog du relais (réseau `siem`
  à sous-réseau fixe 172.29.0.0/24). Après mise à jour : `./lab/wazuh/down.sh` puis
  `./lab/wazuh/up.sh` (le réseau `siem` est recréé).
- `rule.category` peut valoir `health` (CHG-000) ; les signes de vie ne comptent pas dans
  les bilans.
- Plafond de la démo : 50 alertes (11 scénarios).

### Corrigé
- Les alertes écrites pendant un arrêt du manager Wazuh n'étaient pas toutes indexées :
  le relais les renvoie.

## [0.5.2] - 2026-12-10

### Corrigé
- Wazuh : les alertes CHG-008 de leurrage étaient rejetées par l'indexeur (conflit de type
  dans `evidence.drones`). **Format** : `shift_m` devient un entier (mètres) et `hdop`
  devient `eph` (HDOP × 100, entier) dans ce tableau.
- `up.sh` exige un flux de chacun des drones sysid 1, 2 et 3.
- Démo : délai maximum sur chaque attente, échec qui nomme le scénario.

### Ajouté
- `check.sh` : attente d'un compte stable, `--expect` (comparaison au capteur), `--since`
  sur l'horodatage du capteur.
- `lab/wazuh/down.sh [--reset] [--dry-run]`.

## [0.5.1] - 2026-12-09

### Corrigé
- Tableau de bord : en-tête `Host` unique et exactement `127.0.0.1:PORT` ou `localhost:PORT` (DNS rebinding).
- CHG-007 mesure ses durées sur l'horloge du drone : fonctionne aussi en analyse de fichier.
- CHG-008 regroupe tous les drones touchés dans une même alerte (épisode `gather_s`).
- Dédoublonnage : une trame identique après un tour complet de `seq` n'est plus un faux rejeu.

### Ajouté
- `lab/wazuh/check.sh --since` ; bilan de la démo par scénario et par règle, CHG-003 du banc de test comptées à part.
- Sources de l'article de blog ; exception `.env.example` (hook et règles deny).

### Modifié
- Version lue par `importlib.metadata` (seule source : `pyproject.toml`).

## [0.5.0] - 2026-12-09

Phase 3 : vue flotte, posture, tableau de bord.

### Ajouté

- **CHG-005 « liaison sans signature »** (catégorie `posture`) : une alerte par liaison,
  répétée au plus une fois par heure ; niveau 10 si la flotte attend la signature.
- **CHG-006 « rejeu probable »** : trame répétée à l'identique (hors recopies attendues
  du routeur) et horodatage de signature qui recule sur un flux (sysid, compid, link_id).
- **CHG-007 « cohérence interne »** : GPS contre position estimée, vitesse sol et altitude
  barométrique ; divergence durable (5 s) au-delà de seuils justifiés (ADR-0008).
- **CHG-008 « consensus de flotte GNSS »** : même décalage GPS, ou même dégradation
  (satellites, HDOP), sur plusieurs drones à la fois : alerte de flotte (leurrage ou
  brouillage probable) avec drones touchés et zone.
- Criticité des commandes (lecture, contrôle, critique) et clé de flotte
  `signing_expected` par drone (ADR-0007) ; `signing_key_rotated` pour l'âge de clé.
- **`chergui audit`** : rapport de posture par liaison (MAVLink 1/2, part signée,
  link_id, commandes non signées par criticité, âge de clé déclaré), note A à E
  (ADR-0009), JSON ou Markdown.
- **`chergui dashboard`** : tableau de bord web en lecture seule sur 127.0.0.1 (carte
  locale des drones, posture, alertes, indicateur de flotte), bibliothèque standard
  seule, CSP stricte (ADR-0010).
- Champ `rule.category` (`detection` ou `posture`) dans les alertes (ajout compatible).
- Labo : scénarios 5 à 8 (rejeu analysé hors ligne, incohérence d'un drone, leurrage
  et brouillage simulés sur la flotte), démo à 8 scénarios ; flux baromètre des SITL.
- Wazuh : règles pour CHG-005 à CHG-008, règles enfants par niveau, test par
  `wazuh-logtest` (`wazuh/tests/`), script `lab/wazuh/reload-rules.sh`.
- Modèle de menaces : TM-011 (rejeu), TM-012 (tableau de bord), TM-013 (GNSS).

### Modifié

- **CHG-003** ne signale plus que les commandes de contrôle et critiques (les demandes
  de lecture comme `GET_HOME_POSITION` ne sont plus des alertes) ; niveaux 6 / 8, ou
  10 / 12 si la signature est attendue.
- **Capteur durci** : démarre avec `NET_RAW`, ouvre la capture puis abandonne tout
  privilège (`--drop-privileges`, UID 1001, aucune capacité) ; conteneur en lecture
  seule, `cap_drop: ALL`, `no-new-privileges`, limites mémoire, CPU et processus.
- `--dedup-window` distingue les recopies attendues du routeur (une par destinataire)
  des répétitions anormales, transmises à CHG-006 ; le bilan compte les deux.
- Démo : la ligne de base compte les alertes de détection ; la posture est affichée à part.

### Corrigé

- CHG-003 ignorait la cible de `MANUAL_CONTROL` (champ `target`).
- CHG-008 mesure le temps avec l'horloge du drone : en analyse de fichier, un vol en
  formation n'est plus pris pour un leurrage.

## [0.1.0] - 2026-12-09

Phase 2 : capteur v0.1 (version non étiquetée dans Git).

### Ajouté

- Moteur de règles avec anti-répétition, format d'alerte JSON documenté, flotte en YAML.
- Règles CHG-001 (émetteur inconnu), CHG-002 (identifiant dupliqué), CHG-003 (commande
  non signée), CHG-004 (saut GPS).
- Capteur en sonde réseau passive (`capture:`, ADR-0005) dans le labo.
- Intégration Wazuh : décodeur, règles 100200-100204, Wazuh single-node dans le labo.
- Scénarios de labo 1 à 4 et démo (`lab/demo.sh`).

### Corrigé

- Revue de la phase 1 : champ `signature_present`, contrôle de la charte en pre-commit,
  pip-audit, CI ; tests de propriétés du décodeur.

## [0.0.1] - 2026-12-09

Phase 1 : socle.

### Ajouté

- Squelette du dépôt (uv, pre-commit, gitleaks, ruff, charte défensive, licence).
- Labo de 3 drones ArduCopter SITL et mavlink-router.
- Capteur v0 : écoute MAVLink passive (UDP, TCP, fichier), décodeur résistant,
  sortie JSON ; ADR et modèle de menaces.

[Non publié]: https://github.com/IbnWalid/chergui/compare/v0.6.1...HEAD
[0.6.1]: https://github.com/IbnWalid/chergui/releases/tag/v0.6.1
[0.6.0]: https://github.com/IbnWalid/chergui/releases/tag/v0.6.0
[0.5.2]: https://github.com/IbnWalid/chergui/releases/tag/v0.5.2
[0.5.1]: https://github.com/IbnWalid/chergui/releases/tag/v0.5.1
[0.5.0]: https://github.com/IbnWalid/chergui/releases/tag/v0.5.0

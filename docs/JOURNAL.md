# Journal de bord

Une entrée par tâche de la feuille de route : ce qui est fait, les choix et
leurs raisons, les dépendances ajoutées, les points à relire.

## 2026-12-09 — Squelette du dépôt

- **Fait** : `pyproject.toml` (structure `src/`, backend `uv_build`, Python ≥ 3.12),
  paquet `chergui` avec une CLI minimale (`chergui --version`), test de fumée,
  pre-commit (gitleaks, ruff, hygiène), README avec la charte, SECURITY.md,
  licence Apache-2.0 (texte officiel, SHA-256 vérifié).
- **Choix** : hooks pre-commit figés par SHA (`autoupdate --freeze`), car un tag
  peut être déplacé. Ruff avec les règles `S` (bandit) et `D` (docstrings) pour
  appliquer la charte « docstrings partout ». Skills tiers de `.claude/` exclus
  du formatage pour les garder identiques à leur source (gitleaks les scanne quand même).
- **Dépendances (dev)** : `pytest` (standard de fait), `ruff` (lint + format en
  un seul outil, remplace flake8/black/isort/bandit), `pre-commit` (exigé par
  CLAUDE.md). Projets très maintenus ; scan supply-chain-guard propre (2 faux
  positifs : `.pth` système d'Ubuntu, hors projet).
- **Outil installé** : uv 0.13.13 n'était pas présent. Installé dans
  `~/.local/bin` depuis la release GitHub officielle, SHA-256 vérifié.
- **À relire** : `.env.example` non créé, car la règle de refus `Read(./.env.*)`
  de `.claude/settings.json` le bloque aussi (aucune variable nécessaire en phase 1).

## 2026-12-09 — Labo : 3 drones SITL + routeur MAVLink

- **Fait** : `lab/compose.yaml` (3 ArduCopter SITL sysid 1/2/3 + mavlink-router),
  `./lab/up.sh` (construit, lance, puis vérifie les HEARTBEAT des 3 drones),
  `./lab/down.sh`, `lab/check_heartbeats.py` (lecture TCP passive, bibliothèque standard).
- **Choix** : ArduPilot plutôt que PX4 (ADR-0001 : pas de Gazebo, signature MAVLink2,
  `--sysid` natif). mavlink-router avec un port UDP par drone (ADR-0002). Images
  compilées depuis les sources, tag ET SHA vérifiés. Conteneurs non-root, `read_only`,
  `cap_drop: ALL`, réseau des drones `internal`, port 5760 publié en 127.0.0.1 seulement.
- **Piège rencontré** : depuis ArduPilot 4.7, les paramètres `SR0_*` s'appellent `MAV1_*`
  (vérifié dans les sources 4.7.3). Le build demandait aussi `pexpect`.
- **Dépendances** : aucune côté Python. Images de base `debian:bookworm-slim`.
- **À relire** : la première construction de l'image SITL prend 10 à 20 min ; la v4 de
  mavlink-router date de 2022 ; les IP du réseau du labo sont fixes (172.28.0.0/24).

## 2026-12-09 — Capteur v0 : écoute passive, une ligne JSON par message

- **Fait** : `chergui listen --source udp:…|tcp:…|file:…` ; champs `timestamp`
  (réception, UTC), `sysid`, `compid`, `type`, `signed`. Service `capteur` ajouté au
  labo (image `Dockerfile` à la racine, uv + `uv.lock`, non-root) : le routeur lui
  pousse le flux en UDP (`docker compose -f lab/compose.yaml logs -f capteur`).
- **Choix** : le capteur ouvre lui-même ses sockets et donne les octets à un analyseur
  pymavlink créé **sans fichier de sortie** (passif par construction, plutôt que
  `mavutil.mavlink_connection`, qui sait émettre). `signed` est lu dans
  `incompat_flags` : sans clé, pymavlink répond toujours `get_signed() == False`.
  Il signifie donc « signature présente », pas « signature valide ».
- **Essais** : `shutdown(SHUT_WR)` sur la source TCP aurait garanti côté système
  qu'aucune écriture n'est possible, mais mavlink-router coupe alors la connexion
  (vu dans ses journaux). Retiré : la source UDP reste le mode unidirectionnel
  recommandé. Revue : `| head` était signalé comme une panne de source (BrokenPipe),
  corrigé et testé. Fuzzing ponctuel (3000 trames corrompues) : aucune exception.
- **Dépendance** : `pymavlink` 2.4.50 (bibliothèque officielle MAVLink/ArduPilot, LGPLv3,
  publiée régulièrement ; alternatives écartées : analyseur maison = réinventer les CRC
  et dialectes, MAVSDK = lourd et orienté commande). Transitives : `lxml`, `fastcrc`.
- **À relire** : `fastcrc` est un petit projet à un seul mainteneur (dépendance de
  pymavlink, non choisie) ; en rejeu de fichier, tous les messages d'un bloc de 64 Ko
  ont le même horodatage (heure de lecture, pas heure d'origine).

## 2026-12-09 — Tests unitaires sur trames enregistrées

- **Fait** : `tests/data/sitl_3drones_10s.bin` (10 s du labo, provenance dans
  `tests/data/README.md`) et `tests/test_recorded_frames.py` : propriétés (3 drones,
  ~1 HEARTBEAT/s, aucune trame invalide), indépendance au découpage du flux,
  recoupement avec le décodeur maison de `lab/check_heartbeats.py`, cas limites
  (MAVLink1, signée, inconnue, tronquée, CRC faux). 48 tests, < 0,5 s, sans labo.
- **Défaut trouvé et corrigé** : un seul octet parasite 0xFE/0xFD faisait avaler à
  l'analyseur de pymavlink jusqu'à ~280 octets (13 trames perdues dans l'essai) :
  angle mort exploitable pour un IDS. Le capteur découpe maintenant les trames
  lui-même, confie à pymavlink le décodage et le CRC de chaque candidat, et avance
  d'un octet en cas d'échec. Messages d'identifiant inconnu (CRC invérifiable) :
  acceptés seulement si aucune trame connue valide ne commence à l'intérieur ET si
  la trame suivante est valide. `flush()` en fin de flux. Également corrigé : sysid/compid
  à 0 sur les messages inconnus (pymavlink ne remplit pas leur en-tête).
- **Vérifié** : 200 graines × ~250 insertions d'octets parasites dans l'enregistrement
  réel → 0 trame perdue ; 64 Ko d'octets parasites traités en 0,09 s (pas de coût
  quadratique) ; ~128 000 messages/s.
- **Choix** : règle ruff D401 désactivée (grammaire anglaise, docstrings en français) ;
  S311 toléré dans les tests (aléatoire non cryptographique pour générer du bruit).
- **À relire** : `src/chergui/decoder.py` en priorité (logique de resynchronisation) ;
  un message inconnu en toute fin de flux, ou suivi d'octets parasites, est écarté
  (compromis assumé : mieux vaut perdre un message exotique que se laisser aveugler).

## 2026-12-09 — Documentation : démarrage rapide, ADR, modèle de menaces

- **Fait** : README (démarrage rapide vérifié depuis un labo arrêté, exemples de
  commandes, architecture), ADR-0003 (capteur passif par construction, découpage
  des trames maison, sens de `signed`), `docs/threat-model.md` (skill
  security-threat-model : 8 menaces TM-001 à TM-008, frontières, chemins à revoir).
- **Choix** : le skill demande de valider les hypothèses avant le rapport final ; en
  mode autonome, je les ai écrites comme « hypothèses non validées » et
  « questions ouvertes » dans le document, à relire.
- **Correction d'une erreur du journal** : j'avais attribué les HEARTBEAT rapprochés
  du démarrage à un chevauchement de conteneurs. Faux : un démarrage à froid les
  montre aussi, avec des `seq` distincts (0/1, 10/11). C'est ArduPilot qui les émet
  pendant son initialisation ; le capteur est fidèle. Conséquence pour la phase 2 :
  détecter un identifiant dupliqué par les incohérences de `seq`, pas par la fréquence.
- **Constat du modèle de menaces** : `fastcrc` (natif) calcule le CRC de chaque trame
  reçue, donc sur des octets hostiles ; pymavlink a un repli pur Python.
- **À relire** : la priorité « high » de TM-004 (`signed` falsifiable) et les
  recommandations de TM-005 (contrôle de la charte aussi dans pre-commit, pas
  seulement dans le hook de Claude Code).

## 2026-12-09 — Phase 2 : corrections de la revue de la phase 1

- **Fait** : champ `signed` → `signature_present` (et `is_signed` → `has_signature`) dans le
  code, les tests, le README, l'ADR-0003 (note datée) et le modèle de menaces. Contrôle de
  la charte dans pre-commit (hook local `pygrep`) + `tests/test_charte.py` (analyse AST :
  aucun appel d'envoi, `write` réservé aux flux de sortie, `MAVLink(file=None)` obligatoire).
  pip-audit dans pre-commit (`scripts/audit-deps.sh`). CI GitHub Actions (`.github/workflows/ci.yml`).
- **Choix** : pip-audit en hook *local* qui audite `uv export` (versions exactes de `uv.lock`) ;
  le hook officiel n'audite que son propre environnement. CI : actions épinglées par SHA
  (checkout v7.0.1, setup-uv v10.4.2), `permissions: contents: read`, `persist-credentials: false`.
  Vérifié que le hook et le test AST attrapent un `sendto` et un `MAVLink(file=sys.stdout)` plantés.
- **Dépendance (dev)** : `pip-audit` 2.10.1 (PyPA, maintenu par Trail of Bits). Alternatives :
  `safety` (base commerciale), `uvx pip-audit` (version non figée). Coût : ~10 dépendances
  transitives (requests, rich…) limitées au groupe dev, absentes de l'image du capteur.
- **Incident** : la session a commencé sur `main` (fusion faite entre-temps) et le commit de
  la feuille de route y est parti. `dev` a été avancé jusqu'à ce commit ; remettre `main` en
  place (`git branch -f main 24e3d37`) a été refusé par le mode auto → décision laissée à Amine.
- **À relire** : la CI n'a jamais tourné (rien n'est poussé) ; le hook pip-audit a besoin du réseau.

## 2026-12-09 — Robustesse du décodeur : tests de propriétés (hypothesis)

- **Fait** : `tests/test_decoder_properties.py`, 5 propriétés sur des trames générées
  (5 types de messages, MAVLink1/2, signées ou non, sysid/compid/seq quelconques) :
  octets quelconques sans exception, aller-retour exact d'un flux propre, résultat
  indépendant du découpage, aucune trame perdue malgré du bruit entre trames ou une
  trame tronquée. Profils `default` (200 exemples) et `intense` (5000, ~70 s).
- **Défauts trouvés par hypothesis et corrigés** : (1) une trame signée privée de ses
  13 octets de signature (non couverts par le CRC) avalait la trame suivante ; (2) en
  fin de flux, une vraie signature contenant 0xFD faisait rejeter la trame. Principe
  retenu (docstring de `decoder.py`) : des octets invérifiables ne doivent jamais
  avaler des octets vérifiables. Tests de régression explicites ajoutés.
- **Vérifié** : profil intense (25 000 exemples) vert ; débit inchangé (~130 000 msg/s).
- **Dépendance (dev)** : `hypothesis` 6.170.35 (MPL-2.0, référence du test de propriétés
  en Python ; seule dépendance : sortedcontainers). Alternative : fuzzing maison
  (fait en phase 1), sans réduction automatique des contre-exemples.
- **À relire** : une trame signée tronquée est restituée avec `signature_present: true`
  alors que sa signature manque ; c'est un indice d'anomalie à exploiter dans une
  règle future (non fait).

## 2026-12-09 — Moteur de règles et format d'alerte

- **Fait** : `chergui watch --source … --config flotte.yaml [--alerts-file …]` ; `alerts.py`
  (format JSON, `docs/alert-format.md`), `config.py` (flotte YAML, liste blanche sysid →
  compids, `lab/fleet.yaml`), `rules/` (classe `Rule`, registre `RULES`), `engine.py`
  (anti-répétition `cooldown_s` avec `evidence.suppressed`, isolation des règles en erreur).
- **Choix** (ADR-0004) : règles dans le capteur plutôt que dans Wazuh (règles à état,
  volume) ; validation stricte du YAML (clé ou règle inconnue = erreur) ; `safe_load`
  uniquement (testé contre `!!python/object`) ; niveaux sur l'échelle Wazuh 0-15.
  `description` au premier niveau (comme demandé), plus `rule.name`, `sensor`, `format_version`.
- **Dépendance** : PyYAML 6.0.4 passe en dépendance d'exécution (MIT ; déjà verrouillé
  via pre-commit). Alternative : TOML via `tomllib` (sans dépendance), écartée car le
  YAML est demandé et habituel côté SOC.
- **À relire** : en rejeu de fichier, un bloc de 64 Ko partage un horodatage, donc
  l'anti-répétition y est plus agressive qu'en direct ; une répétition non suivie
  d'une nouvelle alerte n'apparaît que dans le bilan du capteur.

## 2026-12-09 — Règle « émetteur inconnu » (CHG-001)

- **Fait** : `rules/unknown_emitter.py`, niveau 10, sans état. Distingue sysid inconnu et
  sysid connu avec compid inattendu (preuves : `known_sysid`, `emitter_name`, `allowed_compids`).
- **Vérifié** : aucun faux positif sur les 10 s enregistrées du labo ; un intrus mêlé au
  trafic réel donne une alerte, les répétitions sont comptées (`suppressed`).
- **À relire** : le sysid/compid est celui annoncé par la trame (usurpable) ; cette règle
  ne voit donc pas un intrus qui copie un identifiant autorisé (c'est le rôle de CHG-002).

## 2026-12-09 — Règle « identifiant dupliqué » (CHG-002)

- **Fait** : `rules/duplicate_id.py`, niveau 12. Par (sysid, compid) : écart
  `(seq - précédent) mod 256` ; 1..`max_gap` (10) = normal ou pertes, sinon incohérence ;
  alerte à `min_anomalies` (5) incohérences en `window_s` (10 s). Preuves : écarts et
  12 derniers `seq` (on voit les deux compteurs s'entremêler).
- **Choix** : pas la fréquence des HEARTBEAT (rafales normales au démarrage d'ArduPilot,
  journal de la phase 1). Vérifié au préalable sur l'enregistrement : 1241 écarts, tous = 1.
- **Vérifié** : pas de faux positif sur le labo ; pertes, passage 255→0 et redémarrage
  tolérés ; 4e émetteur au sysid 2 intercalé dans le trafic réel détecté. Un test mal
  construit (blocs en fait contigus) a été corrigé et doté d'une contre-épreuve.
- **À relire** : un même drone relié par deux liens routés ensemble (radio + compagnon)
  aurait deux compteurs et déclencherait la règle : hors périmètre du labo, à documenter
  pour un déploiement réel ; seuils à recaler sur du trafic radio réel (pertes plus fortes).

## 2026-12-09 — Règle « commande non signée » (CHG-003)

- **Fait** : `rules/unsigned_command.py`, niveau 8, anti-répétition par type de commande
  (un armement et un changement de mode donnent deux alertes). Preuves : cible
  (sysid, compid, nom), numéro et nom MAV_CMD, mode, numéro d'élément de mission.
- **Choix d'interprétation de « MISSION_* »** : seuls les messages qui modifient la mission
  (ITEM, ITEM_INT, COUNT, CLEAR_ALL, SET_CURRENT, WRITE_PARTIAL_LIST) ; ACK, REQUEST*,
  CURRENT et ITEM_REACHED sont de la télémétrie ou des échanges normaux. Liste configurable
  et validée contre le dialecte. Sens du message : rôle `ground_station` ajouté (facultatif)
  à la flotte, pour ignorer les MISSION_ITEM_INT qu'un drone renvoie lors d'un téléchargement.
- **Vérifié** : aucune alerte sur la télémétrie du labo (qui contient MISSION_CURRENT).
- **À relire** : une commande portant une **fausse** signature n'est pas signalée (le capteur
  n'a pas de clé) ; PARAM_SET n'est pas dans la liste par défaut (à discuter).

## 2026-12-09 — Règle « saut GPS » (CHG-004)

- **Fait** : `rules/gps_jump.py`, niveau 10. Distance de Haversine / temps écoulé entre deux
  GLOBAL_POSITION_INT du même émetteur ; seuils `max_speed_mps` (50), `min_distance_m` (20),
  `min_interval_s` (0,2), `max_interval_s` (30). Preuves : positions, distance, intervalle,
  source de temps, vitesse.
- **Choix** : horloge du véhicule (`time_boot_ms`) d'abord, heure de réception en secours
  (redémarrage, deux sources mêlées) ; plancher d'intervalle contre « bruit / temps quasi nul » ;
  (0, 0) ignoré (pas de fix) ; silence > 30 s = nouvelle référence sans alerte.
- **Vérifié** : vol normal à 15 m/s silencieux ; saut de 1 km en 0,25 s détecté ; pas de faux
  positif sur le labo.
- **À relire** : 50 m/s convient à des multirotors ; un avion rapide demande un seuil plus
  haut ; un leurre GPS lent et progressif (dérive) reste invisible pour cette règle.

## 2026-12-09 — Scénarios de labo (une anomalie par règle)

- **Fait** : `lab/scenarios/01..04-*.sh` (+ `lib.sh`, README) ; services `drone4` (SITL au
  SYSID 2) et `gcs` (MAVProxy) dans le profil Compose `scenarios` ; capteur du labo en
  `watch` avec `lab/fleet.yaml`, alertes dans le volume `chergui-alerts`. Les 4 scénarios
  déclenchent CHG-002, CHG-001, CHG-003, CHG-004 ; 30 s de trafic normal : 0 alerte.
- **Découverte majeure** : en client du routeur, le capteur ne voyait **aucune commande**
  (mavlink-router route les messages ciblés vers le seul lien du drone). D'où la source
  `capture:INTERFACE:PORTS` (socket `AF_PACKET` en réception seule, `ETH_P_ALL` pour voir le
  sortant) et `--dedup-window` (copies d'un même message diffusé). ADR-0005, TM-009.
- **Dépendance (labo seulement)** : MAVProxy 1.8.75 (GPLv3, outil officiel ArduPilot) dans
  l'image `gcs`, `--require-hashes --no-deps`, sans vtk/opencv/matplotlib. Pas dans `uv.lock` :
  le capteur n'en dépend pas. Scan supply-chain : 2 « .pth » signalés = Python système de
  l'hôte (setuptools, zope), faux positifs.
- **À relire** : capteur root **dans le conteneur** avec la seule capacité `NET_RAW` (Docker ne
  donne pas de capacités à un non-root) ; `param forceload` de MAVProxy pour le glitch GPS ;
  le scénario 2 produit aussi une CHG-003 (MAVProxy demande la position de départ au drone 1).

## 2026-12-09 — Wazuh single-node (tâche 9, vérification finale en attente)

- **Fait** : `wazuh/` (décodeur `chergui`, règles 100200-100204, README) ; profil Compose
  `wazuh` (manager, indexeur, tableau de bord 4.14.11 épinglés par digest, réseau `siem`
  séparé, tableau de bord seul publié sur 127.0.0.1:8443) ; `lab/wazuh/` (`ossec.conf`
  officiel + `localfile`, `init.sh`, `up.sh`, `check.sh`, README avec `vm.max_map_count` WSL2).
  ADR-0006, TM-010.
- **Vérifié** : dans un manager jetable (sans secrets), les 4 alertes réelles du labo
  traversent `localfile` → décodeur `chergui` → 100201-100204, niveaux 10/12/8/10 ; une règle
  inconnue tombe sur 100200 ; une ligne étrangère n'est pas décodée. `vm.max_map_count` =
  262144 dans la VM Docker.
- **Découvertes** : le décodeur `json` intégré l'emporte toujours sur un décodeur local pour
  une ligne JSON brute, d'où l'en-tête `out_format … chergui:` ; `hash.sh` exige
  `OPENSEARCH_JAVA_HOME` ; une règle « sœur » de garde (100299) ne se déclenchait jamais
  (premier enfant gagnant), remplacée par le filet 100200.
- **Bloqué (secret)** : lancer `init.sh` (génération des mots de passe) a été refusé par le
  mode auto ; non contourné. Les certificats du labo avaient déjà été créés par le premier
  appel (clé de l'autorité supprimée). **À faire par Amine** : `./lab/wazuh/up.sh`, puis
  `./lab/wazuh/check.sh` après un scénario, et vérifier le tableau de bord. Case non cochée.
- **À relire** : `init.sh` (aucun secret affiché ? génération des certificats), les DN dans
  `wazuh.indexer.yml`, le choix fichier plutôt que syslog réseau (ADR-0006).

## 2026-12-09 — Démo (`./lab/demo.sh`)

- **Fait** : `lab/demo.sh` démarre le labo s'il ne tourne pas, mesure une ligne de base
  (10 s, 0 alerte attendue), enchaîne les 4 scénarios (`--pause N` entre deux), puis lance
  `lab/wazuh/check.sh` si Wazuh tourne ; code de sortie ≠ 0 si une règle n'est pas détectée.
  Section « Démo » dans le README.
- **Vérifié** : démo complète en 2 min 18 s, 4/4 règles détectées, ligne de base à 0.
- **Choix** : `COMPOSE_IGNORE_ORPHANS` dans `lib.sh` (les services de profil ne sont pas des
  orphelins) ; `lab/down.sh` arrête tous les profils (`--profile '*'`).
- **À relire** : la partie Wazuh de la démo n'a pas pu être exécutée (Wazuh non lancé, voir
  tâche 9).

## 2026-12-09 — Validation de la phase 2 et ouverture de la phase 3

- Tâche 9 validée par Amine : démo 4/4, ligne de base à 0, 10 alertes dans Wazuh
  (100201 : 1, 100202 : 1, 100203 : 6, 100204 : 2). Le bruit de CHG-003 (6 alertes, dont des
  GET_HOME_POSITION) motive la première tâche de la phase 3.

## 2026-12-09 — A1 : bruit de CHG-003, criticité, CHG-005 « liaison sans signature »

- **Fait** : `criticality.py` (lecture / contrôle / critique, MAV_CMD inconnue = contrôle) ;
  `signing_expected` par émetteur ; CHG-003 limitée au contrôle et au critique, niveaux
  6/8 (10/12 si signature attendue), preuves `criticality`, `signing_expected`, `param_id` ;
  CHG-005 (posture, une alerte par liaison et par heure, niveau 4 ou 10) ; champ
  `rule.category` (`detection` / `posture`). ADR-0007, docs/alert-format.md.
- **Vérifié** : démo 4/4 ; GET_HOME_POSITION ne produit plus rien ; DO_SET_MODE sort en
  CHG-003 niveau 8 ; ligne de base à 0 détection (4 alertes de posture au démarrage : les
  3 drones + la station sol, attendu).
- **Choix** : la ligne de base compte les **détections** : une flotte non signée produit
  par nature des alertes de posture. Option `messages` de CHG-003 remplacée par
  `min_criticality` (aucune configuration existante ne l'utilisait).
- **À relire** : les tables de `criticality.py` (le classement de chaque commande est un
  jugement) ; le scénario 4 révèle maintenant un PARAM_SET critique non signé (c'est vrai).
  Wazuh : CHG-005 tombe pour l'instant sur la règle filet 100200 (mise à jour en tâche E).

## 2026-12-09 — A2 : durcissement du conteneur du capteur

- **Fait** : `privileges.py` et option `--drop-privileges UID:GID` (rappel `on_open` des
  sources : appelé après l'ouverture, avant le premier octet) ; Compose : `cap_drop ALL` +
  `NET_RAW, SETUID, SETGID`, `no-new-privileges`, lecture seule, `/tmp` tmpfs `noexec`,
  limites CPU 0,5 / mémoire 256 Mo / 32 processus. CLI refactorisée (options de source
  communes). TM-009 et ADR-0005 mis à jour.
- **Vérifié** : `/proc/1/status` du capteur : `Uid 1001`, `CapPrm/CapEff 0`, `NoNewPrivs 1` ;
  démo 4/4, ligne de base 0.
- **Débogage** : premier essai en échec (`Operation not permitted`) : `setgroups`/`setuid`
  exigent `CAP_SETGID`/`CAP_SETUID`, retirées par `cap_drop ALL`. Ajoutées (elles
  disparaissent au changement d'identité) ; l'erreur est maintenant une `PrivilegeError`
  claire au lieu de « source inaccessible ».
- **Choix** : pas de `setcap` + utilisateur non root : incompatible avec `no-new-privileges`
  (le noyau ignore alors les capacités de fichier).
- **À relire** : risque résiduel documenté : le descripteur de capture ouvert peut encore
  émettre ; seule une sonde sans chemin de retour l'exclut.

## 2026-12-09 — A3 : dédoublonnage et rejeu (CHG-006)

- **Fait** : la source `capture:` attache le chemin (IP:port source → destination) à chaque
  datagramme (`Datagram`, sous-classe de `bytes`) ; `Deduplicator.classify` distingue
  recopie **attendue** (chemin nouveau, émis depuis l'IP du relais ou de l'émetteur) et
  répétition **anormale** (chemin déjà vu, tiers, ou source sans chemin) ; compteurs dans le
  bilan ; répétitions anormales transmises aux seules règles `sees_repeats`. CHG-006
  `replay` : répétition anormale (10, 12 si signée) et horodatage de signature non croissant
  par flux (sysid, compid, link_id) (12). Avertissement si `capture:` sans `--dedup-window`.
  TM-011 (angles morts), docs/alert-format.md.
- **Vérifié** : labo réel, 15 s : 4 694 messages, 9 388 recopies attendues (exactement 2 par
  trame : routeur → 2 autres drones), 0 répétition anormale ; démo 4/4, ligne de base 0.
  Tests sur trames enregistrées : segment de l'enregistrement du labo réinséré 1 s plus tard
  (20/20 détectées, 0 sur l'original) ; `tests/data/signed_replay.bin` (fabriqué par
  `make_signed_replay.py`, clé factice) : rejeu détecté de bout en bout par `chergui watch`.
- **Débogage** : premier test d'éventail en échec : le routeur répond depuis un port par
  liaison (14551, 14552…) ; le relais est reconnu à son IP, pas à son couple IP:port.
- **Choix** : flux de signature = (sysid, compid, link_id), comme la spécification MAVLink
  (la consigne disait link_id/sysid ; le compid en plus évite de mêler deux composants).
- **À relire** : l'heuristique « attendue / anormale » suppose un routeur unique par segment ;
  angles morts dans TM-011 (rejeu non signé hors fenêtre).

## 2026-12-09 — B1 : cohérence interne d'un drone (CHG-007)

- **Fait** : `rules/internal_consistency.py` : position GPS ↔ estimée, vitesse GPS ↔ VFR_HUD,
  variation de l'écart altitude GPS ↔ baro (repli sur l'altitude estimée), divergence
  durable (5 s), une alerte par épisode et par contrôle ; `geo.py` (distance, décalage
  nord/est, altitude-pression) ; flux `MAV1_RAW_SENS` ajouté au labo (SCALED_PRESSURE).
  ADR-0008 (seuils justifiés), docs/alert-format.md.
- **Vérifié** : 60 s de trafic normal : 0 détection ; `SIM_GPS1_ALT_OFS = 60` sur drone1 :
  CHG-007 `altitude` (60 m, source baro) au bout de 5 s ; démo 4/4, ligne de base 0.
- **Choix** : comparaison de **variations** pour l'altitude (l'altitude-pression dépend de la
  météo), référence lente (600 s) figée pendant une divergence.
- **Erreur de mesure corrigée** : un premier « 76 détections » comptait tout le fichier
  d'alertes (démos précédentes), pas la fenêtre de 60 s.
- **À relire** : seuils (ADR-0008) ; le test sur l'enregistrement est faible (un seul bloc,
  donc une seule heure de réception) : la validation réelle est celle du labo.

## 2026-12-09 — B2 : consensus de flotte GNSS (CHG-008)

- **Fait** : `rules/fleet_gnss.py` : événements par drone (décalage GPS brusque → vecteur
  nord/est ; dégradation : satellites ou HDOP contre une référence propre au drone) ;
  alerte de **flotte** (sysid 0) si ≥ 2 drones ont, dans 10 s, des décalages de même
  direction et ampleur (leurrage) ou une dégradation simultanée (brouillage) ; drones
  touchés, drones restés cohérents, zone (centre et rayon). `Rule.alert(emitter=…)`.
- **Vérifié** : tests (même décalage sur 3 drones, directions ou ampleurs différentes, trop
  espacés, un seul drone, chute de satellites, hausse du HDOP) ; démo : le glitch d'un seul
  drone (scénario 4) ne produit pas de CHG-008 ; ligne de base 0.
- **Choix** : l'alerte sort dès que le seuil de 2 drones est atteint (les drones suivants ne
  relancent pas d'alerte pendant `repeat_s`, 60 s) : réactivité plutôt qu'exhaustivité.
  Référence par drone (médiane des mesures calmes) : un drone à 7 satellites n'est pas
  « dégradé » parce qu'un autre en a 14.
- **À relire** : seuils de direction (30°) et d'ampleur (× 1,5) ; un leurrage qui déplace
  chaque drone vers un **point** commun (et non d'un même vecteur) n'est pas reconnu.

## 2026-12-09 — B3 : scénarios CHG-006, CHG-007, CHG-008

- **Fait** : `05-rejeu-enregistre.sh` (CHG-006 **hors ligne** : le capteur analyse
  `tests/data/signed_replay.bin` dans un conteneur sans réseau, rien n'est réémis),
  `06-incoherence-drone.sh` (SIM_GPS1_ALT_OFS 60 sur drone2 : CHG-007, et vérifie l'absence
  de CHG-008), `07-leurrage-flotte.sh` (SIM_GPS1_GLTCH_X sur les 3 drones : CHG-008
  spoofing), `08-brouillage-flotte.sh` (SIM_GPS1_NUMSATS 4 sur les 3 : CHG-008 jamming) ;
  `set_param` et `expect_no_rule` dans `lib.sh` ; démo à 8 scénarios.
- **Vérifié** : démo complète en 3 min 39 s, 8/8, ligne de base 0.
- **Découverte** : premier essai des scénarios 7-8 : trois MAVProxy en parallèle sous la
  même identité 255/230 déclenchaient CHG-002 et CHG-006, à juste titre (identité
  dupliquée, HEARTBEAT identiques). Corrigé dans le scénario (un composant par instance,
  191-193, déclarés dans la flotte), pas dans le capteur.
- **À relire** : les composants 191-193 ajoutés à la station sol du labo.

## 2026-12-09 — C : audit de posture (`chergui audit`)

- **Fait** : `audit.py` (compteurs par liaison : MAVLink 1/2, part signée, link_id, commandes
  non signées envoyées et reçues par criticité, âge de clé déclaré ; note A-E ; rapports
  JSON et Markdown) ; sous-commande `chergui audit --duration N --format --output` ;
  clé de flotte `signing_key_rotated` (date validée) ; ADR-0009 (barème) ; README.
- **Vérifié** : 13 tests (dont la CLI sur l'enregistrement) ; audit en direct dans le
  conteneur du capteur (20 s, 3 liaisons, D faute de signature) ; démo 8/8.
- **Choix** : barème additif explicable ligne à ligne ; chaque rapport rappelle que le
  capteur n'a pas la clé (« signée » = bloc présent, pas valide). Le test de charte refusait
  `sys.stdout.write` : rapport écrit avec `print`, le test n'a pas été assoupli.
- **À relire** : poids du barème ; `--duration` est vérifié à chaque message reçu (une source
  muette bloque jusqu'au premier message). Le compteur « posture depuis le démarrage » de la
  démo compte en fait tout le fichier d'alertes (volume conservé entre redémarrages).

## 2026-12-09 — D : tableau de bord web en lecture seule

- **Fait** : `chergui dashboard` (paquet `chergui.dashboard`) : carte SVG des drones
  (projection locale, sans fond de carte), posture par liaison (réutilise l'audit),
  dernières alertes, indicateur de flotte (nominal / vigilance / alerte) ; boucle du
  capteur dans un fil d'exécution, état sous verrou, serveur `http.server`.
  ADR-0010, TM-012, README.
- **Dépendances** : **aucune**. FastAPI (≈ 10 paquets, dont pydantic-core compilé)
  écarté pour une route JSON et trois fichiers. `supply-chain-guard` passé : deux `.pth`
  du Python **système** signalés, faux positifs vérifiés (`dpkg -S`, `dpkg --verify`).
  Leaflet écarté : sans tuiles il ne sert à rien, et des tuiles en ligne révéleraient la
  zone de vol à un tiers.
- **Vérifié** : 40 tests (boucle locale seule, `Host` étranger → 421, méthodes d'écriture →
  405, liste fermée de fichiers, en-têtes sur les erreurs, page sans ressource externe ni
  `innerHTML`) ; essai en direct sur le labo (3 drones, POST 405, Host étranger 421) ;
  démo 8/8, ligne de base 0.
- **À relire (charte)** : exception **nommée** ajoutée à `tests/test_charte.py` : la
  réponse HTTP au navigateur (`self.wfile` dans `server.py`), seule écriture réseau du
  paquet ; un test vérifie que `server.py` n'importe ni les sources ni pymavlink. Pas
  d'authentification (utilisateurs locaux) ; pas de capture d'écran (pas de navigateur
  dans cette session) : emplacement prévu dans le README.

## 2026-12-09 — E1 : documentation et règles Wazuh de la v0.5

- **Fait** : README (tableau CHG-001 à 008, démo à 8 scénarios, architecture avec audit et
  tableau de bord, emplacements pour captures et GIF) ; règles Wazuh 100205-100228 pour
  CHG-005 à 008, et règles enfants par niveau pour CHG-003, 005 et 006 (Wazuh ne lit pas
  un niveau dans un champ) ; groupes `chergui_posture`, `chergui_gnss`,
  `chergui_signing_policy` ; TM-013 (GNSS, angles morts) et chemins de revue ;
  `wazuh/tests/` (14 alertes réelles, `run.sh` via `wazuh-logtest`) ;
  `lab/wazuh/reload-rules.sh`.
- **Vérifié** : 14/14 alertes sur la bonne règle Wazuh et au bon niveau ; démo 8/8, ligne de
  base 0, alertes présentes dans l'indexeur.
- **Débogage** : après modification, Wazuh appliquait encore les anciennes règles.
  Cause (lue dans `/etc/cont-init.d/0-wazuh-init`) : au redémarrage d'un conteneur
  existant, l'initialisation échoue sur une copie de `data_tmp` (supprimé au premier
  démarrage) et s'arrête avant de recopier `/wazuh-config-mount`. Correctif : recréer le
  conteneur (`reload-rules.sh`). Second piège : `wazuh-control status` sort en erreur sur
  un nœud seul (clusterd arrêté), ce qui masquait le `grep` sous `pipefail`.
- **À relire** : les libellés Wazuh ; `samples.txt` contient une alerte d'avant A1 (sans
  `rule.category`), gardée exprès pour la compatibilité.

## 2026-12-09 — Revue avant la v0.5 : CHG-008 et l'analyse de fichiers

- **Trouvé** (revue du diff de la phase 3) : CHG-008 mesurait le temps entre deux positions
  avec la seule heure de réception. En lecture de fichier, tous les messages ont la même
  heure : deux drones en formation (25 m/s, GPS à 1 Hz) auraient produit un faux
  « leurrage ». Prouvé par un test qui échouait.
- **Corrigé** : horloge du drone (`GPS_RAW_INT.time_usec`) d'abord, comme CHG-004 avec
  `time_boot_ms` ; heure de réception en repli. Scénarios 4 et 7 rejoués en direct.
- **Limite restante, notée** : en lecture de fichier, CHG-007 ne peut pas mesurer une
  durée (`hold_s`) et reste muet ; l'analyse hors ligne de CHG-007 demanderait
  l'horodatage des messages (format d'enregistrement à faire évoluer).

## 2026-12-09 — E2 : version 0.5.0

- **Fait** : `CHANGELOG.md` (Keep a Changelog : 0.0.1, 0.1.0, 0.5.0) ; version 0.5.0 dans
  `pyproject.toml`, `chergui/__init__.py` et `uv.lock` ; étiquette **locale** annotée
  `v0.5.0` sur `dev` (rien n'est poussé).
- **Choix** : 0.1.0 n'a jamais été étiquetée ; elle figure au journal des modifications
  pour l'historique, sans étiquette créée a posteriori.
- **À relire** : la version est écrite à deux endroits (`pyproject.toml` et
  `__init__.py`) ; `importlib.metadata.version("chergui")` éviterait le doublon.

## 2026-12-09 — E3 : brouillon d'article de blog

- **Fait** : `docs/blog/2026-12-chergui-v0.5.md` : le problème (MAVLink, signature rarement
  activée), l'approche passive et sa vérification, l'architecture (dédoublonnage,
  privilèges), les 8 règles, audit et tableau de bord, la démo, les limites, la suite.
- **Choix** : aucune commande, aucun paramètre ni aucune méthode utilisable contre un vrai
  drone ; les anomalies sont décrites par leur effet observable, et le simulateur est
  nommé comme seule source. Chiffres repris des mesures du journal.
- **À relire** : ton et longueur ; emplacements des visuels (capture, GIF) à remplir.

## 2026-12-09 — v0.5.1 : en-tête Host du tableau de bord

- **Fait** : l'en-tête `Host` doit être unique et valoir **exactement** `127.0.0.1:PORT`
  ou `localhost:PORT` (`[::1]:PORT` si l'écoute est en IPv6) ; sinon 421. Avant, les
  noms sans port et `[::1]` étaient acceptés partout. 16 cas de refus testés (autre port,
  sans port, majuscules, point final, `@`, `#`, en-tête absent ou doublé, HEAD).
- **Choix** : comparaison exacte, sans normalisation : rien à interpréter, donc rien à
  contourner. ADR-0010 : `http.server` n'est pas prévu pour la production (doc Python),
  la boucle locale est une condition de sécurité de ce choix ; TM-012 mis à jour.
- **À relire** : un tunnel SSH doit garder le même port des deux côtés (noté dans l'ADR).

## 2026-12-09 — v0.5.1 : CHG-007 sur l'horloge du drone

- **Fait** : `hold_s`, `max_age_s` et la référence d'altitude se mesurent sur
  `time_boot_ms` (`GLOBAL_POSITION_INT`, `SCALED_PRESSURE`) ; `GPS_RAW_INT` et `VFR_HUD`
  prennent la dernière heure du drone connue. CHG-007 fonctionne donc en analyse de
  fichier (avant : muette). `evidence.clock` dit l'horloge utilisée.
- **Choix** : une horloge par drone, choisie une fois (pas de mélange) ; repli sur l'heure
  de réception si `time_boot_ms = 0` ; recul > 1 s = redémarrage, état remis à zéro.
  `GPS_RAW_INT.time_usec` écarté : date UNIX ou temps depuis le démarrage selon l'autopilote.
- **Tests** : 7 nouveaux (fichier, rafales du routeur, redémarrage, repli, bout en bout
  avec des trames encodées lues par `watch`) ; 5 échouaient avec l'ancienne version.
- **À relire** : la limite « trames forgées avec une horloge en arrière » (ADR-0008).

## 2026-12-09 — v0.5.1 : version écrite à un seul endroit

- **Fait** : `chergui.__version__` est lue par `importlib.metadata.version("chergui")` ;
  seule `pyproject.toml` porte le numéro. Repli `0+inconnue` si le code tourne sans
  être installé (copie brute de `src/`). Test : la version vaut celle de `pyproject.toml`
  et n'est plus écrite dans `__init__.py`.
- **Choix** : pas de dépendance (`importlib.metadata` est dans la bibliothèque standard) ;
  `uv sync` et l'image Docker installent le projet, les métadonnées sont donc présentes.

## 2026-12-09 — v0.5.1 : exception pour .env.example

- **Fait** : le hook `protect-files.sh` laisse écrire un fichier nommé `.env.example` ou
  `*.env.example`, sauf sous `secrets/`, `.ssh/` ou un dossier `.env*` (13 cas testés,
  `tests/test_hooks.py`). Règle deny : `Read(!.env.example)` ajoutée juste après
  `Read(./.env.*)`. D'après la documentation de Claude Code, une règle allow ne peut pas
  faire d'exception à un deny ; seule une négation `!` placée **après** la règle le peut,
  et elle ne touche que les règles qui la précèdent (donc pas `secrets/**`).
- **Choix** : fichier **non créé**. Le capteur ne lit aucune variable d'environnement ;
  le seul fichier d'environnement, `lab/wazuh/secrets/wazuh.env`, est généré par
  `init.sh` avec les empreintes bcrypt qui vont avec. Un modèle à copier serait trompeur.
  Noms des variables documentés dans `lab/wazuh/README.md`.
- **À relire** : la négation `Read(!.env.example)` (syntaxe vérifiable avec `/permissions`).

## 2026-12-09 — v0.5.1 : CHG-008 regroupe tous les drones touchés

- **Constat** (démo) : scénario 7, alerte « 2 drones touchés (drone1, drone3) » alors que
  les 3 étaient décalés ; scénario 8, drone 2 absent. Cause : l'alerte partait dès
  `min_drones` (2) concordants ; le 3e, touché 1 à 3 s plus tard (les trois MAVProxy du
  banc ne sont pas synchronisés), tombait ensuite dans `repeat_s`. Le test existant
  validait même ce défaut (« 3 arrive après l'alerte »).
- **Corrigé** : un consensus ouvre un **épisode** ; l'alerte part après `gather_s` (5 s,
  < `window_s`) ou aussitôt si toute la flotte déclarée est touchée, avec tous les drones
  concordants. Délai mesuré sur `time_usec` de chaque drone (fonctionne aussi sur fichier).
- **Tests** : 4 nouveaux, 2 corrigés ; 5 échouent avec l'ancienne version.
- **À relire** : une alerte partielle (2 drones sur 3) arrive désormais 5 s plus tard.
- **Vérifié dans le labo** : démo complète, scénarios 7 et 8 : « 3 drones touchés ensemble
  (drone1, drone2, drone3) ».

## 2026-12-09 — v0.5.1 : sources de l'article de blog

- **Fait** : section « Sources » (documentation MAVLink : introduction, sérialisation,
  MAVLink 2, signature ; documentation ArduPilot sur la signature), renvois [1] à [5] sur
  chaque affirmation sur le protocole ; le reste est présenté comme observation du labo.
- **Reformulé, faute de source** : « la signature est rarement activée » et « désactivée
  par défaut » deviennent « facultative selon la spécification » [4], « activée par
  l'exploitant depuis la station sol » [5] et « aucune liaison signée dans le labo, où
  aucune clé n'a été installée ». « La plupart des drones civils parlent MAVLink » devient
  « ArduPilot et PX4 parlent MAVLink » [1].
- **Écarté** : l'article de Kwon et al. (IEEE Access, 2018) n'a pas pu être vérifié
  (page IEEE inaccessible) ; il n'est pas cité.
- **À relire** : l'article fait maintenant environ 1 600 mots, sources comprises.

## 2026-12-09 — v0.5.1 : faux rejeu après un tour de `seq` (trouvé pendant la mesure)

- **Constat** (démo, scénario 4) : CHG-006 « trame SIMSTATE de sysid 1 reçue à nouveau à
  l'identique 1,76 s plus tard ». Débit normal mesuré : 41 trames/s par drone, `seq` (un
  octet) fait le tour en 6,2 s. Quand MAVProxy se connecte, il relève les débits : le tour
  passe sous la fenêtre de dédoublonnage (2 s), et un drone immobile renvoie une trame
  identique octet pour octet. Faux positif du capteur.
- **Corrigé** : `Deduplicator` compte les trames distinctes par émetteur ; si l'émetteur en
  a produit au moins 255 autres depuis la première apparition, c'est une nouvelle émission.
  3 tests (dont un qui échouait avant) ; angle mort ajouté à TM-011 (rejeu non signé
  différé de 255 trames).
- **Autre constat, non corrigé** : au scénario 1, CHG-006 sur les AHRS des drones 1 et 3.
  Diagnostic par une sonde temporaire qui affichait les chemins : le routeur envoie deux
  fois la même trame sur le même chemin (routeur → drone4) quand deux extrémités partagent
  le sysid 2. La répétition est réelle sur le réseau, conséquence de l'identifiant
  dupliqué ; la cause exacte dans mavlink-router n'est pas établie. La démo l'annonce.

## 2026-12-09 — v0.5.1 : le compteur CHG-005 « 54 alertes depuis le démarrage »

- **Explication** : la démo comptait toutes les CHG-005 du **fichier** d'alertes. Ce
  fichier est un volume Docker (`chergui-alerts`) conservé d'un redémarrage du capteur à
  l'autre ; or le capteur a été redémarré une dizaine de fois dans la journée (`up.sh`
  reconstruit l'image). À chaque démarrage, chaque liaison (3 drones + jusqu'à 5
  identités de station sol du banc) reçoit sa première alerte de posture.
- **Vérifié** : depuis le dernier démarrage (22:03:52), exactement une CHG-005 par liaison
  (7 liaisons, 7 alertes). Historique complet : 11 par drone, 5 à 10 par station sol, une
  par démarrage. Nouveau test : 2 liaisons entrelacées pendant 2 h, exactement 2 alertes
  chacune. La limite est en mémoire : elle vaut « une fois par heure **et par processus** » ;
  c'est voulu (un redémarrage du capteur refait l'état des lieux) et désormais écrit.
- **Démo** : le libellé trompeur est remplacé ; le bilan ne compte que les CHG-005 de la
  démo en cours (7 sur la démo complète, après un redémarrage du capteur).

## 2026-12-09 — v0.5.1 : volume d'alertes, `check.sh --since`, bilan de la démo

Trois cases de la feuille de route touchent les mêmes fichiers (`lab/demo.sh`,
`lab/wazuh/check.sh`, `lab/scenarios/lib.sh`) : un seul commit.

- **Mesure** (démo complète du 2026-12-09 à 22:25 UTC, après redémarrage du capteur) :
  36 alertes : CHG-003 13 (dont 12 du banc de test), CHG-005 7, CHG-007 5, CHG-004 4,
  CHG-006 3, CHG-008 2, CHG-001 1, CHG-002 1. Maximum pour une règle dans un scénario :
  6 (CHG-003 du banc, scénario 7 : 2 réglages × 3 drones). Aucune règle au-delà de 20 :
  **pas d'agrégation à corriger** ; objectif < 40 tenu. Les « 416 alertes » affichées
  par Wazuh étaient le cumul de toutes les démos depuis l'installation.
- **`check.sh --since AAAA-MM-JJTHH:MM:SSZ`** : filtre `range` sur `timestamp` dans
  l'indexeur ; répartition par règle Chergui (`data.rule.id`) et par règle Wazuh. Le
  format est contrôlé par une expression régulière avant d'entrer dans la requête JSON.
- **`demo.sh`** : note l'heure et la ligne de départ, découpe le fichier d'alertes par
  scénario, affiche le bilan par scénario et par règle, échoue si une règle dépasse 20
  alertes dans un scénario ou si le total atteint 40. Côté Wazuh, n'affiche que les
  alertes de la démo (`check.sh --since`).
- **CHG-003 du banc de test** : la démo l'annonce au départ ; une CHG-003 sur `PARAM_SET`
  d'un paramètre `SIM_*` est marquée « (banc de test, attendu) » et comptée à part.
- **À relire** : le filtre « banc de test » repose sur le préfixe `SIM_` ; un vrai
  `PARAM_SET` non signé d'un paramètre de vol reste compté normalement.

## 2026-12-09 — v0.5.1 : CI GitHub

- **Constat** : impossible de lire l'état des exécutions GitHub d'ici (dépôt privé, `gh`
  absent, API publique : 404). Le flux CI a donc été **rejoué à l'identique** dans un
  clone neuf (fichiers non suivis absents, comme sur GitHub) : `uv sync --frozen`,
  `uv run --frozen pytest` (404 tests passent), `pre-commit run --all-files
  --show-diff-on-failure` (code de sortie 0). Rien à corriger localement.
- **À relire** : vérifier l'onglet Actions après le push ; une différence propre à GitHub
  (réseau pour pip-audit, `jq` absent : les tests du hook sont alors sautés) reste possible.

## 2026-12-09 — v0.5.1 : version

- **Fait** : 0.5.1 dans `pyproject.toml` (seule source), `uv.lock`, `CHANGELOG.md` ;
  étiquette locale annotée `v0.5.1`. Rien n'est poussé.

## 2026-12-10 — v0.5.1 : démo rejouée sur le code final

- **Défaut corrigé** : le bilan de la démo s'arrêtait en silence (code 255). `head` fermait
  le tube trop tôt, `docker compose exec` sortait en erreur et `pipefail` + `set -e`
  arrêtaient le script ; la démo précédente était passée par chance (tampons). Nouvelle
  fonction `alerts_between` : la découpe se fait dans le conteneur (`sed -n`).
- **Résultat** (00:32 UTC) : 8 scénarios sur 8, ligne de base à 0, 32 alertes (12 du banc
  de test), au plus 6 pour une règle dans un scénario ; CHG-008 cite les 3 drones aux
  scénarios 7 et 8 ; plus de faux rejeu SIMSTATE au scénario 4.
- **Point ouvert** : CHG-006 « à l'identique 0,00 s plus tard », même chemin, quand des
  liaisons s'ouvrent ou se ferment au routeur (scénario 1 ; HEARTBEAT des stations sol
  255/191 à 193 à la fin du scénario 8 ; MEMINFO et AHRS2 des drones juste après). Cause non
  établie : double envoi de mavlink-router ou double capture sur l'interface `any`. Piste :
  capturer sur `eth0` seulement et comparer. Le bilan les compte (6 sur 32) ; la démo
  l'annonce.

## 2026-12-10 — v0.5.2 : up.sh vérifie les sysid 1, 2 et 3

- **Constat** : `check_heartbeats.py --expect 3` comptait des émetteurs distincts ; un
  relevé « sysid 1, 3, 255 » (deux drones et la station sol) passait pour « Labo OK »
  alors que le drone 2 n'avait pas démarré.
- **Corrigé** : `--sysids 1,2,3` (liste précise, `--expect` retiré) ; chacun doit avoir
  envoyé au moins deux HEARTBEAT, sinon échec qui nomme le sysid manquant. 10 tests
  (`tests/test_check_heartbeats.py`), dont le relevé réel. Vérifié sur le labo : OK avec
  1,2,3 ; échec en nommant 4 avec 1,2,3,4.

## 2026-12-10 — v0.5.2 : lab/wazuh/down.sh

- **Fait** : `down.sh` arrête les trois services Wazuh seulement (`compose rm --stop`),
  le labo continue. `--reset` supprime en plus leurs volumes ; `--dry-run` montre sans agir.
- **Choix** : la liste des volumes est **calculée** depuis `compose config` (volumes des
  services Wazuh moins ceux qu'un autre service utilise) : `chergui-alerts`, partagé avec
  le capteur, n'est jamais supprimé, et un volume ajouté plus tard sera pris en compte.
  Certificats et mots de passe conservés : `up.sh` repart avec les mêmes.
- **Vérifié** : `--reset --dry-run` (8 volumes, sans `chergui-alerts`) ; arrêt réel sans
  `--reset` puis `up.sh` : Wazuh prêt, labo resté en route. `--reset` lui-même **non
  exécuté** : il aurait effacé l'historique du labo d'Amine.

## 2026-12-10 — v0.5.2 : délais maximum dans la démo

- **Fait** : `lib.sh` borne chaque commande Docker du banc (`bounded`, 30 à 60 s) et chaque
  attente d'alerte (`wait_for_rule` plafonné à `MAX_WAIT_S` = 60 s) ; `run_scenario` borne
  chaque scénario (240 s) et nomme celui qui échoue ou dépasse
  (« ✘ Scénario 04-glitch-gps : délai maximal dépassé (240 s), arrêté »). Les messages
  « non détectée » nomment aussi le scénario.
- **Choix** : `trap 'exit 143' TERM` pour que le nettoyage du scénario (remise à zéro des
  paramètres du simulateur) ait lieu même après un dépassement ; SIGKILL n'arrive
  qu'après une marge de 2 × `MAX_WAIT_S` + 15 s, car bash ne traite SIGTERM qu'une fois la
  commande en cours terminée.
- **Tests** : `tests/test_lab_scripts.py` (5 cas, sans le labo : plafond de l'attente,
  scénario bloqué arrêté et nettoyé, échec nommé). Le blocage du scénario 4 (drone 2 pas
  démarré) est aussi prévenu en amont par `up.sh`, qui exige maintenant le sysid 2.
- Commité avec `demo.sh`, qui appelle `run_scenario` (le bilan Wazuh y figure aussi).

## 2026-12-10 — v0.5.2 : check.sh stabilisé et comparé au capteur ; leurrage perdu par Wazuh

- **Fait** : `check.sh` relit l'indexeur toutes les 5 s jusqu'à deux lectures identiques
  (60 s au plus), et `--expect N` compare au total écrit par le capteur : tout écart fait
  échouer la démo. La démo affiche le bilan du capteur d'abord, puis Wazuh avec `--expect`.
- **Cause réelle de l'écart 32/31** (systematic-debugging) : ce n'était pas un délai. Le
  manager générait bien l'alerte 100218 (visible dans `/var/ossec/logs/alerts/alerts.json`)
  mais Filebeat l'envoyait en vain : « mapper [data.evidence.drones.shift_m] cannot be
  changed from type [float] to [long] ». Le décodeur JSON de Wazuh réécrit `1112.0` en
  `1112` ; avec `1111.9` pour un autre drone du même tableau, l'indexeur rejette **tout le
  document**. C'était le **leurrage du scénario 7**, perdu à chaque démo depuis que
  CHG-008 cite les 3 drones (v0.5.1), et non la dernière alerte.
- **Corrigé à la source** : entiers seulement dans le tableau `drones` (`shift_m` au mètre ;
  `hdop` remplacé par `eph`, HDOP × 100, unité de `GPS_RAW_INT.eph`). Test générique : aucun
  nombre décimal dans un tableau d'objets (échouait avant). `docs/alert-format.md` (note
  sur les types) et `wazuh/tests/samples.txt` mis à jour ; 14/14 avec `wazuh-logtest`.
- **Second écart, de mesure** (Wazuh 35, capteur 34) : la démo prenait son heure de départ
  à la seconde et Wazuh filtrait sur l'heure de **traitement** par le manager. Désormais,
  une seule horloge, celle du capteur : `--since` filtre `data.timestamp` (indexé en date),
  la démo prend sa ligne de départ puis son heure à la milliseconde, et son bilan filtre
  sur le même horodatage.
- **Vérifié** : démo complète, « ✔ identique au bilan du capteur (28) », 100218 présent.
- **Point ouvert** : des alertes écrites pendant un arrêt du manager semblent ne pas être
  reprises (CHG-005 : 7 écrites, 4 indexées autour d'un redémarrage de Wazuh à 00:41).
  Non investigué ; `check.sh --expect` le signalerait désormais.

## 2026-12-10 — v0.5.2 : version

- 0.5.2 dans `pyproject.toml` et `uv.lock`, `CHANGELOG.md` (changement du format de
  `evidence.drones` signalé) ; étiquette locale annotée `v0.5.2`. Rien n'est poussé.

## 2026-12-10 — v0.6 : CHG-009 « liaison perdue »

- **Fait** : alerte de perte (niveau 8) quand un drone déclaré n'a envoyé aucun HEARTBEAT
  depuis `timeout_s` (10 s), puis alerte de retour (niveau 3) avec la durée du silence.
  Un drone jamais entendu n'est signalé qu'après `startup_grace_s` (60 s).
- **Fondation** : une absence ne produit aucun message, donc aucun appel aux règles.
  Les sources réseau (UDP, TCP, capture) rendent désormais un bloc vide après 1 s sans
  trafic ; `iter_messages` le traduit en signal d'inactivité, et le moteur donne l'heure
  aux règles (`RuleEngine.tick`, au plus une fois par seconde ; `Rule.tick`, vide par
  défaut). Effet de bord utile : `chergui audit --duration` ne reste plus bloqué sur
  une source muette.
- **Choix** : 10 s = dix HEARTBEAT manqués à 1 Hz (fréquence du labo), marge contre un
  à-coup du routeur ; configurable. Délai de grâce au démarrage : au lancement du labo,
  le capteur démarre avant que les simulateurs n'émettent.
- **Tests** : 11 (perte unique, retour, nouvel épisode, jamais entendu, démarrage lent,
  station sol ignorée, options, inactivité de bout en bout par `watch`, tick limité).
- **À relire** : muette en analyse de fichier (pas d'horloge de capture) ; la règle
  Wazuh et le scénario de démo viennent avec la tâche « Wazuh, démo ».

## 2026-12-10 — v0.6 : CHG-010 « qualité de liaison dégradée »

- **Fait** : règle sur `RADIO_STATUS` : marge de fondu de l'extrémité la plus faible
  (< 10 dB) et taux d'erreurs de réception (> 30/min sur 30 s), durables 10 s ; une
  alerte par épisode et par contrôle, niveau 6. ADR-0011.
- **Sources** : définition MAVLink du message (unités propres à l'appareil, 255 = inconnu,
  compteur depuis le démarrage) ; documentation ArduPilot SiK (marge = (rssi − noise) / 2
  en dB, 6 dB par doublement de portée). **Aucun seuil recommandé n'existe** dans ces
  sources : 10 dB et 30/min sont des choix argumentés dans l'ADR, à étalonner en vol.
- **Tests** : 11, sur des trames fabriquées en mémoire (le simulateur n'a pas de radio ;
  rien n'est émis sur le réseau du labo) : marge, extrémité la plus faible, fondu bref,
  rafale d'erreurs, erreurs isolées, redémarrage de la radio, tour du compteur 16 bits,
  valeurs inconnues, options.
- **À relire** : l'identité de la radio (sysid/compid) que SiK utilise n'a pas pu être
  confirmée par une source (README SiK introuvable) ; la règle ne la suppose pas.

## 2026-12-10 — v0.6 : stockage et renvoi des alertes vers le SIEM

- **Fait** : relais `chergui forward` (service `relais`) : lit le fichier d'alertes du
  capteur (le stockage sur disque) et le transmet à Wazuh en syslog TCP ; position
  avancée seulement après l'acquittement TCP de chaque ligne (`TIOCOUTQ`), renvoi dans
  l'ordre, sans doublon ; retard maximal configurable (10 Mio), pertes comptées et
  signalées (CHG-000). Wazuh ne lit plus le fichier (bloc `localfile` retiré, volume
  démonté) : un seul chemin, pas de doublon. ADR-0012 ; ADR-0006 complétée.
- **Choix** : processus séparé, seul sur le réseau `siem` (sous-réseau fixe
  172.29.0.0/24, `allowed-ips` = l'adresse du relais) ; le capteur reste sur le réseau
  des drones. Exception d'écriture nommée dans `tests/test_charte.py`, avec un test
  qui vérifie que le relais n'importe ni chergui ni pymavlink. Aucune dépendance ajoutée.
- **Tests** : 12 avec un faux SIEM TCP local (ordre, reprise après redémarrage, SIEM
  injoignable puis revenu, boucle de nouvel essai, ligne incomplète, premier démarrage,
  taille maximale, troncature, rotation, fermeture brutale). Labo : démo complète avec
  Wazuh arrêté 79 s au milieu (scénarios 2 à 4) puis relancé : 32 alertes dans Wazuh =
  32 au bilan du capteur, même répartition par règle. Scénario 9 (réseau du relais
  coupé pendant une détection) : **doublon au premier essai** ; cause : après
  l'abandon d'une connexion non acquittée, `close()` laissait le noyau retransmettre
  la ligne sur l'ancienne connexion. Corrigé par une fermeture brutale (`SO_LINGER` 0,
  test d'abord) ; deux passages ensuite, 1 = 1, chemin « acquittement incomplet » emprunté.
- `check.sh --expect` attend désormais tant que le compte est sous la valeur attendue
  (60 s au plus) : le relais renvoie au prochain essai, jusqu'à 30 s après le retour.
- **Modèle de menaces** : TM-014 (liaison d'alertes coupée, écoutée ou injectée) ; le
  syslog n'est **pas chiffré** : acceptable dans le labo, TLS en déploiement réel.
- **À relire** : « sans doublon » vaut pour les lignes acquittées (fenêtre de quelques
  ms entre acquittement et écriture de l'état) ; acquitté par TCP ≠ traité par Wazuh.

## 2026-12-10 — v0.6 : signe de vie du capteur et veille Wazuh

- **Fait** : `chergui watch --heartbeat N` (60 s par défaut, 30 dans le labo) écrit un
  CHG-000 « signe de vie » (catégorie `health`, niveau 3) au démarrage puis toutes les
  N secondes, même sans trafic (horloge de la v0.6), avec un petit bilan ; pas en
  analyse de fichier. Wazuh : 100290 (signe de vie), 100291 (alertes abandonnées par
  le relais), **100295** (niveau 12) quand aucun signe de vie depuis 90 s.
- **Choix** : l'absence se constate côté SIEM (le capteur ne peut pas signaler sa
  propre disparition) : le manager lance `chergui-veille.sh` toutes les 30 s
  (localfile `command`), qui lit l'âge du dernier 100290 dans son journal d'alertes.
  Couvre capteur arrêté, bloqué, relais ou réseau coupé. `ignore="120"` : une alerte
  toutes les 2 min au plus tant que dure le silence. Signes de vie écartés des bilans
  (`alerts_since`, `alerts_between`, `check.sh`). Outil `lab/wazuh/wait-rule.sh`.
- **Débogage** : premier essai du scénario 10 sans alerte : le script disait bien
  « silence », mais en `full_command` Wazuh présente la sortie après un saut de ligne,
  et la règle ne la reconnaissait pas. Corrigé par `command` (une ligne = un
  événement) ; ensuite, absence signalée 118 s après l'arrêt, signe de vie revenu.
- **Tests** : 4 unitaires (intervalle sans trafic, bilan, désactivé, pas en fichier),
  `wazuh/tests/run.sh` 17/17 dont la veille (« silence » → 100295, « ok » → rien).
- **À relire** : la veille lit le journal d'alertes du jour (tourné à minuit) : sans
  signe de vie dedans, elle compte depuis le démarrage du collecteur ou minuit.

## 2026-12-10 — v0.6 : CHG-011 « incohérence Remote ID »

- **Fait** : compare la position de `OPEN_DRONE_ID_LOCATION` à la télémétrie
  (`GLOBAL_POSITION_INT`) du même sysid ; tolérance max(30 m, 2 × précision annoncée)
  + vitesse × écart de réception ; écart durable 3 s ; une alerte par épisode, niveau 10.
- **SITL et opendroneid** : le binaire du labo (Copter-4.7.3) **intègre** OpenDroneID
  (`DID_ENABLE`, `DID_MAVPORT` existent, à 0 / −1). Trois approches pour l'activer :
  (1) réglage par MAVProxy puis redémarrage du conteneur : perdu (EEPROM simulée non
  gardée, système de fichiers éphémère) ; (2) réglage puis `reboot` MAVLink : le SITL
  échoue (« REBOOT FAILED »), drone remis en état ; (3) `DID_ENABLE 1`, `DID_MAVPORT 0`
  dans `lab/sitl/lab.parm` : **fonctionne**, ~1 message LOCATION par seconde et par
  drone, à la même position que la télémétrie.
- **Tests** : le labo sert de ligne de base (3 drones, aucune CHG-011, 0 alerte en
  60 s) ; la détection se teste sur 7 cas de trames **fabriquées en mémoire** (écart
  de 500 m, précision annoncée, vitesse, position inconnue, télémétrie périmée, module
  Remote ID séparé compid 236). Pas d'émission d'un faux Remote ID sur le réseau du
  labo (charte) ; le SITL n'offre pas de moyen légitime de décaler sa seule position
  Remote ID (les deux viennent de la même estimation).
- **À relire** : le SITL publie « ODID: lost transmitter » (aucun module Remote ID
  réel) ; seul le Remote ID transporté par MAVLink est vu, pas la diffusion radio.

## 2026-12-10 — v0.6 : modèle de menaces, README, démo et Wazuh

- **Modèle de menaces** : scénarios d'abus 9 à 11 ; TM-014 précise le brouillage de la
  liaison d'alertes ; TM-015 usurpation de Remote ID (angle mort : diffusion radio non
  vue) ; TM-016 brouillage de la liaison des drones (l'alerte décrit l'état, pas la
  cause) ; chemins de revue pour le relais, la veille et les nouvelles règles.
- **Wazuh** : 100209 / 100219 (CHG-009 perte / retour), 100210 (CHG-010), 100211
  (CHG-011) ; `wazuh/tests/run.sh` 21/21.
- **Démo** : tous les scénarios numérotés (`[0-9]*.sh`) ; scénario 11 (drone 3 arrêté :
  CHG-009 perte puis retour, vérifié dans le labo) ; 9 et 10 demandent Wazuh. Plafond
  de la démo relevé de 40 à 50 alertes : 3 scénarios de plus, dont la relance du
  capteur (une CHG-005 de posture par liaison, comme à tout démarrage).
- **README** : état v0.6, 11 règles + CHG-000, scénarios 9 à 11, architecture avec relais.

## 2026-12-10 — v0.6 : revue du relais (deux défauts corrigés)

- **Revue de code** du diff v0.6 (étape code-reviewer). Deux défauts confirmés dans
  `chergui forward`, sur des chemins d'erreur que les démos n'empruntent pas :
  1. l'abandon du retard au-delà de la taille maximale lisait **d'un coup** toute la
     partie abandonnée : après une longue coupure et une rafale, des centaines de Mio
     dans un conteneur limité à 128 Mio → relais tué, relancé, tué… plus d'alertes ;
  2. une ligne de plus de 64 Kio levait une erreur non rattrapée → relais arrêté à
     chaque relance, toutes les alertes bloquées.
- **Corrigé** (tests d'abord, qui échouaient) : parcours par morceaux de 1 Mio,
  lecture ligne à ligne ; une ligne de plus de 1 Mio est abandonnée, comptée et
  signalée (CHG-000) comme le retard. 2 tests de plus (15 pour le relais).
- **Relu sans défaut retenu** : horloge sans trafic (sources, `tick`), CHG-009 à 011,
  signe de vie, scripts de scénarios. Point connu : en analyse d'un très gros fichier
  (> 60 s de lecture), CHG-009 mesure l'heure de lecture, pas celle de capture.

## 2026-12-10 — v0.6.0 : validation

- Deux démos complètes enchaînées sur l'image 0.6.0 (13:32 et 13:39 UTC) : 11 scénarios
  réussis chacune, ligne de base à 0, 40 alertes au bilan du capteur = 40 dans Wazuh
  (même répartition par règle), dont 12 du banc de test et 7 de posture. Scénario 9 :
  1 = 1 après la coupure ; scénario 10 : absence signalée (100295) puis signe de vie de
  retour ; scénario 11 : perte puis retour de la liaison. Deux démos de répétition avant
  les derniers correctifs du relais : mêmes résultats.
- 481 tests, pre-commit, `wazuh/tests/run.sh` 21/21. Tag local v0.6.0, rien de poussé.

## 2026-12-26 — v0.6.1 : angles morts

- Revue du code de la v0.6.0 : cinq défauts reproduits en mémoire, corrigés, testés
  (ADR-0013, TM-017). `tests/test_blind_spots.py` les reproduit sur la v0.6.0.
- Piste pour les CHG-006 « 0,00 s » inexpliquées : une amorce tronquée suffit à les
  produire dans la v0.6.0. **Non confirmée dans le labo** (voir ci-dessous).

## 2026-12-27 — v0.6.1 : validation sur un VPS neuf (Ubuntu 24.04, 6 vCPU, 12 Go)

- **Relecture du correctif**, trois défauts, chacun avec un test qui échouait d'abord :
  un 0xFD ou 0xFE dans une signature faisait sortir la trame après sa recopie (fausse
  CHG-006) ; un message hors dialecte seul dans son datagramme était perdu (régression) ;
  en diffusion, un faux bloc de signature faisait taire CHG-003 si un seul véhicule signait.
- **Installation**, deux étapes échouaient ici, corrigées :
  - `up.sh` : aucun HEARTBEAT en TCP. mavlink-router passe à `sendto` une adresse IPv6
    tronquée ; AppArmor la refuse (EINVAL), prouvé en comparant avec et sans son profil.
    Patch d'une fonction à la construction, confinement inchangé ;
  - Wazuh : clés en 0600 illisibles par l'uid 1000 des conteneurs (uid 1001 ici) ;
    `init.sh` ajuste le propriétaire, sans `sudo`.
- **Paquets perdus** (défaut antérieur) : pendant le scénario 7, le noyau comptait 1 350
  paquets perdus sur 103 347 (1,3 %, quatre sondes en parallèle). D'où des trous de `seq`
  et de fausses CHG-002 et CHG-006 (≈ 2 s). Tampon agrandi et 1 CPU au lieu de 0,5 :
  198 sur 100 322 (0,2 %, une sonde). Il en reste, et le capteur ne le signale pas.
- **Démos**, dans l'ordre (ligne de base à 0 et compte Wazuh identique à chaque fois) :

  | Capteur | Alertes | Résultat |
  |---|---|---|
  | v0.6.1 avant le correctif de capture | 55, puis 54 | échec : plafond de 50 dépassé |
  | v0.6.0, même VPS | 39 | réussie |
  | v0.6.1 finale, deux démos enchaînées | 38, puis 41 | réussies |

- **Écart avec les 40 de la v0.6.0** : il vient du banc, pas du correctif. La même capture
  (437 661 paquets) rejouée hors ligne donne 39 alertes identiques par règle dans les deux
  versions. L'aller-retour d'un réglage dure 14 à 18 s, à cheval sur l'anti-répétition de
  15 s : au-delà, le retour compte à part (CHG-003 du banc, CHG-004, CHG-007). En alternant
  les versions sur le scénario 7, chacune donne tantôt 6, tantôt 9 CHG-003. Finale : 38 =
  41 − 3 CHG-005 déjà émises par un scénario 7 lancé juste avant (une par heure).
- **CHG-006 à 0,00 s** : aucune, ni en v0.6.1 ni en v0.6.0 sur ce VPS. On ne peut donc pas
  dire que le correctif les supprime. Il en reste une par démo, au scénario 1 (0,13 et
  0,98 s) : deux drones sous le même sysid émettent la même trame ; c'est justifié.
- **Temps** : images du labo 7 min 42 s (compilation d'ArduPilot), images Wazuh 2 min 09 s,
  Wazuh prêt en 55 s, labo prêt en 19 s, une démo ≈ 7 min 40 s.
- **Mémoire** : 3,0 Go utilisés au total avec labo et Wazuh (0,6 Go au départ) ; indexeur
  1,5 Go, manager 525 Mo, tableau de bord 173 Mo, relais 33 Mo, capteur 28 Mo.
- 504 tests, ruff, pre-commit, `wazuh/tests/run.sh` 21/21. Ports publiés sur 127.0.0.1
  seulement (5760, 8443). Tag local v0.6.1, rien de poussé.
- **À décider** : le plafond de 50 alertes peut être dépassé selon la cadence du banc
  (espacer ses réglages, ou relever le plafond) ; signaler les paquets perdus dans le
  signe de vie, et vider la socket dans un fil dédié.

## 2026-12-27 — v0.7 : mesurer (branche feat/0.7-benchmark)

- **Paquets perdus** : lus chaque seconde (`PACKET_STATISTICS`, remis à zéro par le noyau à
  chaque lecture), total dans le signe de vie. CHG-000 si trois périodes de 10 s de suite en
  perdent : une rafale isolée est normale, une perte qui dure dégrade la détection. Une
  alerte par épisode, au plus une toutes les 5 min. Wazuh : 100292.
- **Démo stable** : réglages du banc espacés d'au moins 25 s, même d'un scénario à l'autre,
  et un seul `PARAM_SET` en diffusion pour la flotte. Sans la diffusion, l'espacement seul
  aurait dépassé 50. Anti-répétition (15 s) et plafond (50) inchangés. Rodage : 43 ;
  deux démos finales enchaînées : 42 puis 43, compte Wazuh identique.
- **CHG-009 hors ligne** : `.pcap` et `.tlog` lus à l'heure de capture (ADR-0014). Un
  fichier brut n'a pas d'heure : la règle y reste muette, au lieu de mesurer la lecture.
- **Jeux publics** (docs/datasets.md) : deux utilisés, quatre sous licence claire mais sans
  trames, sept écartés (licence absente, compte obligatoire ou jeu non publié).
- **Convertisseurs** : ce que MAVHoney n'enregistre pas (sysid, séquence, signature) est
  supposé, donc seule CHG-003 y est évaluée. Les trames Bluetooth au CRC faux sont écartées :
  elles donnaient des positions impossibles, à 100 km.
- **`chergui bench`** (ADR-0015) : mesures par événement. Défaut trouvé en l'utilisant : une
  alerte validait deux événements voisins et cachait un manque de CHG-008. Corrigé, test
  d'abord ; le rappel de CHG-008 est passé de 0,75 à 0,50.
- **Résultats** (docs/benchmark.md) : aucun seuil touché. Mauvais : CHG-011 contournable en
  annonçant une précision très mauvaise, 7 fausses alertes si le Remote ID a 2 à 3 s de
  retard ; CHG-008 muette 60 s après une alerte ; CHG-006 confond doublon et rejeu.
- **Fausse CHG-006 à la démo 2** (scénario 7, l'alerte de plus) : le nouveau compteur montre
  562 paquets perdus dans la même demi-minute, cause probable. La capture perd encore des
  paquets en rafale : 232 pendant la démo 1, 677 pendant la démo 2. Pas de CHG-000 : ces
  pertes sont brèves. Vider la socket dans un fil dédié reste à faire.
- **Dépendances** : aucune ajoutée.
- **À relire** : la correction de CHG-011 et de CHG-008 est hors de ce lot. La faire sur des
  données **différentes** de celles du banc. Version toujours 0.6.1 dans `pyproject.toml`,
  pas de tag : non demandés.
- **Non évalué** : CHG-010 (aucune donnée) et la détection de rejeu de CHG-006 (il faudrait
  injecter des trames, hors charte).

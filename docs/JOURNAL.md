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

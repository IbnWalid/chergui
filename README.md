# Chergui

Capteur open source de **détection d'intrusions pour flottes de drones MAVLink**
(PX4 / ArduPilot). Chergui écoute passivement le trafic MAVLink, applique des
règles de détection et produit des alertes JSON destinées à Wazuh.

> Le *chergui* est un vent d'est sec qui souffle sur le Maroc : on ne le voit
> pas, mais on le sent passer. Le capteur fait pareil avec le trafic.

**État : v0.6.1 (résilience, Remote ID, angles morts corrigés).** Le capteur décode le trafic, applique
11 règles (alertes JSON, [docs/alert-format.md](docs/alert-format.md)), émet un
signe de vie surveillé par Wazuh, audite la posture de chaque liaison
(`chergui audit`) et sert un tableau de bord local en lecture seule
(`chergui dashboard`). Un relais (`chergui forward`) transmet les alertes au SIEM et
les renvoie après une coupure, sans perte ni doublon. Voir [docs/ROADMAP.md](docs/ROADMAP.md) et
[CHANGELOG.md](CHANGELOG.md).

<!-- Capture animée de la démo : docs/img/demo.gif (à ajouter) -->

## Règles de détection

| Règle | Ce qu'elle repère | Niveau | Catégorie |
|---|---|---|---|
| CHG-001 `unknown_emitter` | Émetteur (sysid/compid) absent de la liste blanche de la flotte | 10 | détection |
| CHG-002 `duplicate_id` | Deux émetteurs sous le même identifiant (numéros de séquence incohérents) | 12 | détection |
| CHG-003 `unsigned_command` | Commande de contrôle ou critique non signée, ou à signature non attendue (armement, mode, mission, paramètres…) | 6 / 8, 10 / 12 si la signature est attendue | détection |
| CHG-004 `gps_jump` | Saut de position GPS physiquement impossible | 10 | détection |
| CHG-005 `unsigned_link` | Liaison sans signature (au plus une alerte par heure et par liaison) | 4, 10 si la signature est attendue | posture |
| CHG-006 `replay` | Rejeu probable : trame répétée à l'identique, horodatage de signature qui recule | 10 / 12 | détection |
| CHG-007 `internal_consistency` | Le GPS d'un drone contredit durablement ses autres capteurs (estimation, vitesse, baromètre) | 10 | détection |
| CHG-008 `fleet_gnss` | Anomalie GNSS simultanée sur plusieurs drones : leurrage ou brouillage probable dans une zone | 12 | détection (flotte) |
| CHG-009 `link_lost` | Un drone déclaré n'envoie plus de `HEARTBEAT` depuis 10 s ; puis son retour | 8 / 3 | détection |
| CHG-010 `radio_link` | Liaison radio durablement dégradée (`RADIO_STATUS` : marge de fondu, erreurs de réception) | 6 | détection |
| CHG-011 `remote_id` | Position Remote ID (`OPEN_DRONE_ID_LOCATION`) en désaccord avec la télémétrie du même drone | 10 | détection |
| CHG-000 `sensor_health` | Signe de vie du capteur (son **absence** alerte dans Wazuh, règle 100295) ; alertes abandonnées par le relais | 3 / 10 | santé |

Seuils et justifications : [docs/alert-format.md](docs/alert-format.md) et les ADR
([0007](docs/adr/0007-criticite-des-commandes-et-posture.md),
[0008](docs/adr/0008-seuils-de-coherence-interne.md),
[0011](docs/adr/0011-seuils-qualite-de-liaison-radio.md),
[0012](docs/adr/0012-relais-siem-stockage-et-renvoi.md),
[0013](docs/adr/0013-angles-morts-du-capteur.md)). Limites connues :
[modèle de menaces](docs/threat-model.md).

## Démarrage rapide

Prérequis : Linux ou WSL2, Docker avec Compose, [uv](https://docs.astral.sh/uv/)
(il installe Python 3.12 et les dépendances).

```bash
# 1. Installer l'environnement et lancer les tests (aucun labo nécessaire)
uv sync
uv run pytest

# 2. Lancer le labo : 3 drones simulés + routeur + capteur
#    (la 1re fois, compilation d'ArduPilot : 10 à 20 minutes)
./lab/up.sh

# 3. Regarder le capteur travailler : une ligne JSON par alerte (rien si tout est normal)
docker compose -f lab/compose.yaml logs -f capteur

# 4. Provoquer une anomalie, par exemple un 4e drone qui reprend le sysid 2
./lab/scenarios/01-identifiant-duplique.sh      # voir lab/scenarios/README.md
```

Exemple de sortie de `chergui listen` (journal du trafic) :

```json
{"timestamp": "2026-12-09T00:08:21.236+00:00", "sysid": 1, "compid": 1, "type": "HEARTBEAT", "signature_present": false}
```

`signature_present` indique qu'un bloc de signature MAVLink2 est **présent**, pas qu'il est
valide : le capteur n'a pas de clé (voir [ADR-0003](docs/adr/0003-conception-du-capteur-passif.md)).

Autres façons de lancer le capteur :

```bash
uv run chergui listen --source tcp:127.0.0.1:5760                     # flux du labo depuis l'hôte
uv run chergui listen --source udp:0.0.0.0:14560                      # flux poussé en UDP
sudo .venv/bin/chergui listen --source capture:eth0:14550 --dedup-window 2   # sonde réseau (CAP_NET_RAW)
uv run chergui listen --source file:tests/data/sitl_3drones_10s.bin   # rejeu d'un enregistrement
uv run chergui watch --source file:vol.tlog --config lab/fleet.yaml   # .tlog ou .pcap : à l'heure de capture
uv run chergui listen --source file:tests/data/sitl_3drones_10s.bin | jq -r .type | sort | uniq -c

# Détection : règles appliquées au flux, une alerte JSON par ligne (docs/alert-format.md)
uv run chergui watch --source tcp:127.0.0.1:5760 --config lab/fleet.yaml

# Audit de posture : 60 s d'observation, rapport par liaison (Markdown ou --format json)
uv run chergui audit --source tcp:127.0.0.1:5760 --config lab/fleet.yaml --duration 60
docker compose -f lab/compose.yaml exec capteur chergui audit \
  --source capture:any:14551-14554 --dedup-window 2 --config /etc/chergui/fleet.yaml --duration 30
```

L'audit note chaque liaison de A à E (barème : [ADR-0009](docs/adr/0009-bareme-audit-de-posture.md)).
Le capteur n'a **pas** la clé de signature : « signée » veut dire « porte un bloc de
signature », pas « signature valide ». L'âge de la clé n'est connu que si la flotte
déclare `signing_key_rotated: AAAA-MM-JJ` pour le drone.

### Tableau de bord (lecture seule)

```bash
uv run chergui dashboard --source tcp:127.0.0.1:5760 --config lab/fleet.yaml
# puis http://127.0.0.1:8765/ ; à distance : ssh -L 8765:127.0.0.1:8765 machine-du-capteur
```

Carte des drones (projection locale, sans fond de carte : aucune requête ne sort),
posture par liaison, dernières alertes et indicateur de flotte (nominal, vigilance,
alerte). Le serveur refuse toute adresse autre que 127.0.0.1 ou ::1, n'accepte que
GET et HEAD, vérifie l'en-tête `Host` et envoie une CSP stricte (ADR-0010). Pas
d'authentification : à réserver à une machine dont on maîtrise les utilisateurs.

<!-- Capture d'écran du tableau de bord : docs/img/dashboard.png (à ajouter) -->

Wazuh (SIEM) à côté du labo : `./lab/wazuh/up.sh`, puis <https://127.0.0.1:8443>
(voir [lab/wazuh/README.md](lab/wazuh/README.md), dont le réglage `vm.max_map_count` pour WSL2).

Arrêter le labo : `./lab/down.sh`.

## Démo

```bash
./lab/demo.sh                 # démarre le labo si besoin, puis les scénarios 1 à 8 et 11
./lab/wazuh/up.sh && ./lab/demo.sh   # les 11 scénarios (≈ 10 min), et l'arrivée des alertes dans Wazuh
```

La démo mesure d'abord une **ligne de base** (10 s de trafic normal : 0 alerte de
détection attendue ; les alertes de posture CHG-005 sont comptées à part), puis
provoque une anomalie par règle, **uniquement par configuration
du simulateur ou avec la station sol standard** (détails : [lab/scenarios/](lab/scenarios/README.md)) :

| Scénario | Anomalie provoquée | Alerte |
|---|---|---|
| 1 | un 4e drone simulé démarre avec le sysid 2, déjà pris | CHG-002 identifiant dupliqué (niveau 12) |
| 2 | une station sol MAVProxy au sysid 200, absent de la liste blanche | CHG-001 émetteur inconnu (niveau 10) |
| 3 | la station sol officielle envoie `mode GUIDED` sans signature | CHG-003 commande non signée (niveau 8) |
| 4 | glitch GPS du simulateur (`SIM_GPS1_GLTCH_X`, ≈ 1,1 km) | CHG-004 saut GPS (niveau 10) |
| 5 | **hors ligne** : analyse d'un enregistrement de trames signées dont une partie est rejouée (rien n'est réémis) | CHG-006 rejeu probable (niveau 12) |
| 6 | altitude du GPS simulé du drone 2 décalée de 60 m (`SIM_GPS1_ALT_OFS`), baromètre inchangé | CHG-007 incohérence interne (niveau 10), sans CHG-008 |
| 7 | même glitch GPS simulé sur les 3 drones à la fois | CHG-008 leurrage probable (niveau 12) |
| 8 | satellites du GPS simulé ramenés de 10 à 4 sur les 3 drones (`SIM_GPS1_NUMSATS`) | CHG-008 brouillage probable (niveau 12) |
| 9 | *(avec Wazuh)* réseau du relais vers Wazuh coupé pendant une détection, puis rétabli | CHG-001, arrivée **une fois** dans Wazuh après la coupure |
| 10 | *(avec Wazuh)* capteur arrêté, puis relancé | Wazuh 100295 « aucun signe de vie » (niveau 12), puis signe de vie de retour |
| 11 | drone simulé 3 arrêté, puis relancé | CHG-009 liaison perdue (niveau 8), puis rétablie (niveau 3) |

CHG-010 et CHG-011 n'ont pas de scénario réseau : le simulateur n'a pas de radio, et
aucun faux Remote ID n'est émis (charte). Ils sont testés sur des trames fabriquées en
mémoire ; les drones du labo émettent un vrai Remote ID (ligne de base : aucune CHG-011).

Les scénarios 4, 6, 7 et 8 règlent le simulateur par `PARAM_SET` non signé : le capteur
les signale (CHG-003), c'est attendu ; la démo les marque « banc de test » et les compte
à part. Elle finit par un **bilan de ses propres alertes** (par scénario et par règle,
avec `lab/wazuh/check.sh --since` côté Wazuh) et vérifie deux objectifs : aucune règle
au-delà de 20 alertes dans un scénario, moins de 50 alertes en tout (40 jusqu'en v0.5,
pour 8 scénarios).

Extrait de sortie :

```text
▶ Scénario 1 : un 4e drone simulé reprend le sysid 2
  [CHG-002 · niveau 12] Identifiant dupliqué probable : sysid 2, compid 1, 5 incohérences de numéros de séquence en 10 s
✔ CHG-002 détectée
```

<!-- Capture d'écran : alertes Chergui dans Wazuh, docs/img/wazuh.png (à ajouter) -->

Dans Wazuh (<https://127.0.0.1:8443>, menu Threat Hunting), filtre `rule.groups: chergui`.
Option `--pause N` : secondes entre deux scénarios (5 par défaut), pour commenter en direct.

## Architecture

```text
 drone1 ─┐  (SITL, réseau Docker isolé)
 drone2 ─┼──UDP──► mavlink-router ───── TCP 127.0.0.1:5760 (station sol ou outil sur l'hôte)
 drone3 ─┘     ▲
               └── capteur Chergui (sonde passive sur l'interface du routeur, ADR-0005)
                     └─► alertes JSON + signe de vie (volume chergui-alerts, sur disque)
                           └─► relais chergui forward ──syslog TCP──► Wazuh (réseau siem)
                               (renvoi après coupure, ADR-0012)     └─ veille : alerte si
                                                                       plus de signe de vie

 hôte : chergui audit / chergui dashboard ── client TCP du routeur (lecture seule)
                     └─► rapport JSON / Markdown, page http://127.0.0.1:8765
```

| Module | Rôle |
|--------|------|
| `src/chergui/sources.py` | Sources UDP / TCP / fichier / capture réseau, en lecture seule |
| `src/chergui/captures.py` | Lecture des captures horodatées `.pcap` et `.tlog` (ADR-0014) |
| `src/chergui/decoder.py` | Découpage des trames, resynchronisation, conversion en JSON |
| `src/chergui/sensor.py` | Boucles : octets → messages → lignes JSON (`listen`) ou alertes (`watch`) |
| `src/chergui/rules/`, `engine.py` | Règles de détection (CHG-001 à 011) et moteur (anti-répétition, horloge sans trafic) |
| `src/chergui/forward.py` | Relais des alertes vers le SIEM, stockage et renvoi (`chergui forward`) |
| `src/chergui/criticality.py`, `geo.py` | Criticité des commandes ; calculs géographiques (distance, altitude-pression) |
| `src/chergui/audit.py` | Audit de posture par liaison (`chergui audit`) |
| `src/chergui/dashboard/` | Tableau de bord web en lecture seule (`chergui dashboard`) |
| `src/chergui/privileges.py` | Abandon des privilèges après ouverture de la capture |
| `src/chergui/config.py`, `alerts.py` | Flotte en YAML (liste blanche), format des alertes |
| `src/chergui/bench.py`, `benchmark/` | Banc d'évaluation (`chergui bench`), convertisseurs de jeux publics, corpus Remote ID |
| `lab/` | Labo Docker : ArduCopter SITL, mavlink-router, capteur, scénarios, Wazuh |
| `wazuh/` | Décodeur et règles Wazuh des alertes Chergui |

Documentation : [décisions d'architecture](docs/adr/README.md),
[format des alertes](docs/alert-format.md),
[modèle de menaces](docs/threat-model.md),
[évaluation, y compris ce qui est manqué](docs/benchmark.md),
[jeux de données](docs/datasets.md), [journal](docs/JOURNAL.md).

## Charte : 100 % défensif

Cette charte n'est pas négociable et s'applique à tout le dépôt.

1. **Le capteur observe et alerte, il n'agit jamais.** Le code de
   `src/chergui/` n'envoie aucun message MAVLink : pas d'armement, de
   changement de mode, de mission ni d'appel `*_send`. Un contrôle automatique
   le vérifie à chaque modification.
2. **Rien d'offensif.** Pas d'outil d'injection, d'usurpation ou de brouillage,
   même « pour tester ».
3. **Anomalies de test = labo uniquement.** Les comportements suspects sont
   produits par la configuration du simulateur (SITL), par exemple un drone
   simulé avec un identifiant dupliqué, ou par le rejeu de jeux de données
   publics. Jamais un outil qui vise un vrai drone.
4. **Radio (plus tard) : réception passive uniquement.**

## Sécurité du dépôt

- Aucun secret dans Git. Le capteur n'en utilise aucun ; les seuls du projet sont ceux
  de Wazuh (mots de passe, clés TLS), générés au hasard sur chaque machine par
  `lab/wazuh/init.sh` dans des dossiers ignorés par Git, jamais affichés. Pas de
  `.env.example` : rien n'est à remplir à la main ([pourquoi](lab/wazuh/README.md#secrets-et-certificats)).
- `pre-commit` lance avant chaque commit : `gitleaks` (secrets), `ruff` (style et
  règles de sécurité), le contrôle de la charte (aucun appel d'émission dans
  `src/chergui`, doublé d'un test AST) et `pip-audit` (vulnérabilités connues des
  dépendances de `uv.lock`).
- La CI GitHub Actions rejoue tests et vérifications à chaque push (actions
  épinglées par SHA, jeton en lecture seule).
- Signaler une vulnérabilité : voir [SECURITY.md](SECURITY.md).

## Développement

Prérequis : [uv](https://docs.astral.sh/uv/) (gère Python 3.12 et les
dépendances).

```bash
uv sync                              # crée .venv et installe les dépendances
uv run pre-commit install            # active les vérifications avant commit
uv run pytest                        # tests
uv run pre-commit run --all-files    # toutes les vérifications
```

## Licence

[Apache-2.0](LICENSE).

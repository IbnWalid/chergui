# Modèle de menaces — Chergui

*Version 1 — 2026-12-09 — état du dépôt : fin de phase 1 (laboratoire).*
*Mis à jour en v0.6 (2026-12-10) : liaison d'alertes (TM-014), Remote ID (TM-015),
liaison des drones (TM-016).*

## Résumé

Chergui est un capteur **passif** : il lit du trafic MAVLink non fiable et produit
des enregistrements JSON destinés, plus tard, à Wazuh. Les risques principaux ne
sont donc pas le vol de données (il n'en détient pas de sensibles), mais
**l'aveuglement du capteur** (désynchronisation de l'analyse, saturation),
**la confiance mal placée dans ses sorties** (le champ `signature_present` signifie
« signature présente », pas « signature valide » ; un sysid se falsifie librement)
et **la transformation du capteur en émetteur** (violation de la charte par une
modification de code ou une dépendance compromise). La chaîne
d'approvisionnement (pymavlink, `fastcrc` natif, images de base) est la seconde
zone à surveiller.

## Périmètre et hypothèses

**Dans le périmètre** : `src/chergui/` (capteur), `lab/` (labo SITL), `Dockerfile`,
dépendances (`pyproject.toml`, `uv.lock`), chaîne de vérification
(`.pre-commit-config.yaml`, `.claude/hooks/`).

**Hors périmètre** : Wazuh (phase 2, pas encore présent), la radio (plus tard),
la sécurité des autopilotes eux-mêmes, le poste de développement.

**Hypothèses** (non validées avec le porteur, à relire) :

1. En production, le capteur est placé sur un segment réseau où arrive le trafic
   MAVLink d'une flotte (copie de flux d'un routeur, port miroir) ; ce trafic peut
   contenir des trames forgées par un attaquant présent sur le lien.
2. Le capteur n'a **aucune clé de signature MAVLink** et ne doit pas en avoir (un
   capteur qui détient la clé devient une cible de vol de clé).
3. La sortie JSON est consommée par une machine de confiance (agent Wazuh local).
4. Le labo ne tourne que sur un poste de développement, jamais face à de vrais drones.

**Questions ouvertes qui changeraient le classement** :

- Le capteur sera-t-il un jour joignable depuis un réseau non maîtrisé (port UDP
  exposé) ? Si oui, TM-002 passe en priorité haute.
- Veut-on à terme vérifier les signatures (et donc confier une clé au capteur) ?
  Cela réduit TM-004 mais crée un nouvel actif critique.
- Quel délai de détection est acceptable ? (dimensionne les tampons et la
  gestion de la contre-pression, TM-003.)

## Modèle du système

### Composants principaux

| Composant | Rôle | Preuve |
|-----------|------|--------|
| Sources | Ouvrent UDP (réception), TCP (lecture) ou fichier ; ne font que lire | `src/chergui/sources.py` (`iter_chunks`) |
| Décodeur | Découpe les trames, resynchronise octet par octet, délègue décodage et CRC à pymavlink (créé avec `file=None`) | `src/chergui/decoder.py` (`FrameDecoder`) |
| Boucle capteur | Une ligne JSON par message sur stdout, bilan sur stderr | `src/chergui/sensor.py` (`run`) |
| CLI | `chergui listen --source …` | `src/chergui/cli.py` |
| Labo | 3 ArduCopter SITL + mavlink-router + capteur, Docker Compose | `lab/compose.yaml` |
| Contrôles de dépôt | gitleaks, ruff (règles `S`), hook de charte | `.pre-commit-config.yaml`, `.claude/hooks/charte-defensive.sh` |

### Flux de données et frontières de confiance

- **Lien MAVLink (drones, attaquant potentiel) → routeur** : trames MAVLink v1/v2,
  UDP. Aucune authentification hors signature MAVLink2 (non activée dans le labo).
  Aucune validation : le routeur relaie.
- **Segment routeur ↔ drones → capteur (capture, ADR-0005)** : dans le labo, le
  capteur partage l'espace réseau du routeur et capture les datagrammes UDP des
  ports 14551-14554 dans les deux sens (`_iter_capture`, socket `AF_PACKET` en
  réception seule, `CAP_NET_RAW`). Aucun tiers ne connaît d'adresse du capteur.
- **Routeur → capteur (UDP, option)** : copie du flux poussée par un routeur,
  sans authentification ni chiffrement. Le capteur ne fait que `recvfrom` (`_iter_udp`). Validation :
  structure de trame, drapeaux d'incompatibilité, CRC avec `crc_extra` pour les
  messages connus ; messages inconnus validés par leur contexte (`_try_frame`,
  `_known_frame_inside`).
- **Routeur → capteur (TCP 5760, option)** : même flux en TCP ; le capteur ne fait
  que `recv` (`_iter_tcp`). Pas de fermeture du sens d'écriture : mavlink-router
  coupe la connexion si on le fait (constaté).
- **Capteur → consommateur (stdout JSON)** : champs typés (`int`, `bool`, nom de
  type issu du dialecte ou `UNKNOWN_<id>`), sérialisés par `json.dumps`.
- **Capteur → Wazuh (fichier `alerts.json`, volume partagé, ADR-0006)** : le
  manager lit le fichier en lecture seule. Intégrité dépendante du volume (un
  processus qui peut y écrire peut forger des alertes) ; pas de rotation.
- **Hôte → tableau de bord Wazuh (HTTPS 127.0.0.1:8443)** : authentification par
  mot de passe généré (`lab/wazuh/init.sh`), TLS par une autorité locale.
- **Hôte → routeur du labo (TCP 127.0.0.1:5760)** : station sol ou outil local ;
  peut envoyer des commandes **aux drones simulés**.
- **Chaîne d'approvisionnement → construction** : PyPI (pymavlink, lxml, fastcrc,
  verrouillés par `uv.lock` avec empreintes), GitHub (ArduPilot, mavlink-router :
  tag + SHA vérifiés), Docker Hub / GHCR (images de base, par tag).

#### Diagramme

```mermaid
flowchart LR
  subgraph Lien non fiable
    D[Drones]
    A[Attaquant sur le lien]
  end
  subgraph Labo ou segment capteur
    R[Routeur MAVLink]
    C[Capteur Chergui]
  end
  subgraph Consommateurs
    W[Wazuh futur]
    G[Station sol locale]
  end
  subgraph Construction
    P[PyPI et GitHub]
  end
  D --> R
  A --> R
  R --> C
  C --> W
  G --> R
  P --> C
```

## Actifs et objectifs de sécurité

| Actif | Pourquoi c'est important | Objectif |
|-------|--------------------------|----------|
| Visibilité du capteur (chaque trame vue) | Une trame non vue est une attaque non détectée | Disponibilité, intégrité |
| Exactitude des enregistrements JSON | Base des futures règles et alertes Wazuh | Intégrité |
| Propriété « passif » du capteur | Charte ; un capteur qui émet devient un vecteur d'attaque sur la flotte | Intégrité |
| Dépendances et images | Code exécuté sur des octets hostiles | Intégrité |
| Dépôt Git | Vitrine publique ; aucun secret ne doit y entrer | Confidentialité |

## Modèle d'attaquant

### Capacités

- Émettre des trames MAVLink arbitraires sur le lien observé (radio ou réseau),
  y compris avec un sysid usurpé, des octets parasites ou des trames malformées.
- Positionner le drapeau « signé » et un bloc de signature quelconque.
- Inonder le lien de trafic.
- Publier une version malveillante d'un paquet PyPI ou d'une image de base
  (attaque de chaîne d'approvisionnement).

### Non-capacités

- Pas d'accès à l'hôte du capteur ni au dépôt (sinon tout le modèle tombe).
- Pas de clé de signature légitime (hypothèse 2).
- Dans le labo : aucun accès réseau extérieur (`labnet` en `internal: true`,
  port publié en 127.0.0.1).

## Points d'entrée et surfaces d'attaque

| Surface | Accès | Frontière | Remarques | Preuve |
|---------|-------|-----------|-----------|--------|
| Analyse des trames | Tout octet reçu | Routeur → capteur | Code Python + CRC natif (`fastcrc`) sur données hostiles | `decoder.py` `FrameDecoder.feed` |
| Socket UDP | Datagrammes vers le port d'écoute | Réseau → capteur | Aucun filtrage d'émetteur, pas de limite de débit | `sources.py` `_iter_udp` |
| Socket TCP | Flux du routeur | Routeur → capteur | Connexion sortante, lecture seule par convention | `sources.py` `_iter_tcp` |
| Fichier rejoué | `file:CHEMIN` | Opérateur → capteur | Fichier fourni par un tiers (jeu de données public) | `sources.py` `_iter_file` |
| Sortie JSON | stdout | Capteur → SIEM | Champs typés, pas de chaîne libre issue du réseau | `decoder.py` `to_record` |
| Port TCP du labo | 127.0.0.1:5760 | Hôte → labo | Commandes possibles vers les drones simulés | `lab/compose.yaml`, `lab/router/main.conf` |

## Principaux scénarios d'abus

1. **Aveugler le capteur par désynchronisation** : l'attaquant injecte un octet
   0xFE/0xFD juste avant une commande malveillante → un analyseur naïf lit une
   fausse longueur et avale la commande → l'attaque passe inaperçue. *(Corrigé :
   resynchronisation octet par octet, testée sur 200 tirages aléatoires.)*
2. **Paraître signé** : l'attaquant met le drapeau de signature et 13 octets
   quelconques sur une commande → le capteur écrit `"signature_present": true` → une règle
   naïve « commande non signée » ne se déclenche pas.
3. **Usurper un drone** : l'attaquant émet avec le sysid d'un drone légitime →
   les enregistrements attribuent ses messages au drone → enquête faussée.
4. **Saturer le capteur** : inondation UDP ou flux de messages coûteux → le
   capteur ou son consommateur prend du retard → le noyau jette des datagrammes →
   trous de visibilité.
5. **Bloquer par la sortie** : consommateur lent ou bloqué → `out.write` bloque →
   la boucle ne lit plus la socket → pertes UDP silencieuses.
6. **Transformer le capteur en émetteur** : une modification de code (ou une
   dépendance compromise) ajoute un envoi MAVLink → le capteur devient un point
   d'injection sur la flotte.
7. **Compromettre la chaîne d'approvisionnement** : version piégée de pymavlink
   ou de `fastcrc` → code exécuté sur l'hôte du capteur, au plus près du réseau
   des drones.
8. **Message hors dialecte masqué** : l'attaquant envoie un message d'identifiant
   inconnu suivi d'octets parasites → le capteur l'écarte (compromis de
   resynchronisation) → un message exotique n'apparaît pas.
9. **Brouiller la liaison d'alertes** (v0.6) : l'attaquant coupe ou brouille le lien
   entre le capteur et le SIEM pendant qu'il agit sur la flotte → les alertes
   n'arrivent pas au moment utile. *(Atténué : stockage sur disque et renvoi par le
   relais ; signe de vie et veille Wazuh qui alerte sur le silence ; TM-014.)*
10. **Usurper le Remote ID** (v0.6) : un émetteur annonce un drone ailleurs qu'il
    n'est (ou un drone fictif) → les autorités et les opérateurs voisins sont
    trompés. *(Détecté quand la position Remote ID transportée par MAVLink diverge
    de la télémétrie : CHG-011 ; TM-015.)*
11. **Brouiller la liaison des drones** (v0.6) : bruit radio sur la télémétrie →
    perte de contrôle ou de visibilité. *(Observé : CHG-010 qualité dégradée,
    CHG-009 liaison perdue ; TM-016.)*

## Tableau des menaces

| ID | Source | Prérequis | Action | Impact | Actifs | Contrôles existants (preuve) | Lacunes | Atténuations recommandées | Idées de détection | Vraisemblance | Gravité | Priorité |
|----|--------|-----------|--------|--------|--------|------------------------------|---------|---------------------------|--------------------|---------------|---------|----------|
| TM-001 | Attaquant sur le lien | Peut émettre sur le lien | Octets parasites / fausses amorces pour désynchroniser l'analyse | Trames non vues | Visibilité | Resynchronisation octet par octet, validation des inconnus (`decoder.py` `_extract`, `_known_frame_inside`) ; tests de bruit (`tests/test_recorded_frames.py`) | Message inconnu suivi de bruit écarté (scénario 8) | Garder le test de propriété ; ajouter un fuzzing continu (Hypothesis ou Atheris) | Taux de `bad_frames` anormal → alerte « lien bruité ou attaque » | moyenne | haute | medium |
| TM-002 | Attaquant réseau | Port UDP du capteur joignable | Inondation, datagrammes géants | Perte de visibilité, CPU | Visibilité | Coût linéaire du décodeur (test 64 Ko), tampon borné (~2,3 Ko d'attente max), limites CPU/mémoire Compose | Pas de filtrage d'émetteur, pas de limite de débit | N'accepter que l'IP du routeur (`--allow-from`), pare-feu hôte, taille de tampon socket réglable | Compteur de datagrammes/s, écart avec le débit attendu de la flotte | faible (labo) | moyenne | medium |
| TM-003 | Consommateur lent | SIEM en retard | La sortie bloque la boucle de lecture | Pertes UDP silencieuses | Visibilité | `flush` par bloc (`sensor.py` `_write`) | Lecture et écriture dans le même fil, pas de compteur de pertes | File bornée entre lecture et écriture, compteur de messages abandonnés exposé dans le bilan | Comparer les numéros de séquence MAVLink (`seq`) par émetteur pour mesurer les pertes | moyenne | moyenne | medium |
| TM-004 | Attaquant sur le lien | Peut émettre | Drapeau de signature + faux bloc ; ou sysid usurpé | Fausse confiance dans `signature_present` ; attribution erronée | Exactitude des sorties | Documentation explicite de `signature_present` = présence (`decoder.py` `has_signature`, ADR-0003) | Aucune vérification possible sans clé | Règles phase 2 : ne jamais traiter `signature_present` comme une preuve ; détecter les ruptures de `seq`, de timestamp de signature et les sysid dupliqués ; vérification optionnelle avec clé dans un composant séparé | Doublons de sysid, sauts de `seq`, timestamps de signature non croissants | haute | haute | high |
| TM-005 | Erreur ou code malveillant | Modification de `src/chergui/` | Ajout d'un envoi MAVLink | Capteur devenu émetteur | Propriété passive | pymavlink sans sortie (`file=None`), sources en lecture seule, hook de charte (`.claude/hooks/charte-defensive.sh`) | Le hook ne protège que les éditions faites par Claude Code et repose sur un `grep` | Ajouter le même contrôle dans pre-commit (hook local) et un test qui échoue si un module de `src/chergui` appelle `send`/`sendto`/`sendall`/`write` sur une socket | Capture réseau du labo : tout paquet sortant du capteur est une anomalie | faible | haute | medium |
| TM-006 | Chaîne d'approvisionnement | Paquet ou image compromis | Code malveillant à l'installation ou à l'exécution | Compromission de l'hôte du capteur | Dépendances, hôte | `uv.lock` avec empreintes, `--frozen` dans le `Dockerfile`, hooks pre-commit figés par SHA, sources GitHub tag + SHA vérifiés | Images de base par tag (pas par digest) ; `fastcrc` (natif, un mainteneur) traite chaque trame | Épingler les images par digest ; surveiller pymavlink/fastcrc (Dependabot ou `uv lock --upgrade` revu) ; option sans `fastcrc` (pymavlink a un repli pur Python) à évaluer | Diff de `uv.lock` relu à chaque mise à jour | faible | haute | medium |
| TM-007 | Contributeur | Accès en écriture au dépôt | Commit d'un secret | Fuite | Dépôt | gitleaks en pre-commit, `.gitignore`, règles de refus de lecture `.env*` | gitleaks local contournable (`--no-verify`) | gitleaks aussi en CI à l'ouverture d'une PR | Alerte de secret scanning GitHub | faible | moyenne | low |
| TM-008 | Utilisateur local | Labo lancé | Commandes vers les drones simulés via 127.0.0.1:5760 | Faux trafic dans les tests | Exactitude (labo) | Port publié en 127.0.0.1, réseau interne (`lab/compose.yaml`) | Aucune | Laisser tel quel ; ne jamais publier ce port sur 0.0.0.0 | — | faible | faible | low |
| TM-009 | Attaquant ayant compromis le capteur | Exécution de code dans le conteneur capteur (ex. faille du décodeur ou d'une dépendance) | Forger des paquets sur le segment des drones | Le capteur devient un point d'injection | Propriété passive, flotte | Le processus démarre en root avec `NET_RAW`, `SETUID`, `SETGID` seulement, ouvre la socket, puis devient `1001:1001` **avant de lire le premier octet** et vérifie `CapEff = 0` et l'impossibilité de revenir à root (`privileges.py`, `--drop-privileges`) ; `no-new-privileges` (aucune capacité de fichier ne peut être regagnée), lecture seule, `/tmp` en tmpfs `noexec`, limites mémoire/CPU/processus ; aucun code d'émission (test AST, hook de charte) | **Le descripteur de la socket `AF_PACKET` déjà ouverte permet encore d'émettre** : le noyau ne contrôle la capacité qu'à la création. Un filtre seccomp sur `sendto`/`sendmsg` ne suffirait pas (`write()` sur le descripteur émet aussi) | En production : sonde sur un port miroir ou un tap **sans chemin de retour** (tap optique passif, port SPAN en réception seule) : la seule mesure qui rend l'émission physiquement impossible | Tout paquet émis depuis l'interface de la sonde est une anomalie (compteur TX de l'interface) | faible | haute | medium |
| TM-010 | Processus ayant accès au volume d'alertes | Écriture dans `chergui-alerts` | Forger, effacer ou tronquer des alertes | SIEM trompé ou aveugle | Intégrité des alertes | Volume monté en lecture seule côté relais (`chergui forward`, v0.6) ; seul le capteur l'écrit (lab) ; Wazuh ne le monte plus | Pas de signature des lignes, pas de rotation, pas d'alerte si le fichier cesse de grossir | Agent Wazuh sur l'hôte du capteur, fichier en ajout seul (`chattr +a`) | Signe de vie du capteur toutes les 30 s (CHG-000, v0.6) et veille Wazuh : alerte 100295 après 90 s sans signe de vie (testé : scénario 10, capteur arrêté) | faible | moyenne | low |
| TM-011 | Attaquant sur le lien | Peut enregistrer puis réémettre des trames | **Rejeu** d'une commande ou d'une télémétrie enregistrée | Commande ré-exécutée, fausse position | Exactitude, flotte | CHG-006 : répétition anormale d'une trame identique dans la fenêtre `--dedup-window` (sauf si l'émetteur a produit depuis au moins 255 autres trames distinctes : `seq` a fait le tour, c'est une nouvelle émission légitime, v0.5.1 ; un rejeu différé d'autant n'est donc pas vu pour une trame non signée) (chemin déjà vu ou tiers ; recopies du routeur distinguées par chemin) ; horodatage de signature (48 bits) non croissant par flux (sysid, compid, link_id) ; tests sur trames enregistrées (`tests/test_rule_replay.py`, `tests/data/signed_replay.bin`) | **Angles morts** : trame non signée rejouée après la fenêtre (2 s dans le labo) : indiscernable d'une trame neuve, seul CHG-002 peut la trahir par `seq` ; trame signée rejouée sur un flux dont le capteur n'a vu aucune trame plus récente (capteur redémarré, segment non observé) ; rejeu sur un segment que la sonde ne voit pas ; le capteur sans clé ne peut pas dire si la signature d'une trame neuve est valide | Activer la signature (le drone rejette lui-même les horodatages anciens) ; persister le dernier horodatage par flux entre deux redémarrages du capteur ; sondes sur chaque segment radio | Alertes CHG-006, compteur `répétitions anormales` du bilan | moyenne | haute | high |
| TM-012 | Page web tierce ouverte dans le navigateur de l'opérateur ; utilisateur local de la machine | Requêtes du navigateur vers 127.0.0.1 ; contenu des alertes contrôlé par le trafic MAVLink (ex. `param_id`) | Lire l'état de la flotte via le tableau de bord (DNS rebinding), injecter du script par une description d'alerte, encadrer la page (clickjacking) | Fuite de la position et de la posture de la flotte ; page détournée | Confidentialité de la flotte, intégrité de l'affichage | `chergui dashboard` : écoute refusée hors boucle locale ; en-tête `Host` unique et exactement `127.0.0.1:PORT` ou `localhost:PORT`, sinon 421 (DNS rebinding, v0.5.1) ; GET/HEAD seuls (405), aucune route d'écriture ; liste fermée de fichiers ; CSP `default-src 'none'`, scripts et styles `'self'`, `frame-ancestors 'none'`, `nosniff` ; page sans `innerHTML` (texte seulement) ; aucune ressource externe (pas de tuiles de carte) ; testé (`tests/test_dashboard.py`, `tests/test_charte.py`) | Pas d'authentification : tout utilisateur **local** de la machine lit le tableau de bord ; HTTP en clair sur la boucle locale ; `http.server` n'est pas prévu pour la production (documentation Python), d'où l'usage strictement local (ADR-0010) | Machine mono-utilisateur, ou tunnel SSH vers un poste dédié ; pour un accès partagé, proxy avec authentification et TLS devant le serveur | Journal d'accès sur stderr | faible | moyenne | low |
| TM-013 | Attaquant radio dans la zone de vol | Émet des signaux GNSS (leurre) ou du bruit dans la bande GNSS (brouillage) ; hors du lien MAVLink | Déplacer la position calculée d'un ou plusieurs drones, ou la dégrader | Drone détourné, perte de navigation, atterrissage forcé | Intégrité de la navigation, sécurité des vols | Observation **indirecte** dans la télémétrie : CHG-004 (saut brusque), CHG-007 (GPS contre estimation, vitesse et **baromètre**, divergence durable ; ADR-0008), CHG-008 (même décalage, ou même dégradation satellites/HDOP, sur ≥ 2 drones dans 10 s : alerte de flotte avec zone) ; testé par paramètres SITL (`SIM_GPS1_*`), scénarios 6 à 8 | **Angles morts** : leurre lent et progressif que l'EKF accompagne (sous les seuils de CHG-007, aucun saut pour CHG-004/008) ; leurre qui attire chaque drone vers un **point** commun (vecteurs différents : pas de consensus CHG-008) ; flotte d'un seul drone (CHG-008 impossible) ; le capteur ne voit **pas** le signal radio GNSS, seulement ce que le drone en dit, et un drone compromis peut mentir | Seuils adaptés au type d'appareil ; multi-constellation et antenne anti-brouillage sur les drones ; corrélation avec d'autres sources (vitesse air, flux optique) ; plus tard, réception GNSS passive au sol (charte : réception uniquement) | Alertes CHG-004, CHG-007, CHG-008 (groupe Wazuh `chergui_gnss`) | moyenne | haute | high |
| TM-014 | Attaquant sur le réseau entre le capteur et le SIEM (y compris **brouillage** d'une liaison radio ou cellulaire qui le porte) ; panne | Peut couper, écouter ou injecter sur la liaison d'alertes (relais → Wazuh) | **Couper** la liaison pour rendre le SIEM aveugle pendant une attaque ; **lire** les alertes (positions, posture de la flotte) ; **injecter** de fausses alertes ou en noyer de vraies | Alertes perdues ou retardées ; fuite d'informations sur la flotte ; SIEM trompé | Disponibilité et intégrité des alertes, confidentialité de la flotte | Stockage et renvoi (v0.6, ADR-0012) : le capteur écrit sur disque, le relais (`chergui forward`) ne fait avancer sa position qu'après l'acquittement TCP de chaque ligne et renvoie dans l'ordre, sans doublon, ce qui ne l'a pas été ; retard borné (`--max-backlog-bytes`), pertes comptées et signalées (CHG-000) ; Wazuh n'accepte le syslog que de l'adresse du relais (`allowed-ips` 172.29.0.20) ; réseau `siem` séparé du réseau des drones ; testé par une démo avec arrêt de Wazuh au milieu | **Le syslog TCP entre le relais et Wazuh n'est pas chiffré ni authentifié** : acceptable dans le labo (réseau Docker isolé, port 514 non publié sur l'hôte), pas en déploiement réel ; `allowed-ips` filtre une adresse, usurpable par une machine du même réseau ; une coupure plus longue que la taille maximale perd les plus anciennes alertes (signalé) ; acquitté par la pile TCP de Wazuh ≠ traité (un arrêt brutal du manager juste après peut perdre quelques lignes) | **En déploiement réel : chiffrer et authentifier la liaison (TLS mutuel)**, par exemple agent Wazuh sur l'hôte du capteur (chiffré, AES) ou syslog TLS (RFC 5425) via un relais rsyslog/stunnel ; liaison d'alertes distincte du lien radio des drones (un brouilleur radio ne doit pas couper aussi le SIEM) | Signe de vie du capteur et règle Wazuh d'absence (v0.6) ; avis CHG-000 « alertes abandonnées » ; écart entre le bilan du capteur et le compte Wazuh (`lab/wazuh/check.sh`) | moyenne | haute | high |
| TM-015 | Émetteur Remote ID malveillant ; module Remote ID falsifié ou mal configuré | Peut émettre des messages `OPEN_DRONE_ID_*` sous le sysid d'un drone (MAVLink non signé) | **Usurper le Remote ID** : annoncer un drone ailleurs, ou en inventer un | Autorités et opérateurs trompés sur la position et l'identité du drone ; responsabilité reportée sur l'exploitant | Intégrité de l'identification, conformité réglementaire | CHG-011 (v0.6) : position `OPEN_DRONE_ID_LOCATION` comparée à `GLOBAL_POSITION_INT` du même sysid, tolérance tirée de la précision annoncée et de la vitesse, écart durable 3 s ; CHG-001 si l'émetteur n'est pas déclaré ; testé sur trames fabriquées (charte : aucun faux Remote ID émis) ; ligne de base du labo sans faux positif (SITL avec `DID_ENABLE`) | **Angles morts** : le capteur ne voit que le Remote ID transporté par MAVLink, pas la **diffusion radio** (Bluetooth, Wi-Fi) qu'un usurpateur peut émettre directement ; un attaquant qui falsifie **à la fois** la télémétrie et le Remote ID reste cohérent ; identité (`BASIC_ID`, numéro de série) non vérifiée | Signature MAVLink2 sur les liaisons ; plus tard, réception passive de la diffusion Remote ID au sol (charte : réception uniquement) comparée à la télémétrie | Alertes CHG-011 (groupe Wazuh `chergui_remote_id`) | moyenne | moyenne | medium |
| TM-016 | Attaquant radio dans la zone ; environnement (distance, obstacles) | Émet du bruit dans la bande de la télémétrie | **Brouiller la liaison des drones** : dégrader puis couper la télémétrie et les commandes | Perte de visibilité et de contrôle, déclenchement des sécurités (retour au point de départ) | Disponibilité de la flotte | CHG-010 (v0.6) : marge de fondu et taux d'erreurs des `RADIO_STATUS`, durables (ADR-0011) ; CHG-009 (v0.6) : aucun `HEARTBEAT` d'un drone déclaré depuis 10 s, puis retour ; testé : trames fabriquées (CHG-010), drone simulé arrêté (scénario 11, CHG-009) | Le capteur décrit l'état de la liaison, **pas sa cause** (brouillage ou distance) ; seuils SiK non étalonnés en vol ; sans `RADIO_STATUS` (radio qui n'en émet pas), seule la perte est vue ; une sonde sur le même lien radio est elle-même brouillée : la liaison d'alertes doit passer par un autre support (TM-014) | Étalonner les seuils sur des vols réels ; corréler CHG-010/009 sur plusieurs drones (brouillage de zone, comme CHG-008) ; plus tard, mesure passive du spectre au sol (charte : réception uniquement) | Alertes CHG-009, CHG-010 (groupe Wazuh `chergui_link`) | moyenne | haute | high |
| TM-017 | Attaquant sur le lien | Peut émettre sur le segment surveillé | **Se cacher du capteur** : bloc de signature forgé, amorces tronquées, balayage d'identifiants, fragments IP, horodatage de signature futur | Commande critique non signalée, fausses alertes, SIEM noyé | Visibilité, exactitude des sorties | v0.6.1 (ADR-0013) : décodage par liaison, CHG-003 sur signature non attendue, plafond d'alertes, réassemblage IPv4, horodatages futurs écartés ; `tests/test_blind_spots.py` | IPv6 non capturé ; fragments qui se recouvrent ; faux bloc vers une cible qui attend la signature ; pas de rotation du fichier d'alertes | Signaler tout fragment et tout IPv6 sur le segment ; priorité par niveau dans le relais | Alertes `storm` ; `evidence.signature` = `unexpected` | moyenne | haute | high |

## Calibrage de la criticité

- **Critique** : le capteur émet du MAVLink vers une flotte réelle ; exécution de
  code à distance sur l'hôte du capteur via une trame ; secret de production commité.
- **Haute** : une classe d'attaque MAVLink entière devient invisible (désynchronisation
  généralisée) ; une sortie du capteur trompe systématiquement une règle de détection
  (TM-004) ; dépendance compromise exécutée sur l'hôte.
- **Moyenne** : pertes de visibilité sous charge ou bruit (TM-002, TM-003) ; un type
  de message exotique non vu dans un cas particulier.
- **Basse** : défaut limité au labo (TM-008) ; message d'erreur trompeur ;
  horodatage de rejeu imprécis.

## Chemins prioritaires pour une revue de sécurité

| Chemin | Pourquoi | Menaces |
|--------|----------|---------|
| `src/chergui/decoder.py` | Analyse d'octets hostiles, resynchronisation, sens de `signature_present` | TM-001, TM-004 |
| `src/chergui/sources.py` | Seul code réseau ; doit rester en lecture seule | TM-002, TM-005 |
| `src/chergui/sensor.py` | Couplage lecture/écriture, contre-pression | TM-003 |
| `uv.lock`, `Dockerfile`, `lab/*/Dockerfile` | Chaîne d'approvisionnement | TM-006 |
| `.claude/hooks/charte-defensive.sh`, `.pre-commit-config.yaml` | Garde-fous de la charte et des secrets | TM-005, TM-007 |
| `src/chergui/dashboard/server.py`, `static/app.js` | Écriture réseau (réponse HTTP locale) ; données du trafic affichées dans une page | TM-005, TM-012 |
| `src/chergui/privileges.py`, `lab/compose.yaml` (service `capteur`) | Abandon des privilèges, confinement du conteneur | TM-009 |
| `src/chergui/rules/replay.py`, `internal_consistency.py`, `fleet_gnss.py` | Angles morts documentés du rejeu et du GNSS | TM-011, TM-013 |
| `src/chergui/forward.py`, `lab/wazuh/ossec.conf` (`<remote>`), `lab/wazuh/chergui-veille.sh` | Seconde écriture réseau du paquet (syslog vers le SIEM, non chiffré) ; garantie « sans perte ni doublon » ; veille du signe de vie | TM-005, TM-010, TM-014 |
| `src/chergui/rules/link_lost.py`, `radio_link.py`, `remote_id.py` | Disponibilité de la liaison et Remote ID : seuils et angles morts | TM-015, TM-016 |

## Notes d'utilisation

Ce modèle est à revoir à chaque phase : l'arrivée des règles et de Wazuh
(phase 2) ajoutera une frontière capteur → SIEM et un nouvel actif (les alertes).
Les hypothèses 1 à 4 n'ont pas encore été validées par le porteur du projet.

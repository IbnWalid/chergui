# Évaluation de Chergui

Mesures du 27/12/2026 avec `chergui bench` (méthode : ADR-0015), seuils **par défaut** des
règles et configuration du labo. **Aucun seuil n'a été changé au vu de ces résultats**, y
compris quand ils sont mauvais.

## À retenir

- Chergui voit bien les anomalies **franches** du labo, et n'a produit aucune fausse alerte
  en 20 min de trafic normal.
- Il **manque** tout ce qui est petit ou bref : c'est le prix de ses seuils.
- CHG-011 se trompe quand le Remote ID a 2 à 3 s de retard à 20 m/s, et se laisse
  **contourner** par un émetteur qui annonce une très mauvaise précision.
- CHG-006 prend un identifiant dupliqué pour un rejeu. Elle se trompe aussi quand le capteur
  **perd des paquets** : une fausse alerte pendant une des deux démos finales, dans la même
  demi-minute que 562 paquets perdus. Le banc ne le voit pas : il lit des fichiers.
- CHG-010 n'a pas été évaluée, et CHG-006 seulement pour ses fausses alertes.

Ces chiffres sont **optimistes** : les règles ont été mises au point dans ce même labo
simulé, avec des anomalies du même genre. Ils ne prédisent pas les performances sur une
vraie flotte.

## 1. Labo simulé, anomalies (0,13 h)

3 drones ArduCopter simulés. Les valeurs diffèrent de celles de la démo, et certaines sont
exprès sous les seuils. Étiquettes tirées des actions, pas des alertes.

| Règle | Événements | Détectés | Rappel | Alertes justes | Fausses | Précision | Faux positifs / h | Délai médian | Délai max |
|---|---|---|---|---|---|---|---|---|---|
| CHG-001 | 1 | 1 | 1,00 | 1 | 0 | 1,00 | 0,00 | 0,0 s | 0,0 s |
| CHG-002 | 1 | 1 | 1,00 | 3 | 0 | 1,00 | 0,00 | 2,1 s | 2,1 s |
| CHG-003 | 14 | 14 | 1,00 | 14 | 0 | 1,00 | 0,00 | 0,0 s | 0,0 s |
| CHG-004 | 11 | 9 | 0,82 | 11 | 0 | 1,00 | 0,00 | 10,0 s | 11,1 s |
| CHG-006 | 0 | 0 | — | 0 | 2 | 0,00 | 15,00 | — | — |
| CHG-007 | 7 | 5 | 0,71 | 9 | 0 | 1,00 | 0,00 | 5,5 s | 5,8 s |
| CHG-008 | 4 | 2 | 0,50 | 2 | 0 | 1,00 | 0,00 | 0,4 s | 0,6 s |
| CHG-009 | 2 | 1 | 0,50 | 2 | 0 | 1,00 | 0,00 | 10,6 s | 10,6 s |
| CHG-011 | 1 | 0 | 0,00 | 0 | 0 | — | 0,00 | — | — |

**Manqué ou faux, et pourquoi**

| Règle | Fait | Raison |
|---|---|---|
| CHG-004, CHG-007 | saut GPS de 15 m, aller et retour | sous 20 m (CHG-004) et 50 m (CHG-007) |
| CHG-007 | altitude GPS fausse de 12 m | sous 20 m |
| CHG-008 | 3 satellites perdus sur 10 dans toute la flotte | seuil : 4 |
| CHG-008 | retour brusque de la flotte à sa vraie position | muette 60 s après une première alerte (`repeat_s`) |
| CHG-009 | drone silencieux 7 s | délai de 10 s |
| CHG-011 | deux drones au même sysid, à 1,2 km | leurs messages alternent : l'écart ne tient jamais 3 s de suite. CHG-002 et CHG-004 les signalent |
| CHG-006 | 2 fausses alertes de rejeu | les deux drones au même sysid ont émis une trame identique, compteur compris. Vraie anomalie, mauvais nom |

Les 10 s de délai de CHG-004 viennent du drone : son estimateur ignore d'abord le GPS
décalé, puis saute dessus. CHG-008 lit le GPS brut et alerte en moins d'une seconde.

## 2. Labo simulé, trafic normal (0,33 h)

20 min, dont 5 min 25 s de vol (décollage, trois points, retour ; 10 m/s, 60 m).

| Règle | Événements | Détectés | Rappel | Alertes justes | Fausses | Précision | Faux positifs / h | Délai médian | Délai max |
|---|---|---|---|---|---|---|---|---|---|
| CHG-003 | 5 | 5 | 1,00 | 7 | 0 | 1,00 | 0,00 | 0,0 s | 0,0 s |

Les ordres de la station officielle ne sont pas signés : CHG-003 les signale, à raison.
Aucune autre règle n'a alerté. **Limite** : zéro fausse alerte en 20 min n'exclut pas un
taux réel d'environ 9 par heure (borne à 95 %, « règle de trois » : 3 / 0,33 h).

## 3. Remote ID synthétique (CHG-011, 0,98 h)

59 vols fabriqués hors ligne avec une graine fixe : 21 fidèles, 38 mensongers.

| Règle | Événements | Détectés | Rappel | Alertes justes | Fausses | Précision | Faux positifs / h | Délai médian | Délai max |
|---|---|---|---|---|---|---|---|---|---|
| CHG-011 | 38 | 27 | 0,71 | 28 | 7 | 0,80 | 7,15 | 3,1 s | 12,1 s |

- **Contournement** : à 500 m d'écart, annoncer une précision de 10 ou 0,5 milles
  nautiques suffit pour ne pas être vu, car la tolérance suit la précision annoncée.
- **Manqués** : décalages de 10 et 20 m, dérive de 1 m/s, position figée à 2 m/s,
  mensonge de 2 s.
- **Fausses alertes** : 7, toutes sur un Remote ID fidèle mais en retard de 2 ou 3 s à
  20 m/s. La règle compense l'écart entre deux réceptions, pas l'âge de la position.
- Le rappel dépend du nombre de petits écarts mis dans le corpus : lire la liste compte
  plus que la moyenne. Le taux par heure aussi, car les cas difficiles y sont surreprésentés.

## 4. Remote ID, traces radio réelles (0,04 h)

Positions de deux captures Wi-Fi Open Drone ID ; télémétrie fabriquée ; décalages de 0,
20, 40, 80 et 500 m.

| Règle | Événements | Détectés | Rappel | Alertes justes | Fausses | Précision | Faux positifs / h | Délai médian | Délai max |
|---|---|---|---|---|---|---|---|---|---|
| CHG-011 | 8 | 4 | 0,50 | 4 | 0 | 1,00 | 0,00 | 3,2 s | 3,2 s |

20 et 40 m sont manqués : l'émetteur annonce une précision de 30 m, donc une tolérance de
60 m. Deux traces de 15 s : trop peu pour un taux de fausses alertes.

## 5. MAVHoney-D46 (CHG-003)

Trafic hostile réel reçu par des pots de miel ; étiquettes des auteurs ; en-têtes supposés
(docs/datasets.md). `cooldown_s: 0` pour juger chaque message.

| Pot de miel | Événements | Détectés | Rappel | Alertes justes | Fausses | Précision |
|---|---|---|---|---|---|---|
| Inde | 20 | 19 | 0,95 | 19 | 4 | 0,83 |
| États-Unis | 1 | 1 | 1,00 | 1 | 0 | 1,00 |
| statique | 0 | 0 | — | 0 | 0 | — |

- **Manqué** : un `COMMAND_LONG` 512 (`REQUEST_MESSAGE`), étiqueté `CONTROL` par les
  auteurs, classé « lecture » par Chergui (ADR-0007).
- **Fausses** : `MISSION_CLEAR_ALL` et `MISSION_COUNT`, étiquetés `RECON` par les auteurs,
  « critiques » pour Chergui. Effacer une mission n'est pas de la reconnaissance, mais
  l'étiquette du jeu est gardée telle quelle.
- 21 événements, venus d'une poignée de sessions : l'échantillon est petit. Les faux positifs
  par heure n'ont pas de sens ici (pas de trafic normal, semaines presque vides).

## Non évalué

| Règle | Raison |
|---|---|
| CHG-006, rejeu réel | Il faudrait injecter des trames : hors charte. Couverte par des tests unitaires et le scénario 5 |
| CHG-010 | Le simulateur n'émet pas de `RADIO_STATUS`, aucun jeu public trouvé |
| CHG-005, CHG-000 | Posture et santé du capteur : pas des événements |

## Refaire les mesures

```bash
D=~/chergui-datasets
# Labo démarré (./lab/up.sh). Drones simulés seulement, environ 30 min.
./benchmark/lab-session.sh anomalies $D/labo && ./benchmark/lab-session.sh normal $D/labo
uv run python benchmark/label.py $D/labo/anomalies.pcap $D/labo/normal.pcap
# Jeux publics : voir docs/datasets.md pour les convertir.
uv run python benchmark/remote_id.py $D/remote-id --tracks $D/converti/odid_*.tlog
uv run chergui bench $D/labo/{anomalies,normal}.yaml
uv run chergui bench $D/remote-id/{synthetique,traces-reelles}.yaml
uv run chergui bench $D/converti/mavhoney-{india,us,static}.yaml
```

Les parties 3 à 5 redonnent exactement ces chiffres. Les parties 1 et 2 demandent un nouvel
enregistrement, dont les chiffres varieront un peu. Captures mesurées ici :

| Capture | SHA-256 | Paquets | Perdus à l'enregistrement |
|---|---|---|---|
| `anomalies.pcap` | `b5e915f73654c35a498474081ea9aecb81ce0b6d45b0e1ebb0ca62ac21562229` | 489 782 | 576 (0,1 %) |
| `normal.pcap` | `dfc27c920e2a923773f9a7a9ec2aa5f9770cf885fb3481353f75931361300d4d` | 1 182 753 | 0 |

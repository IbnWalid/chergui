# ADR-0011 : seuils de CHG-010 « qualité de liaison dégradée » (RADIO_STATUS)

**Statut** : accepté — 2026-12-10

## Contexte

Une liaison de télémétrie qui se dégrade précède souvent sa perte (CHG-009) : distance,
obstacle, antenne mal orientée… ou brouillage. Les radios SiK et compatibles insèrent
dans le flux MAVLink un message `RADIO_STATUS` dès qu'elles voient passer des
`HEARTBEAT` [2]. Ce que dit la spécification [1] :

- `rssi`, `remrssi` : force du signal reçu, localement et à l'autre extrémité, « en
  unités propres à l'appareil » ; 0 à 254, **255 = inconnu** ;
- `noise`, `remnoise` : bruit de fond, mêmes unités, « environ 2 × dB sur les radios
  SiK » ; 255 = inconnu ;
- `rxerrors` : « nombre d'erreurs de réception radio (depuis le démarrage) », sur
  16 bits ; `fixed` : paquets corrigés ; `txbuf` : place libre du tampon d'émission (%).

La documentation ArduPilot des radios SiK [2] donne la **marge de fondu** : « soustraire
`rssi` et `noise`, puis diviser par 2 », en décibels, et précise que « chaque 6 dB de
marge double la portée ». Elle ne donne **aucun seuil recommandé**. Les seuils ci-dessous
sont donc des choix argumentés, à étalonner sur des vols réels, et tous configurables.

## Décision

| Option | Défaut | Justification |
|---|---|---|
| `units_per_db` | 2,0 | Échelle SiK de la marge de fondu [2] ; à adapter pour une autre radio (unités « propres à l'appareil » [1]). |
| `min_margin_db` | 10 dB | Sous 10 dB, un fondu ordinaire (rotation du drone, obstacle, polarisation) suffit à couper la liaison ; 10 dB, c'est aussi moins de 2 doublements de portée de réserve (6 dB par doublement [2]). On retient l'extrémité **la plus faible** (locale ou distante) : c'est elle qui coupe la liaison. |
| `max_errors_per_min` | 30 | Une erreur toutes les 2 s en moyenne sur la fenêtre : au-dessus, les trames perdues se voient dans la télémétrie. Quelques erreurs isolées sont normales sur une liaison radio. |
| `window_s` | 30 s | Taux d'erreurs mesuré sur une fenêtre glissante ; pas de taux tant qu'elle n'est pas remplie à 80 %. |
| `hold_s` | 10 s | Comme CHG-007 : une dégradation brève (un virage) n'est pas une alerte ; une alerte par épisode et par contrôle. |

Règles de lecture : une valeur 255 n'est pas évaluée ; un compteur `rxerrors` qui recule
est un redémarrage de la radio (nouvelle référence), sauf près de 65535 où c'est un tour
de compteur (compté exactement). Niveau 6 : un problème de disponibilité, pas encore une
attaque ; l'alerte décrit l'état, pas la cause.

## Options écartées

- **RSSI absolu** (ex. « sous 190 ») : la documentation SiK donne > 190 pour un essai à
  un mètre [3], pas en vol ; et un signal fort noyé dans un bruit fort reste inutilisable.
  La marge (signal − bruit) mesure ce qui compte.
- **`txbuf`** : un tampon plein signale un débit trop élevé pour la liaison (réglage), pas
  sa qualité radio ; à ajouter plus tard si le besoin se présente.
- **Rattacher l'alerte au drone** : `RADIO_STATUS` est émis par la **radio**, avec sa
  propre identité ; la liaison est désignée par le couple (sysid, compid) de l'émetteur
  du message. Le rattacher à un drone demanderait une déclaration dans la configuration.

## Conséquences

- Testé uniquement sur des trames **fabriquées en mémoire** dans les tests unitaires : le
  simulateur du labo n'a pas de radio, et rien n'est émis sur le réseau du labo.
- Sans horodatage dans le message, les durées se mesurent à l'heure de réception : en
  analyse de fichier, la règle reste muette.
- Un émetteur capable d'injecter des `RADIO_STATUS` peut provoquer de fausses alertes
  (niveau 6) ; s'il n'est pas déclaré, CHG-001 le signale.

## Sources

1. MAVLink, message `RADIO_STATUS` (109) : <https://mavlink.io/en/messages/common.html#RADIO_STATUS>
2. ArduPilot, *SiK Radio — Advanced Configuration* : <https://ardupilot.org/copter/docs/common-3dr-radio-advanced-configuration-and-technical-information.html>
3. ArduPilot, *SiK Telemetry Radio* : <https://ardupilot.org/copter/docs/common-sik-telemetry-radio.html>

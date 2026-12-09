# ADR-0008 : seuils de la cohérence interne d'un drone (CHG-007)

**Statut** : accepté — 2026-12-09

## Contexte

CHG-007 compare la mesure GNSS brute d'un drone (`GPS_RAW_INT`) à des références
qui n'en dépendent pas, ou pas seulement : l'estimation fusionnée de
l'autopilote (`GLOBAL_POSITION_INT`), la vitesse sol estimée (`VFR_HUD`) et
l'altitude barométrique (`SCALED_PRESSURE`). Un leurre GNSS déplace la mesure
brute sans déplacer le baromètre ni, au moins pendant un temps, l'estimation.
Les seuils doivent rester **au-dessus du bruit normal** d'un multirotor civil et
**en dessous** de ce que produit un leurre utile à un attaquant.

## Décisions (valeurs par défaut, réglables par drone de flotte)

| Contrôle | Seuil | Justification |
|---|---|---|
| `position` | 50 m | Erreur horizontale d'un GNSS civil : 2 à 5 m (CEP), 10 à 15 m par mauvaise géométrie (HDOP > 2). Décalage dû à l'écart d'émission des deux messages : à 20 m/s et 4 Hz, ≤ 5 m. 50 m laisse un facteur 3 sur le pire cas normal ; un leurre qui détourne un drone vise des centaines de mètres. |
| `speed` | 5 m/s | Précision de vitesse GNSS : 0,1 à 0,5 m/s. Écart dû au décalage temporel : 5 m/s² × 0,25 s ≈ 1,3 m/s en accélération franche. 5 m/s couvre ces cas avec marge. |
| `altitude` | 20 m | Erreur verticale GNSS ≈ 1,5 × l'horizontale : 5 à 15 m. On compare des **variations** de l'écart GPS − baro (l'altitude-pression dépend de la météo) ; la référence suit l'écart avec une constante de temps de 600 s quand tout est cohérent, pour absorber la dérive météo (≈ 1 hPa/h, soit ≈ 8 m/h), et se fige pendant une divergence. |
| `hold_s` | 5 s | Les transitoires normaux (réinitialisation de l'EKF après un glitch, changement de constellation) durent 1 à 3 s ; les sauts brefs relèvent de CHG-004. Un leurre ou une panne durable dépasse largement 5 s. |
| `max_age_s` | 2 s | Une source plus ancienne n'est pas comparée (flux interrompu, débit faible) : pas d'alerte sur des données périmées. |

Autres choix :

- Évaluation à chaque `GLOBAL_POSITION_INT` (rythme régulier, 4 Hz dans le labo),
  avec la dernière valeur fraîche de chaque autre source.
- Aucun contrôle sans fix 3D, ni sur une position (0, 0).
- Une alerte par épisode et par contrôle ; un nouvel épisode commence quand la
  mesure repasse sous le seuil.
- Sans baromètre publié, l'altitude estimée sert de référence (ArduPilot la cale
  sur le baromètre par défaut, `EK3_SRC1_POSZ = 1`) : moins indépendante, signalée
  par `evidence.altitude_source = "estimate"`.

## Options écartées

- **Comparer à la position estimée seule** : un EKF qui accepte le GPS leurré le
  suit en quelques secondes (constaté dans le labo après un glitch : l'estimation
  saute de 1,1 km en 0,25 s). D'où le baromètre, que le GNSS n'influence pas.
- **Seuils relatifs au HDOP publié** : séduisant, mais un leurre soigné annonce
  justement un excellent HDOP. Le HDOP sert à CHG-008 (brouillage), pas ici.

## Conséquences

- Vérifié dans le labo : 60 s de trafic normal sans alerte ; `SIM_GPS1_ALT_OFS = 60`
  produit une alerte `altitude` au bout de 5 s.
- Limites : un leurre lent et progressif (quelques m/s, altitude cohérente) que
  l'EKF accompagne reste sous les seuils ; un avion rapide ou un drone de course
  demandent des seuils plus larges (options par règle).

## Complément v0.5.1 : horloge du drone

Les durées (`hold_s`, `max_age_s`, adaptation de la référence d'altitude) se mesurent
désormais sur `time_boot_ms`, l'horloge du drone (`GLOBAL_POSITION_INT`,
`SCALED_PRESSURE`), et non plus à l'heure de réception. Raison : en analyse de
fichier, tous les messages ont la même heure de réception ; aucune durée ne
s'écoulait et la règle restait muette. Même choix que CHG-004 (`time_boot_ms`) et
CHG-008 (`time_usec`).

- `GPS_RAW_INT` et `VFR_HUD` prennent la dernière heure du drone connue :
  `GPS_RAW_INT.time_usec` peut être une date UNIX ou un temps depuis le démarrage
  selon l'autopilote, on ne le mélange pas avec `time_boot_ms`.
- Un drone qui publie `time_boot_ms = 0` est mesuré à l'heure de réception ; une
  horloge qui recule de plus d'une seconde signale un redémarrage : état remis à zéro.
- `evidence.clock` indique l'horloge utilisée (`vehicle` ou `reception`).
- Limite : des trames forgées avec un `time_boot_ms` en arrière peuvent remettre
  l'épisode à zéro. Un émetteur capable de forger la position du drone peut de toute
  façon tromper cette règle ; ces trames déclenchent d'abord CHG-001/CHG-002
  (identifiant dupliqué, émetteur inconnu) ou CHG-006 (rejeu).

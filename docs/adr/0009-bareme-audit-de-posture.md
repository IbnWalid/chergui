# ADR-0009 : barème de l'audit de posture (`chergui audit`)

**Statut** : accepté — 2026-12-09

## Contexte

`chergui audit` résume, pour chaque liaison émettrice (sysid/compid), ce qu'un
attaquant présent sur le lien radio ou réseau pourrait exploiter. Une note
lisible (A à E) aide l'exploitant à prioriser ; elle doit rester **explicable
ligne à ligne**, donc simple et additive, plutôt qu'un score opaque.

Contrainte forte : le capteur n'a pas la clé de signature (il est passif et ne
doit pas devenir une cible qui la détient). Il voit qu'un bloc de signature est
**présent**, jamais qu'il est **valide**. Chaque rapport le rappelle.

## Décision

Note sur 100, retraits cumulés, plancher 0 :

| Constat | Retrait | Pourquoi ce poids |
|---|---|---|
| Trames MAVLink 1 sur la liaison | −20 | MAVLink 1 n'a pas de signature : tant qu'il circule, l'usurpation reste possible même si le reste est signé |
| Part de trames non signées | −50 × proportion | Le cœur du risque : une trame non signée peut être forgée ; proportionnel, pour distinguer « presque tout signé » de « rien de signé » |
| Commandes critiques non signées (envoyées ou reçues) | −20 | Armement, mode, mission, paramètres, atterrissage, redémarrage : l'impact direct (ADR-0007) |
| Sinon, commandes de contrôle non signées | −10 | Impact réel mais moindre |
| Signature attendue (`signing_expected`) mais trames non signées | −10 | Écart entre la politique déclarée et la réalité : un défaut de configuration à corriger en priorité |
| Clé déclarée plus vieille que `--max-key-age-days` (90 j) | −10 | Hygiène : une clé ancienne a eu plus d'occasions de fuiter |

Lettres : A ≥ 90, B ≥ 75, C ≥ 60, D ≥ 40, E < 40. Une liaison non signée sans
autre défaut obtient D (50) : c'est volontaire, c'est l'état par défaut d'ArduPilot
et de PX4, et il faut le faire remonter.

Les demandes de lecture non signées (ex. `GET_HOME_POSITION`) sont rapportées pour
information, sans retrait. Les liaisons hors liste blanche sont listées à part et
n'entrent pas dans `worst_grade` : leur problème n'est pas leur posture, c'est
leur présence (CHG-001).

## Options écartées

- **Score pondéré par le volume de trafic** : un drone bavard serait pénalisé pour
  sa télémétrie, sans lien avec le risque.
- **Vérifier la signature avec la clé** : il faudrait confier la clé au capteur,
  qui deviendrait la cible la plus intéressante du réseau. Écarté (TM-009).

## Conséquences

- Le barème est dans le docstring de `chergui/audit.py` et testé (`tests/test_audit.py`).
- Une liaison « A » peut porter des signatures invalides : seule une vérification
  côté drone (rejet des trames mal signées) ferme ce point.

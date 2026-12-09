# ADR-0007 : criticité des commandes et alertes de posture (CHG-003, CHG-005)

**Statut** : accepté — 2026-12-09
**Modifie** : ADR-0004 (une règle peut moduler son niveau ; catégorie d'alerte)

## Contexte

Validation de la phase 2 : sur 10 alertes reçues dans Wazuh, 6 venaient de
CHG-003, dont des `MAV_CMD_GET_HOME_POSITION` que MAVProxy envoie à chaque
connexion. Dans une flotte où la signature n'est pas activée — cas courant —
**chaque** commande déclenchait une alerte de niveau 8. Le message utile (« cette
liaison n'est pas signée ») était noyé dans sa propre répétition, et une
commande d'armement pesait autant qu'une demande de position.

## Décisions

1. **Trois niveaux de criticité** (`src/chergui/criticality.py`) : lecture,
   contrôle, critique (armement, mode, mission, paramètres, atterrissage ou
   retour forcé, redémarrage, terminaison). Les tables sont explicites et
   testées contre le dialecte. Une commande `MAV_CMD` inconnue est classée
   **contrôle** : un oubli dans la table peut créer du bruit, jamais un silence.
2. **Politique déclarée par drone** : `signing_expected` dans la flotte. Ce que la
   flotte *devrait* faire est une donnée de configuration, pas une supposition
   du capteur.
3. **CHG-003** ne garde que contrôle et critique, à un niveau qui croise
   criticité et politique : 6 / 8 sans signature attendue, 10 / 12 avec.
4. **CHG-005 « liaison sans signature »** porte le constat de posture : une
   alerte par liaison déclarée, au plus une fois par heure, avec le bilan de la
   période (trames, part non signée, MAVLink 1, types). Niveau 4, ou 10 si la
   signature est attendue.
5. **Catégorie d'alerte** `detection` / `posture` (champ `rule.category`, ajout
   compatible au format 1). La ligne de base de la démo compte les détections :
   une flotte non signée a, par construction, des alertes de posture.

## Options écartées

- Supprimer CHG-003 quand la signature n'est pas attendue : un changement de mode
  non signé reste un événement à tracer (c'est le scénario 3).
- Anti-répétition plus longue sur CHG-003 seule : réduit le volume, pas la
  confusion entre lecture et armement.
- Classer selon la cible (drone ou station sol) seulement : déjà fait, insuffisant.

## Conséquences

- Positives : GET_HOME_POSITION ne produit plus d'alerte ; un armement non signé
  vers un drone censé signer sort au niveau 12 ; la posture est lisible en une
  alerte par liaison.
- Négatives : la table de criticité est à maintenir (nouvelles commandes
  MAVLink) ; une commande de lecture peut servir de reconnaissance et n'est plus
  signalée (l'audit de posture, tâche C, la compte) ; CHG-005 ne voit que les
  liaisons déclarées (les autres relèvent de CHG-001).

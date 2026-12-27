# ADR-0015 : banc d'évaluation `chergui bench`

**Statut** : accepté — 2026-12-27

## Contexte

Les tests disent si une règle fait ce qu'elle doit. Ils ne disent ni combien d'attaques
elle manque, ni combien de fausses alertes elle produit par heure, ni en combien de temps
elle réagit. Un capteur défendu en entretien doit donner ces chiffres, mauvais compris.

## Options

1. **Compter par message** (chaque trame juste ou fausse) : standard en apprentissage
   automatique, mais sans sens ici. L'anti-répétition regroupe les alertes, et une règle
   comme CHG-009 signale une absence de message.
2. **Compter par événement** : un fait réel, avec un début et une fin, est détecté ou non.
3. Outil externe (scikit-learn…) : une dépendance pour quatre divisions.

## Décision

Option 2, sans dépendance. Un manifeste YAML liste les captures et leurs événements ; le
banc les passe dans le **capteur complet** (décodage, dédoublonnage, moteur,
anti-répétition), à l'heure de capture. Rappel par événement, précision par alerte, faux
positifs par heure de capture, délai depuis le début de l'événement.

Règles de méthode :

- **aucun seuil n'est réglé sur ces données** : le banc ne propose aucun réglage, et
  l'empreinte SHA-256 fige les captures ;
- les étiquettes viennent des **actions** faites dans le labo (`benchmark/label.py`) ou
  des auteurs du jeu, jamais des alertes du capteur ;
- un phénomène réel sous le seuil d'une règle est étiqueté : il compte comme manqué ;
- une alerte avant le début de l'événement est fausse, même à une seconde près ;
- les règles de posture (CHG-005) et de santé (CHG-000) ne décrivent pas un événement :
  elles ne sont pas notées.

## Conséquences

- Une mesure sans dénominateur s'affiche « — » : pas de rappel sans événement.
- Les captures ne sont pas versionnées. Le corpus Remote ID est identique à l'octet près
  d'une machine à l'autre ; les sessions du labo, elles, varient d'un enregistrement à l'autre.
- Le labo a servi au développement des règles : ses résultats restent optimistes.

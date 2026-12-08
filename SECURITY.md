# Politique de sécurité

## Signaler une vulnérabilité

Merci de **ne pas ouvrir de ticket public** pour une vulnérabilité.
Utilisez la fonction « Report a vulnerability » (signalement privé) de l'onglet
*Security* du dépôt GitHub. Indiquez :

- la version ou le commit concerné ;
- les étapes pour reproduire ;
- l'impact estimé.

Un accusé de réception est envoyé sous 7 jours. Le correctif et la
publication sont coordonnés avec la personne qui a fait le signalement.

## Périmètre

Sont dans le périmètre : le code du capteur (`src/chergui/`), le labo
(`lab/`) et la chaîne de vérification (pre-commit, dépendances).

Exemples de problèmes recherchés :

- un chemin par lequel le capteur pourrait **émettre** du trafic MAVLink
  (violation de la charte défensive) ;
- un plantage ou un déni de service du capteur provoqué par une trame
  malformée ;
- une injection dans les alertes JSON (champ non échappé, etc.) ;
- un secret commité par erreur.

## Hors périmètre

Chergui est un outil **défensif**. Les demandes d'ajout de fonctions
offensives (injection, usurpation, brouillage) seront refusées.

# ADR-0001 : ArduPilot SITL (et non PX4) pour le labo

- **Statut** : accepté
- **Date** : 2026-12-09

## Contexte

Le labo doit simuler une petite flotte (3 drones) qui parle MAVLink, pour
produire du trafic réaliste à observer. Contraintes :

- poste WSL2 avec 7 Go de RAM, sans GPU dédié dans WSL ;
- lancement en une commande, reproductible (Docker) ;
- identifiant MAVLink (sysid) réglable par drone, pour le futur scénario
  « identifiant dupliqué » ;
- **signature MAVLink2** utilisable, pour la future règle « commande non signée » ;
- le capteur doit rester compatible avec PX4 et ArduPilot (dialecte `common`).

## Options étudiées

### ArduPilot SITL (ArduCopter)
- **Pour** : simulateur physique intégré, sans Gazebo ni rendu 3D : un binaire
  natif léger par drone. Options en ligne de commande pour tout ce qu'il faut
  (`--sysid`, `--home`, `--serial0 udpclient:…`). Signature MAVLink2 prise en
  charge depuis des années et documentée. Télémétrie émise sans requête d'une
  station sol, ce qui permet un capteur strictement passif.
- **Contre** : compilation longue la première fois (10 à 20 min) ; licence
  GPLv3 (sans impact : Chergui ne redistribue ni le code ni les images).

### PX4 SITL
- **Pour** : très répandu, licence BSD ; mode SIH (simulation sans Gazebo) disponible.
- **Contre** : les outils multi-drones et la documentation reposent surtout
  sur Gazebo, lourd (GPU, RAM) sous WSL2. Le mode SIH est moins documenté pour
  plusieurs instances en conteneurs.

### Jeux de données enregistrés seuls (sans simulateur)
- **Pour** : aucun coût d'exécution.
- **Contre** : pas de trafic vivant, impossible de créer de nouveaux scénarios.
  Reste utile en complément pour les tests unitaires (voir tâche « tests »).

## Décision

Le labo utilise **ArduCopter SITL, tag `Copter-4.7.3`**, compilé depuis les
sources officielles dans une image Docker (tag + SHA vérifiés).

## Conséquences

- **Positives** : 3 drones tiennent dans ~1 Go de RAM ; scénarios de phase 2
  (sysid dupliqué, signature) réalisables par simple configuration SITL,
  conformément à la charte.
- **Négatives** : première construction longue ; un seul autopilote testé en direct.
- **Atténuation** : le capteur ne lit que le dialecte MAVLink `common` ;
  un labo PX4 (SIH) pourra être ajouté plus tard sans toucher au capteur.

## Liens

- ADR-0002 : routage du trafic dans le labo.
- https://ardupilot.org/dev/docs/sitl-simulator-software-in-the-loop.html
- https://ardupilot.org/dev/docs/mavlink-signing.html

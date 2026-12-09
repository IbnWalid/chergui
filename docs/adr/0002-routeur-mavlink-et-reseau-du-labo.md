# ADR-0002 : mavlink-router et réseau Docker isolé pour le labo

- **Statut** : accepté
- **Date** : 2026-12-09

## Contexte

Le capteur doit voir le trafic de toute la flotte sur un seul point d'écoute,
sans jamais émettre, comme une sonde branchée sur le lien radio ou le réseau
d'une station sol. Il faut aussi pouvoir brancher une station sol (QGroundControl,
MAVProxy) pour observer le labo.

## Options étudiées

1. **mavlink-router** (projet de l'organisation MAVLink, C++) : démon léger,
   configuration déclarative, sans interface. Dernier tag `v4`.
2. **MAVProxy** : très complet mais pensé comme station sol (console, modules),
   plus lourd, et il peut émettre des requêtes de flux à la place des drones.
3. **Pas de routeur** (chaque drone envoie directement au capteur) : pas de
   point d'agrégation, et pas de place pour une station sol.

## Décision

- **mavlink-router v4** (tag + SHA vérifiés), compilé depuis les sources.
- Un point d'entrée UDP par drone (en mode Server, mavlink-router ne répond
  qu'au dernier expéditeur d'un port).
- Une sortie UDP vers le capteur (`172.28.0.100:14560`) : le capteur ne fait
  que **recevoir**.
- Un port TCP 5760 publié en **127.0.0.1 uniquement**, pour l'hôte.
- Réseau `labnet` en `internal: true` (pas d'Internet pour les drones) ;
  le routeur seul est aussi sur un réseau ordinaire, car Docker ne publie pas de
  port depuis un réseau interne.
- Conteneurs durcis : utilisateur non-root, `read_only`, `cap_drop: ALL`,
  `no-new-privileges`, limites CPU et mémoire.

## Conséquences

- **Positives** : topologie proche du réel (une sonde passive derrière un
  routeur) ; surface d'exposition minimale.
- **Négatives** : la v4 date de 2022 (la branche principale évolue encore) ;
  IP fixes dans `compose.yaml`.
- **Risque** : sur le port TCP, un client peut envoyer des commandes aux drones
  simulés. Acceptable : uniquement en local et uniquement vers le labo.

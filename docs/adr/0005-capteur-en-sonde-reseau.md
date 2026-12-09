# ADR-0005 : capteur en sonde réseau passive (source `capture:`)

**Statut** : accepté — 2026-12-09
**Complète** : ADR-0002 (le capteur n'est plus un endpoint de mavlink-router dans le labo)

## Contexte

Jusqu'ici le capteur recevait une copie du flux comme un **client** du routeur
(endpoint UDP `172.28.0.100:14560`, ou TCP 5760). En préparant le scénario
« commande non signée » (CHG-003), on a constaté que le capteur ne voyait
**aucune** commande : mavlink-router route chaque message ciblé
(`target_system` ≠ 0) vers le seul lien où il a vu ce sysid. Un client du
routeur ne reçoit donc que la télémétrie et les messages diffusés, jamais une
commande adressée à un drone. Vérification : pendant un `mode GUIDED` envoyé par
MAVProxy, un client TCP n'a reçu de la station sol que des HEARTBEAT.

Or c'est précisément le trafic à surveiller. Et sur un vrai déploiement, un IDS
ne doit pas dépendre de la complaisance du routeur : il se place sur le segment.

## Options

1. **Laisser le capteur client du routeur** : simple, mais aveugle aux commandes.
   Rejeté : CHG-003 serait inutile.
2. **Option `SnifferSysid` de mavlink-router** (tout recopier vers le lien où
   ce sysid est vu) : le routeur n'apprend ce lien que si le renifleur **émet**
   des messages avec ce sysid. Contraire à la charte (le capteur n'émet jamais),
   et cela lierait la détection à un logiciel qu'un attaquant peut contourner
   (lien direct vers un drone). Rejeté.
3. **Capture réseau passive (port miroir, tap)** : le capteur lit les paquets
   du segment, dans les deux sens, sans y participer. Choisi.
4. **libpcap / scapy** : dépendances lourdes (natif ou très large surface).
   Rejeté : une socket `AF_PACKET` de la bibliothèque standard suffit pour UDP/IPv4.

## Décision

- Nouvelle source `capture:INTERFACE:PORTS` (`sources.py`) : socket
  `AF_PACKET, SOCK_DGRAM, ETH_P_ALL` en **réception seule** ; l'analyse IPv4/UDP
  (`udp_payload`) est une fonction pure, testée sans réseau.
  `ETH_P_ALL` (et pas `ETH_P_IP`) est indispensable : Linux ne livre les
  paquets **sortants** qu'aux sockets `ETH_P_ALL` (constaté : avec `ETH_P_IP`,
  la sonde ne voyait que la télémétrie entrante).
- Option `--dedup-window N` : un message diffusé est recopié par le routeur
  vers chaque drone, donc capturé plusieurs fois. Les trames **identiques à
  l'octet près** vues depuis moins de N s sont écartées. Deux envois distincts
  diffèrent au moins par `seq` : ils sont gardés.
- Labo : le service `capteur` partage l'espace réseau du routeur
  (`network_mode: service:router`), ce qui équivaut à un port miroir sur
  l'interface du routeur. Il tourne en root **dans le conteneur** avec la seule
  capacité `NET_RAW` (Docker ne transmet pas les capacités à un utilisateur
  non-root), système de fichiers en lecture seule, `no-new-privileges`.

## Conséquences

- **Positives** : le capteur voit les commandes (CHG-003 fonctionne dans le
  labo) ; le placement ressemble au déploiement réel (tap sur le lien) ; aucune
  dépendance ajoutée ; la propriété passive est renforcée (le routeur ignore
  l'existence du capteur, aucune socket du capteur n'est connue d'un tiers).
- **Négatives** : `CAP_NET_RAW` et root dans le conteneur (surface accrue, TM-009) ;
  sources limitées à UDP/IPv4 non fragmenté (suffisant pour MAVLink) ; Linux
  uniquement ; un rejeu exact dans la fenêtre de dédoublonnage est masqué
  (fenêtre courte : 2 s dans le labo).
- Les sources `udp:` et `tcp:` restent disponibles (rejeu, poste de dev).

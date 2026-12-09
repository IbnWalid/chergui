---
titre: "Chergui 0.5 : écouter une flotte de drones sans jamais lui parler"
date: 2026-12
statut: brouillon
---

# Chergui 0.5 : écouter une flotte de drones sans jamais lui parler

<!-- Visuel d'ouverture : capture du tableau de bord (docs/img/dashboard.png) -->

## Le problème : un protocole conçu pour la confiance

Les autopilotes libres ArduPilot et PX4 parlent **MAVLink**, « un protocole de
messagerie très léger pour communiquer avec des drones », entre une station sol et un
drone comme à bord [1]. Dans le labo du projet, il transporte la télémétrie (position,
batterie, état des capteurs) vers la station sol, et les commandes (changement de mode,
paramètres) dans l'autre sens.

Chaque trame porte l'identifiant de son émetteur, le *sysid*, qui sert à « distinguer
les systèmes sur le réseau » [2] ; la spécification du format ne prévoit aucun moyen de
vérifier qu'il est vrai. C'est le rôle de la **signature**, ajoutée par MAVLink 2 [3] :
13 octets en fin de trame (identifiant de liaison, horodatage, signature de 48 bits
calculée avec une clé secrète partagée) [4]. Elle est facultative : la spécification
demande aux implémentations de pouvoir accepter, selon des règles propres à chaque
système, des trames non signées [4]. Côté ArduPilot, l'exploitant l'active depuis la station sol, en choisissant
la clé à utiliser [5]. Configurer une clé partagée entre chaque drone
et chaque station sol, la renouveler, la conserver hors de portée : c'est du travail
d'exploitation. Dans le labo, où aucune clé n'a été installée, aucune liaison n'est
signée : le capteur le constate pour chacune (CHG-005).

Pour un administrateur réseau, la situation est familière : un protocole sans
authentification par défaut, des équipements difficiles à mettre à jour, et une
équipe qui n'a pas de visibilité sur ce qui circule. On ne répare pas ça en un jour.
En attendant, on peut au moins **voir**.

## L'approche : un capteur passif

Chergui est un capteur de détection d'intrusions pour flottes MAVLink, sur le modèle
d'une sonde réseau. Il écoute le trafic, applique des règles, et produit des alertes
JSON qui partent vers un SIEM (Wazuh dans le labo du projet).

Une règle structure tout le projet : **le capteur n'émet jamais rien vers les
drones**. Pas de commande, pas de réponse, pas de « test actif ». Cette règle n'est pas
qu'une intention : un test analyse l'arbre syntaxique du code et échoue au moindre
appel d'envoi, un hook bloque la même chose à chaque commit, et le capteur abandonne
tous ses privilèges dès que sa capture est ouverte. Un outil de sécurité qui pourrait
piloter la flotte qu'il surveille serait une cible de choix ; celui-ci ne le peut pas.

Le même principe vaut pour les tests. Toutes les anomalies de la démo sont produites
dans un simulateur (ArduPilot SITL) par des paramètres du simulateur ou avec la
station sol standard. Aucun outil du dépôt ne vise un vrai drone.

## L'architecture

Le labo tient dans Docker Compose : trois drones ArduCopter simulés, un routeur
MAVLink qui relaie leur trafic, et le capteur. Celui-ci partage l'interface réseau du
routeur et capture les paquets comme le ferait une sonde sur un port miroir. Il lit,
décode, dédoublonne, et passe chaque message à un moteur de règles.

Deux détails ont demandé plus de travail que prévu.

**Le dédoublonnage.** Dans le labo, le routeur MAVLink recopie chaque message vers
chacun de ses autres destinataires. Vu depuis la sonde, un message diffusé apparaît plusieurs fois, à
l'identique. Or « la même trame, deux fois » est précisément la signature d'un rejeu.
Chergui distingue donc les recopies attendues (une par chemin, depuis le routeur) des
répétitions anormales, qui seules sont examinées par la règle de rejeu. Mesure sur
15 secondes de labo : 4 694 messages, 9 388 recopies attendues, aucune répétition
anormale.

**Les privilèges.** Capturer des paquets exige une capacité Linux (`CAP_NET_RAW`).
Le capteur démarre avec, ouvre sa capture, puis devient un utilisateur ordinaire sans
aucune capacité avant de lire le premier octet. Le conteneur est en lecture seule,
avec des limites de mémoire, de processeur et de nombre de processus.

## Les huit règles

| Règle | Question posée |
|---|---|
| CHG-001 | Cet émetteur fait-il partie de la flotte déclarée ? |
| CHG-002 | Deux émetteurs se font-ils passer pour le même drone ? |
| CHG-003 | Une commande de contrôle ou critique circule-t-elle sans signature ? |
| CHG-004 | La position GPS fait-elle un saut physiquement impossible ? |
| CHG-005 | Cette liaison fonctionne-t-elle sans signature ? (posture) |
| CHG-006 | Cette trame est-elle un rejeu d'une trame déjà vue ? |
| CHG-007 | Le GPS de ce drone contredit-il ses autres capteurs ? |
| CHG-008 | Plusieurs drones ont-ils la même anomalie GNSS au même moment ? |

Les quatre premières sont la base. La version 0.5 ajoute surtout une **vue de
flotte**.

CHG-007 compare, pour un drone, trois sources qui ne devraient pas se contredire : la
position GPS brute, la position estimée par l'autopilote, et l'altitude déduite du
baromètre, que le GNSS n'influence pas. Une divergence brève est normale ; une
divergence qui dure cinq secondes au-delà de seuils justifiés ne l'est pas.

CHG-008 change d'échelle. Un drone dont le GPS saute peut avoir un récepteur
défaillant. Trois drones voisins dont le GPS saute **au même moment, dans la même
direction et de la même distance** subissent un phénomène extérieur. De même, une
chute simultanée du nombre de satellites sur plusieurs appareils signe un brouillage
de la zone. L'alerte nomme les drones touchés, ceux qui ne le sont pas, et la zone.

Deux règles ont été revues pour faire moins de bruit. CHG-003 alertait sur toute
commande non signée, y compris une simple demande de lecture : sur une flotte sans
signature, c'était une alerte par seconde. Les commandes sont maintenant classées
(lecture, contrôle, critique), et seules les deux dernières alertent. Le constat de
fond, « cette liaison n'est pas signée », est devenu CHG-005, une alerte de *posture*
émise au plus une fois par heure. Une alerte qui sonne tout le temps finit ignorée ;
mieux vaut en émettre moins, et des justes.

## Au-delà des alertes : audit et tableau de bord

`chergui audit` observe le trafic pendant une durée donnée et note chaque liaison de
A à E : part de MAVLink 1 (que la signature, propre à MAVLink 2, ne protège pas [3][5]),
part de trames signées,
commandes non signées par criticité, âge de la clé si l'exploitant déclare sa date de
rotation. Chaque rapport rappelle une limite importante : **le capteur n'a pas la
clé** (la signature dépend d'une clé secrète de 32 octets [4]). Il voit qu'une signature est présente, pas qu'elle est valide. Lui confier la
clé en ferait la cible la plus intéressante du réseau.

`chergui dashboard` affiche une carte des drones, la posture de chaque liaison, les
dernières alertes et un indicateur de flotte. Il n'écoute que sur 127.0.0.1, n'accepte
que des lectures, et n'utilise aucune ressource externe. La carte n'a pas de fond de
carte en ligne : chaque tuile téléchargée aurait révélé la zone de vol à un tiers.

## La démo

`./lab/demo.sh` démarre le labo et mesure dix secondes de trafic normal : zéro alerte
de détection attendue. Puis huit scénarios se succèdent, un par comportement : un
quatrième drone simulé qui reprend l'identifiant d'un autre, une station sol non
déclarée, une commande non signée, un glitch GPS du simulateur, un rejeu analysé
**hors ligne** sur un enregistrement (rien n'est réémis sur le réseau), un décalage
d'altitude sur un drone, et deux anomalies simulées sur toute la flotte. Les alertes
arrivent dans Wazuh, chacune avec sa propre règle et son niveau.

<!-- GIF de la démo : docs/img/demo.gif -->

## Les limites, honnêtement

Un capteur passif ne voit que ce qui passe devant lui. Plusieurs angles morts sont
documentés dans le modèle de menaces du projet :

- **Le rejeu d'une trame non signée** reste invisible au-delà de la fenêtre de
  dédoublonnage : rien ne la distingue d'une trame neuve. Pour une trame signée,
  l'horodatage doit croître sur chaque liaison [4] : c'est ce que vérifie CHG-006.
- **Un leurrage GNSS lent et progressif**, que l'autopilote accompagne, reste sous
  les seuils de CHG-007 et ne produit aucun saut pour CHG-004 et CHG-008.
- **Le capteur ne voit pas les signaux GNSS**, seulement ce que le drone en dit.
- **Les seuils** ont été choisis pour des multirotors civils et vérifiés en
  simulation, pas encore sur des vols réels.
- **Le tableau de bord** n'a pas d'authentification : il est réservé à une machine
  dont on maîtrise les utilisateurs.

Aucune de ces règles ne remplace la signature MAVLink. Chergui aide à savoir où on en
est et à voir ce qui se passe en attendant.

## La suite

- Valider les seuils sur des journaux de vols réels publics.
- Persister l'état de la règle de rejeu entre deux redémarrages.
- Étendre l'analyse hors ligne : depuis la 0.5.1, CHG-007 et CHG-008 mesurent le
  temps sur l'horloge des drones et fonctionnent aussi sur un enregistrement.
- Plus tard, une réception radio, toujours passive.

Le code, le labo et les décisions d'architecture sont publics. Chaque choix y est
expliqué, y compris ceux qui ont été écartés.

## Sources

Les affirmations sur le protocole renvoient à la documentation officielle ci-dessous
(consultée le 9 décembre 2026). Les chiffres et comportements sans renvoi sont des
**observations du labo** (simulateur ArduPilot SITL), consignées dans le journal du
projet.

1. MAVLink Developer Guide, introduction : <https://mavlink.io/en/>
2. MAVLink, *Serialization* (champ `sysid`) : <https://mavlink.io/en/guide/serialization.html>
3. MAVLink, *MAVLink 2* : <https://mavlink.io/en/guide/mavlink_2.html>
4. MAVLink, *Message Signing* : <https://mavlink.io/en/guide/message_signing.html>
5. ArduPilot, *MAVLink2 Signing* : <https://ardupilot.org/copter/docs/common-MAVLink2-signing.html>

# ADR-0012 : relais des alertes vers le SIEM, avec stockage sur disque et renvoi

**Statut** : accepté — 2026-12-10

## Contexte

Jusqu'en v0.5, le manager Wazuh lisait directement le fichier d'alertes du capteur
(volume partagé, `localfile`). Deux défauts constatés : les alertes écrites pendant
un arrêt du manager pouvaient être perdues (CHG-005 : 7 écrites, 4 indexées autour
d'un redémarrage), et ce partage de volume n'existe pas dans un vrai déploiement, où
le capteur et le SIEM sont sur des machines différentes. La v0.6 demande : si le SIEM
est injoignable, garder les alertes sur disque (taille maximale configurable) et les
renvoyer dans l'ordre, sans doublon.

## Décision

1. **Le stockage, c'est le fichier d'alertes du capteur.** Le capteur écrit déjà
   chaque alerte sur disque, sans dépendre du réseau. Rien de plus à stocker.
2. **Un relais séparé : `chergui forward`** (service `relais`). Il lit ce fichier en
   lecture seule et transmet chaque ligne à Wazuh en **syslog TCP** (en-tête
   « date hôte chergui: » que le décodeur existant reconnaît). Wazuh reçoit par
   `<remote><connection>syslog</connection>` et n'accepte que l'adresse du relais.
   Le bloc `localfile` est retiré : chaque alerte n'a qu'un chemin, pas de doublon.
3. **Confirmation par l'acquittement TCP.** Après l'envoi, le relais lit sous Linux le
   nombre d'octets non encore acquittés par le destinataire (`TIOCOUTQ`). Il n'avance
   sa position (fichier d'état écrit de façon atomique) que pour les lignes
   entièrement acquittées ; au-delà de 10 s sans acquittement, il ferme la connexion et
   renverra les lignes restantes. Cette fermeture est **brutale** (`SO_LINGER` à 0 :
   RST, file d'envoi effacée) : après un `close()` ordinaire, le noyau continuait de
   retransmettre les octets en attente sur l'ancienne connexion et, au retour du
   réseau, cette copie arrivait en plus du renvoi (doublon constaté au scénario 9). Ordre garanti : une seule connexion, lecture séquentielle.
4. **Taille maximale** (`--max-backlog-bytes`, 10 Mio dans le labo) : si le retard la
   dépasse, les plus anciennes lignes sont abandonnées, comptées dans l'état, et un
   avis `CHG-000` (santé du capteur) part en premier au retour de la liaison.
   Le retard abandonné est parcouru par morceaux de 1 Mio : la mémoire du relais reste
   bornée quelle que soit la durée de la coupure. Une ligne de plus de 1 Mio (aucune
   alerte n'en approche) est abandonnée de même, au lieu de bloquer le relais.
5. Premier démarrage sans état : le relais part de la **fin** du fichier (comme
   `tail -F`, et comme l'ancien `localfile`) ; `--from-start` pour tout transmettre.
   Fichier remplacé (rotation) ou tronqué : relu depuis son début.

## Pourquoi un processus séparé

- **Séparation des rôles** : le capteur garde la capture (`NET_RAW` au démarrage) sur
  le réseau des drones ; le relais, sans aucune capacité ni accès MAVLink, est le seul
  sur le réseau du SIEM. Une compromission de l'un ne donne pas l'autre réseau.
- **Charte** : le relais n'importe ni les sources ni pymavlink (test AST) ; son unique
  écriture réseau est une exception nommée dans `tests/test_charte.py`, comme la
  réponse HTTP du tableau de bord.

## Options écartées

- **Agent Wazuh** sur l'hôte du capteur : la solution de production (chiffrement,
  file d'attente), mais un composant de plus dans le labo et un enrôlement à gérer ;
  recommandé pour un déploiement réel (modèle de menaces, TM-014).
- **Syslog UDP** : aucun acquittement, donc pas de renvoi possible.
- **File d'attente dans le capteur** : mélangerait capture et réseau du SIEM, et ferait
  dépendre l'écriture des alertes de l'état du réseau.
- **Accusé de réception applicatif** : Wazuh n'en propose pas en syslog.

## Conséquences

- « Sans doublon » vaut pour les lignes acquittées. Un arrêt brutal du relais entre
  l'acquittement et l'écriture de l'état (quelques millisecondes) renverrait ce lot.
  Acquitté par la pile TCP de Wazuh ne veut pas dire traité : un arrêt brutal du
  manager juste après peut perdre des lignes. Limites acceptées et documentées.
- **Syslog non chiffré** entre le relais et Wazuh : acceptable dans le labo (réseau
  Docker isolé, port non publié), pas en déploiement réel (TM-014 : TLS).
- Le fichier d'alertes n'est pas tourné par Chergui (comme avant) ; le relais supporte
  une rotation externe (renommage ou troncature).

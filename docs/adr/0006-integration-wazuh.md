# ADR-0006 : intégration Wazuh (labo single-node, collecte par fichier)

**Statut** : accepté — 2026-12-09 ; collecte du labo remplacée par ADR-0012 (v0.6)

> **Complément v0.6** : dans le labo, le manager ne lit plus le fichier d'alertes ;
> le relais `chergui forward` le lui transmet en syslog TCP, avec stockage et renvoi
> (ADR-0012). L'en-tête « chergui: » et le décodeur restent identiques. La lecture par
> fichier (`localfile`) reste valable sur un **agent** Wazuh installé sur l'hôte du capteur.

## Contexte

Les alertes du capteur (JSON Lines, docs/alert-format.md) doivent apparaître dans
un SIEM. Wazuh est demandé par la feuille de route. Il faut décider comment les
alertes y entrent, comment Wazuh les reconnaît, et comment le déployer dans le
labo sans secret dans Git.

## Décisions

1. **Collecte par fichier** : le capteur écrit `alerts.json` dans un volume ; le
   manager le lit en lecture seule (`localfile`). Rejeté : envoi syslog réseau
   par le capteur (le capteur aurait un chemin d'émission, même vers le SIEM ;
   un fichier garde aussi les alertes si Wazuh est arrêté) ; agent Wazuh dans le
   conteneur capteur (image plus lourde, enrôlement à gérer).
2. **Origine par la configuration, pas par le contenu** : `out_format` préfixe la
   ligne par `chergui:` ; le décodeur `chergui` s'accroche à `program_name`.
   Constaté au `wazuh-logtest` : sur une ligne JSON brute, le décodeur `json`
   intégré l'emporte toujours sur un décodeur local, et l'origine ne se
   reconnaîtrait qu'à un champ du JSON.
3. **Une règle Wazuh par règle du capteur**, niveau Wazuh = niveau du capteur ; une
   règle socle (100200, niveau 6) attrape toute alerte non cartographiée.
   Aucune réponse active.
4. **Déploiement** : profil Compose `wazuh` dans le même projet (accès direct au
   volume d'alertes) ; réseau `siem` séparé de `labnet` ; seul le tableau de bord
   est publié, sur 127.0.0.1 ; images épinglées par digest.
5. **Secrets générés localement** (`lab/wazuh/init.sh`) : certificats openssl
   (plutôt que `wazuh-certs-generator`, qui télécharge un script à l'exécution),
   mots de passe aléatoires et empreintes bcrypt, dans des dossiers ignorés par
   Git. Les mots de passe de démonstration publics de Wazuh ne sont jamais
   utilisés. Le tableau de bord génère son `wazuh.yml` depuis l'environnement :
   aucun fichier versionné ne contient de mot de passe.

## Conséquences

- Positives : capteur toujours sans émission ; Wazuh isolé des drones ;
  `git clone` + `./lab/wazuh/up.sh` suffit ; règles réutilisables sur un Wazuh
  existant (`wazuh/README.md`).
- Négatives : ~3 Go de mémoire ; le lien fichier impose que capteur et
  collecteur partagent un disque (en production : agent Wazuh sur l'hôte du
  capteur) ; rotation du fichier d'alertes non gérée (à faire avant production).

# Wazuh dans le labo

Wazuh 4.14.11 en **single-node** (manager, indexeur, tableau de bord), d'après
[wazuh-docker](https://github.com/wazuh/wazuh-docker) : services `wazuh.*` du
profil Compose `wazuh` dans [`../compose.yaml`](../compose.yaml). Le **relais**
(service `relais`, `chergui forward`, ADR-0012) lit le fichier d'alertes du capteur
(volume `chergui-alerts`, lecture seule) et le transmet au manager en syslog TCP
(port 514, réseau `siem`, non publié) ; le manager applique
[le décodeur et les règles Chergui](../../wazuh/).

**Stockage et renvoi** : si Wazuh est arrêté ou injoignable, les alertes restent dans
le fichier du capteur ; le relais les transmet au retour, dans l'ordre et sans doublon
(il n'avance qu'après l'acquittement TCP de chaque ligne). Retard gardé au plus 10 Mio
(`--max-backlog-bytes`) ; au-delà, les plus anciennes sont abandonnées et un avis
`CHG-000` le signale. Suivre le relais : `docker compose -f lab/compose.yaml logs -f relais`.
**Signe de vie** : le capteur écrit un CHG-000 toutes les 30 s (`--heartbeat=30`) ; le
manager lance toutes les 30 s [`chergui-veille.sh`](chergui-veille.sh), qui mesure
l'âge du dernier reçu : au-delà de 90 s, règle **100295** (niveau 12), au plus une fois
toutes les 2 minutes. Elle couvre aussi bien un capteur arrêté qu'un relais ou un réseau
coupé : dans tous les cas, le SIEM ne voit plus le capteur. Attendre une règle :
`./lab/wazuh/wait-rule.sh 100295 2026-12-10T13:00:00Z 180`.
Le syslog n'est **pas chiffré** : acceptable sur ce réseau Docker isolé, à chiffrer
(TLS) en déploiement réel (modèle de menaces, TM-014).

```bash
./lab/up.sh                 # labo (drones, routeur, capteur)
./lab/wazuh/up.sh           # Wazuh : 1re fois, génère certificats et mots de passe
./lab/scenarios/02-station-sol-inconnue.sh   # une alerte, par exemple
./lab/wazuh/check.sh        # décompte des alertes Chergui arrivées dans l'indexeur (tout l'historique)
./lab/wazuh/check.sh --since 2026-12-09T22:00:00Z   # seulement depuis cet instant (UTC)
./lab/wazuh/down.sh         # arrête Wazuh seul ; le labo continue, les données restent
./lab/wazuh/down.sh --reset # arrête Wazuh et SUPPRIME ses volumes (alertes indexées…)
./lab/wazuh/down.sh --reset --dry-run   # montre ce qui serait supprimé, sans rien faire
```

Tableau de bord : <https://127.0.0.1:8443>, utilisateur `admin`, mot de passe
dans `lab/wazuh/secrets/wazuh.env` (`grep INDEXER_PASSWORD lab/wazuh/secrets/wazuh.env`).
Le certificat est signé par l'autorité locale du labo : le navigateur avertit,
c'est attendu. Alertes : menu **Threat Hunting** (ou **Discover**, index
`wazuh-alerts-*`), filtre `rule.groups: chergui`.

Ressources : environ 3 Go de mémoire (indexeur 2 Go dont 1 Go de tas Java,
manager 1,5 Go, tableau de bord 1 Go au plus), 8 Go de disque pour les images.

## vm.max_map_count (WSL2)

L'indexeur (OpenSearch) refuse de démarrer si `vm.max_map_count` < 262144 ;
`lab/wazuh/up.sh` le vérifie et s'arrête avec un message clair.

**Important avec Docker Desktop** : les conteneurs tournent dans la VM de Docker
Desktop, pas dans votre distribution Ubuntu. Vérifier la valeur **vue par les
conteneurs** :

```bash
docker run --rm --entrypoint cat wazuh/wazuh-indexer:4.14.11 /proc/sys/vm/max_map_count
```

Sur la machine de développement : 262144, rien à faire.
Si la valeur est plus basse :

- **Temporaire** (jusqu'au prochain redémarrage de WSL), depuis PowerShell :
  `wsl -d docker-desktop -u root sysctl -w vm.max_map_count=262144`
  (Docker Desktop récent : la distribution peut ne pas être accessible ; utiliser alors la solution durable).
- **Durable** : dans `%UserProfile%\.wslconfig` (Windows), puis `wsl --shutdown`
  et redémarrer Docker Desktop :

  ```ini
  [wsl2]
  kernelCommandLine = "sysctl.vm.max_map_count=262144"
  ```

  Ce paramètre du noyau WSL2 vaut pour toutes les distributions, y compris celle de Docker Desktop.
- Docker Engine installé **dans** Ubuntu (sans Docker Desktop) :
  `sudo sysctl -w vm.max_map_count=262144`, et
  `echo vm.max_map_count=262144 | sudo tee /etc/sysctl.d/99-wazuh.conf` pour le garder.

## Secrets et certificats

`lab/wazuh/init.sh` (appelé par `up.sh`, une seule fois) génère :

- `certs/` : une autorité locale et un certificat par composant (openssl ; la clé
  de l'autorité est supprimée aussitôt) ;
- `secrets/wazuh.env` : mots de passe aléatoires de l'indexeur (`admin`), du
  compte de service du tableau de bord et de l'API (`wazuh-wui`) ;
- `secrets/internal_users.yml` : leurs empreintes bcrypt, calculées par l'outil
  officiel de l'image de l'indexeur.

Rien de cela n'est versionné (`.gitignore`) ; le script n'affiche aucun secret.
Les mots de passe de démonstration publiés par Wazuh ne sont **jamais** utilisés.
Pas de fichier `.env.example` : `secrets/wazuh.env` (variables `INDEXER_PASSWORD`,
`DASHBOARD_PASSWORD`, `API_PASSWORD`) n'est pas à remplir à la main, `init.sh` le
génère avec les empreintes qui vont avec ; un modèle à copier inviterait à des mots de
passe choisis à la main, sans empreintes cohérentes. Le capteur, lui, ne lit aucune
variable d'environnement.
Vider Wazuh sans toucher aux certificats ni aux mots de passe :
`./lab/wazuh/down.sh --reset`, puis `./lab/wazuh/up.sh`. Les volumes supprimés sont
ceux des seuls services Wazuh, lus dans `compose.yaml` ; `chergui-alerts`, partagé avec
le capteur, est toujours conservé. Repartir **tout** de zéro (nouveaux certificats et
mots de passe) : `./lab/wazuh/down.sh --reset`, supprimer `lab/wazuh/certs/` et
`lab/wazuh/secrets/`, relancer `./lab/wazuh/up.sh`.

Les conteneurs de l'indexeur et du tableau de bord tournent sous l'uid 1000. Si le
vôtre est différent (cas courant sur un serveur : 1001), `init.sh` leur donne les trois
clés et le fichier d'empreintes qu'ils lisent, par un conteneur jetable sans réseau :
ni `sudo`, ni droits élargis (mode 0600 conservé).

## Choix (voir ADR-0006)

- Réseau `siem` séparé de `labnet` : Wazuh n'a aucune route vers les drones.
- Seul port publié : le tableau de bord, sur 127.0.0.1. Pas d'enrôlement d'agent
  (1514/1515), pas d'API ni d'indexeur exposés.
- Images épinglées par digest ; détection de vulnérabilités désactivée (inutile
  sans agent, gourmande en téléchargements).

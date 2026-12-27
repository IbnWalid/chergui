# Jeux de données publics

Inventaire du 27/12/2026 pour évaluer Chergui (`chergui bench`). Règle : **licence absente,
floue, ou accès soumis à un compte = non utilisé**. Aucun jeu n'est versionné ici
(`.gitignore`) ; les captures et jeux restent hors du dépôt.

## Utilisés

| Jeu | Source | Licence | Format | Attaques étiquetées | Usage dans Chergui |
|---|---|---|---|---|---|
| **MAVHoney-D46** v1.3.0 | [Zenodo 24287584](https://zenodo.org/records/24287584), md5 `eb13f7cab6280767f421672d87370636` | CC BY 4.0 | CSV : une ligne par message reçu par un pot de miel MAVLink exposé sur Internet (type et charge utile en hexadécimal) | Oui, par message : `RECON`, `CONTROL`, `SCANNER`, `UNKNOWN` | CHG-003 (étiquette `CONTROL`) |
| **Exemples Open Drone ID** | [opendroneid/wireshark-dissector](https://github.com/opendroneid/wireshark-dissector), commit `d12670fede3aa4e336cfa326528782abfc864a10` | Apache-2.0 | `.pcap` et `.pcapng` : Wi-Fi NAN, balise Wi-Fi, Bluetooth 5 | Non | CHG-011 : traces réelles, télémétrie fabriquée |

### Ce que la conversion ne peut pas rendre

- **MAVHoney** : le CSV n'a pas l'en-tête MAVLink. sysid 255, compid 190, version 2 et
  absence de signature sont des **hypothèses** de `benchmark/convert.py`. CHG-001, CHG-002,
  CHG-005 et CHG-006 ne sont donc pas évaluables. Les heures n'ont pas de fuseau : UTC supposé.
- **MAVHoney** : tout le trafic d'un pot de miel est suspect par nature. La précision y
  dépend du choix des auteurs entre `RECON` et `CONTROL`, pas d'un trafic normal.
- **Open Drone ID** : 15 s par capture Wi-Fi. La capture Bluetooth annonce 0/0 (pas de
  position) : convertie, mais inutile pour CHG-011. Ses trames au CRC faux sont écartées.

## Licence claire, mais inutilisables ici

| Jeu | Source | Licence | Pourquoi pas |
|---|---|---|---|
| Journaux de latence de télémétrie | [Zenodo 25165301](https://zenodo.org/records/25165301) | CC BY 4.0 | Mesures de temps, aucune trame |
| uav-pqc, états de liaison | [Zenodo 24592110](https://zenodo.org/records/24592110) | CC BY 4.0 | Une ligne de statistiques par seconde (`NORMAL`, `CONSTRAINED`, `SUSPICIOUS`), aucune trame |
| SignSeam | [Zenodo 22681350](https://zenodo.org/records/22681350) | CC BY 4.0 | Comptes rendus de tests de signature (JSON, journaux), pas de capture |
| SkyMimic | [Zenodo 24223959](https://zenodo.org/records/24223959) | CC BY 4.0 | Aucun trafic de commande MAVLink observé |

## Non utilisés : licence ou accès

| Jeu | Source | Raison |
|---|---|---|
| UAV-NIDD | Figshare 25486462, GitHub CyberSaR-KAUST | Aucune licence indiquée |
| MAVLink Message ID Sequence (GUIDE, HCRL) | GitHub 0pt3ryx/GUIDE | Aucune licence ; identifiants de message seulement |
| UAV_mavlink-network-forensics | GitHub DimuthuWork | Aucune licence |
| UAV Attack Dataset ; HITL DoS et GPS spoofing | IEEE DataPort | CC BY 4.0 annoncé, mais compte obligatoire ; journaux ULOG et CSV, pas des trames |
| SHADOW-GCS | IEEE DataPort | CC BY annoncé, mais abonnement ou compte obligatoire |
| DUDE-IDS | arXiv 2609.19021 | Jeu non publié |
| MUVIDS | article seul | Aucun téléchargement trouvé |

**Aucun jeu étiqueté et sous licence claire de Remote ID usurpé n'a été trouvé** : d'où le
corpus fabriqué hors ligne (`benchmark/remote_id.py`).

## Convertir

Archives téléchargées et décompressées à la main hors du dépôt, ici dans `~/chergui-datasets` :

```bash
D=~/chergui-datasets; mkdir -p $D/converti
for s in india us static; do   # écrit aussi mavhoney-$s.yaml, le manifeste du banc
  uv run python benchmark/convert.py mavhoney $D/mavhoney/x/$s/adaptive_data.csv $D/converti/mavhoney-$s.tlog
done
for f in odid_wifi_sample.pcap odid_wifi_bcn_sample.pcap odid_bt5_lr_sample.pcapng; do
  uv run python benchmark/convert.py odid $D/odid/$f $D/converti/${f%.*}.tlog
done
```

Attributions : MAVHoney-D46 (CC BY 4.0) et échantillons Open Drone ID (Apache-2.0), par
leurs auteurs respectifs, voir les liens ci-dessus.

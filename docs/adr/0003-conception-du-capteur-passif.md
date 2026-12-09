# ADR-0003 : capteur passif par construction, découpage des trames maison

- **Statut** : accepté
- **Date** : 2026-12-09
- **Mise à jour** : 2026-12-09 (phase 2) — champ `signed` renommé `signature_present`
  après la revue de la phase 1 : l'ancien nom laissait croire à une signature vérifiée.

## Contexte

Le capteur lit du trafic MAVLink potentiellement hostile et ne doit **jamais**
émettre (charte). Il doit aussi voir chaque trame : une trame manquée est une
attaque manquée. La feuille de route impose pymavlink.

## Options étudiées

1. **`mavutil.mavlink_connection`** (usage habituel de pymavlink) : gère sockets
   et analyse, mais l'objet sait émettre (`write`, envoi de messages) et peut
   répondre à l'adresse du dernier expéditeur. La passivité ne tiendrait qu'à la
   discipline du code.
2. **Sockets ouvertes par le capteur + analyseur incrémental de pymavlink
   (`parse_buffer`)** : passif, mais un octet parasite 0xFE/0xFD fait avaler
   jusqu'à ~280 octets de trafic réel (mesuré : 13 trames perdues), sans retour
   en arrière.
3. **Sockets ouvertes par le capteur + découpage des trames par le capteur +
   `MAVLink.decode` de pymavlink pour chaque candidat** : passif, et
   resynchronisation octet par octet en cas d'échec.

## Décision

Option 3.

- Les sources (`sources.py`) ne font que `recvfrom` / `recv` / `read`.
- L'objet pymavlink est créé avec `file=None` : aucune sortie, même par erreur.
- Le capteur découpe les trames (`decoder.py`), pymavlink décode et vérifie le
  CRC (avec `crc_extra`). Échec → on avance d'un octet.
- Messages d'identifiant inconnu (CRC invérifiable) : acceptés seulement si
  aucune trame connue valide ne commence à l'intérieur et si la trame suivante
  est valide (profondeur bornée à 8).
- `signature_present` = présence du bloc de signature (drapeau d'en-tête), **pas** sa
  validité : sans clé, rien ne peut être vérifié, et pymavlink répondrait
  toujours `False`.
- Sortie : une ligne JSON par message sur stdout (`timestamp`, `sysid`,
  `compid`, `type`, `signature_present`), bilan sur stderr. Format directement lisible par
  Wazuh (décodeur JSON) ou par `jq`.

## Conséquences

- **Positives** : passivité garantie par la structure du code, pas seulement par
  convention ; résistance mesurée au bruit et aux fausses amorces ; décodeur
  testable sans réseau (octets en entrée, messages en sortie).
- **Négatives** : ~150 lignes de logique de découpage à maintenir ; un message
  inconnu en toute fin de flux ou suivi de bruit est écarté.
- **À surveiller** : `signature_present` ne doit jamais servir de preuve dans une règle
  (voir `docs/threat-model.md`, TM-004).

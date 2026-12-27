# ADR-0014 : captures horodatées pour l'analyse hors ligne et le banc d'évaluation

**Statut** : accepté — 2026-12-27

## Contexte

`file:` ne lisait que des octets bruts, sans heure. CHG-009 (une absence) y était
aveugle, ou mesurait la durée de lecture d'un gros fichier. Un banc d'évaluation a
besoin du temps réel du vol : délais de détection, faux positifs par heure.

## Options

1. **Format propre à Chergui** : libre, mais aucun outil ne l'écrit ni ne l'affiche.
2. **`.pcap`** : heure et chemin réseau de chaque datagramme ; lu par Wireshark.
3. **`.tlog`** : heure de chaque trame ; écrit par toutes les stations sol, sans chemin.

## Décision

Lire `.pcap` **et** `.tlog` (`src/chergui/captures.py`), avec `struct` seul. Le chemin est
nécessaire au dédoublonnage (CHG-006) : les captures du labo sont donc en `.pcap`. Les
convertisseurs de jeux publics écrivent du `.tlog` quand la source n'a pas de chemin.
Le « format de Chergui » est ainsi un format standard, pas un de plus.

- Pendant un silence, un bloc vide par seconde de **capture** fait avancer l'horloge des
  règles, comme en direct. 3 600 au plus par silence.
- Un fichier brut n'a pas d'heure : tous ses messages portent celle de l'ouverture.
- L'heure ne recule jamais : un horodatage plus ancien est ramené au précédent.

## Conséquences

- CHG-009, l'anti-répétition et le dédoublonnage suivent l'heure de capture.
- Non gérés : `.pcapng` (convertir avec `editcap -F pcap`), IPv6, MAVLink sur TCP dans un
  `.pcap`, types de lien autres que Ethernet, IP brut et Linux « cooked ».
- Un silence de plus d'une heure est mesuré juste, mais signalé avec les ticks de sa
  première heure seulement (sans effet sur CHG-009, dont le seuil est de 10 s).

# ADR-0013 : angles morts du capteur face à un émetteur hostile

**Statut** : accepté — 2026-12-26

## Contexte

Une revue du code de la v0.6.0, avant le banc d'essai de la v0.7, a cherché ce qu'un
émetteur hostile pouvait **cacher** au capteur. Cinq défauts ont été reproduits avec
des trames fabriquées en mémoire (`tests/test_blind_spots.py`), sans rien émettre.

## Décision

1. **Un décodeur par liaison** (`StreamDecoder`). Une amorce incomplète est abandonnée
   dès qu'un datagramme de la même liaison se suffit à lui-même, ou après 1 s. Une
   trame réellement coupée entre deux datagrammes reste reconstituée. 256 liaisons au plus.
   Une trame qui finit avec son datagramme est complète : elle sort aussitôt, même si sa
   signature contient un marqueur (0xFD, 0xFE) ou si son message est hors dialecte. Sinon
   elle sortait après sa propre recopie par le routeur, d'où une fausse CHG-006.
2. **Une signature n'est jamais une preuve.** CHG-003 ne se tait devant un bloc de
   signature que si la cible déclare `signing_expected`. Applique enfin l'ADR-0003.
   En diffusion, il faut que **tous** les véhicules l'attendent.
3. **Plafond de 50 alertes par règle et par période**, puis une synthèse, avec un quota
   séparé pour les émetteurs déclarés et les inconnus.
4. **Réassemblage IPv4** en mémoire bornée (64 paquets, 4 Kio, 5 s).
5. **Horodatage de signature en avance de plus d'un jour** : signalé, jamais retenu.

## Conséquences

- Une station sol qui signe vers un drone non déclaré `signing_expected` déclenche
  maintenant CHG-003 : c'est voulu, la configuration de la flotte est à compléter.
- Au-delà du plafond, le détail des alertes est perdu ; seul leur nombre est gardé.

## Limites restantes

- Vers une cible qui attend la signature, un faux bloc reste invisible (sans clé).
- Un attaquant qui usurpe des identifiants **déclarés** partage leur quota.
- Un horodatage forgé en avance de moins d'un jour trompe encore CHG-006.
- Le réassemblage est plus strict que celui d'un noyau Linux (30 s, 64 Kio) : une commande
  noyée dans un datagramme de plus de 4 Kio ou de 64 fragments, ou dont les fragments
  arrivent à plus de 5 s d'écart, échappe encore au capteur. Prix de la mémoire bornée.
- Des paquets peuvent encore se perdre pendant une rafale (tampon plafonné par le noyau,
  `net.core.rmem_max`) ; le capteur les compte et les signale depuis la v0.7 (CHG-000).
- IPv6 n'est pas capturé. Fragments qui se recouvrent : le capteur garde le premier,
  le destinataire peut faire un autre choix.
- Le fichier d'alertes n'a pas de rotation, et le relais abandonne d'abord les alertes
  les plus anciennes, quel que soit leur niveau.

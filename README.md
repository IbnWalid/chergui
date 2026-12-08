# Chergui

Capteur open source de **détection d'intrusions pour flottes de drones MAVLink**
(PX4 / ArduPilot). Chergui écoute passivement le trafic MAVLink, applique des
règles de détection et produit des alertes JSON destinées à Wazuh.

> Le *chergui* est un vent d'est sec qui souffle sur le Maroc : on ne le voit
> pas, mais on le sent passer. Le capteur fait pareil avec le trafic.

**État : phase 1 (laboratoire).** Voir [docs/ROADMAP.md](docs/ROADMAP.md).

## Charte : 100 % défensif

Cette charte n'est pas négociable et s'applique à tout le dépôt.

1. **Le capteur observe et alerte, il n'agit jamais.** Le code de
   `src/chergui/` n'envoie aucun message MAVLink : pas d'armement, de
   changement de mode, de mission ni d'appel `*_send`. Un contrôle automatique
   le vérifie à chaque modification.
2. **Rien d'offensif.** Pas d'outil d'injection, d'usurpation ou de brouillage,
   même « pour tester ».
3. **Anomalies de test = labo uniquement.** Les comportements suspects sont
   produits par la configuration du simulateur (SITL), par exemple un drone
   simulé avec un identifiant dupliqué, ou par le rejeu de jeux de données
   publics. Jamais un outil qui vise un vrai drone.
4. **Radio (plus tard) : réception passive uniquement.**

## Sécurité du dépôt

- Aucun secret dans Git : configuration par variables d'environnement, avec
  un modèle `.env.example` sans valeur réelle dès qu'une variable sensible
  apparaîtra (la phase 1 n'en utilise aucune).
- `pre-commit` lance `gitleaks` (détection de secrets) et `ruff` (style et
  règles de sécurité) avant chaque commit.
- Signaler une vulnérabilité : voir [SECURITY.md](SECURITY.md).

## Développement

Prérequis : [uv](https://docs.astral.sh/uv/) (gère Python 3.12 et les
dépendances).

```bash
uv sync                              # crée .venv et installe les dépendances
uv run pre-commit install            # active les vérifications avant commit
uv run pytest                        # tests
uv run pre-commit run --all-files    # toutes les vérifications
```

## Licence

[Apache-2.0](LICENSE).

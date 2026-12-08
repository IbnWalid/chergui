# Journal de bord

Une entrée par tâche de la feuille de route : ce qui est fait, les choix et
leurs raisons, les dépendances ajoutées, les points à relire.

## 2026-12-09 — Squelette du dépôt

- **Fait** : `pyproject.toml` (structure `src/`, backend `uv_build`, Python ≥ 3.12),
  paquet `chergui` avec une CLI minimale (`chergui --version`), test de fumée,
  pre-commit (gitleaks, ruff, hygiène), README avec la charte, SECURITY.md,
  licence Apache-2.0 (texte officiel, SHA-256 vérifié).
- **Choix** : hooks pre-commit figés par SHA (`autoupdate --freeze`), car un tag
  peut être déplacé. Ruff avec les règles `S` (bandit) et `D` (docstrings) pour
  appliquer la charte « docstrings partout ». Skills tiers de `.claude/` exclus
  du formatage pour les garder identiques à leur source (gitleaks les scanne quand même).
- **Dépendances (dev)** : `pytest` (standard de fait), `ruff` (lint + format en
  un seul outil, remplace flake8/black/isort/bandit), `pre-commit` (exigé par
  CLAUDE.md). Projets très maintenus ; scan supply-chain-guard propre (2 faux
  positifs : `.pth` système d'Ubuntu, hors projet).
- **Outil installé** : uv 0.13.13 n'était pas présent. Installé dans
  `~/.local/bin` depuis la release GitHub officielle, SHA-256 vérifié.
- **À relire** : `.env.example` non créé, car la règle de refus `Read(./.env.*)`
  de `.claude/settings.json` le bloque aussi (aucune variable nécessaire en phase 1).

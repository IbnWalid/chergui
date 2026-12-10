# Image du capteur Chergui (utilisée par le labo : service « capteur »).
# Construction en deux étapes : uv installe les dépendances figées par uv.lock,
# l'image finale ne contient que Python et l'environnement virtuel.

FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dépendances d'abord (couche en cache tant que uv.lock ne change pas)
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
# /var/lib/chergui-relais : état du relais vers le SIEM (chergui forward), dans un
# volume nommé qui hérite à sa création de ce propriétaire.
RUN useradd --uid 1001 --no-create-home --shell /usr/sbin/nologin chergui \
    && install -d -m 0775 -o chergui -g root /var/log/chergui \
    && install -d -m 0700 -o chergui -g root /var/lib/chergui-relais
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER chergui
ENTRYPOINT ["chergui"]
CMD ["listen", "--source", "udp:0.0.0.0:14560"]

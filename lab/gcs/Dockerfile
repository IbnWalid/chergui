# Station sol du labo : MAVProxy (outil standard ArduPilot) en console.
# Sert uniquement aux scénarios de démonstration, contre les drones SIMULÉS du
# réseau interne du labo. Dépendances figées par empreintes (requirements.txt).
FROM python:3.12-slim-bookworm
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --no-deps --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && useradd --uid 1001 --no-create-home --shell /usr/sbin/nologin gcs
USER gcs
# MAVProxy écrit ses journaux (.tlog) et son état dans le dossier courant et HOME.
ENV HOME=/tmp
WORKDIR /tmp
ENTRYPOINT ["mavproxy.py"]

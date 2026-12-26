# Routeur MAVLink : agrège la télémétrie des drones et la redistribue
# (au capteur, et en TCP local pour une station sol en lecture).
# Compilé depuis les sources officielles, tag ET SHA épinglés.

FROM debian:bookworm-slim AS build
ARG ROUTER_TAG=v4
ARG ROUTER_SHA=42529d55b665e0a9a29e424e186f514c56c2e5b5
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates git g++ meson ninja-build pkg-config \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git clone --depth 1 --branch "${ROUTER_TAG}" --recurse-submodules \
        --shallow-submodules https://github.com/mavlink-router/mavlink-router.git \
    && test "$(git -C mavlink-router rev-parse HEAD)" = "${ROUTER_SHA}"
WORKDIR /src/mavlink-router
# Sans lui, aucun client TCP ne reçoit rien sous Ubuntu 24.04 (raison dans le fichier).
COPY tcp-sans-adresse.patch /tmp/
RUN git apply /tmp/tcp-sans-adresse.patch
RUN meson setup build . -Dsystemdsystemunitdir=/tmp && ninja -C build

FROM debian:bookworm-slim
RUN useradd --uid 1001 --create-home --shell /usr/sbin/nologin router
COPY --from=build /src/mavlink-router/build/src/mavlink-routerd /usr/local/bin/mavlink-routerd
COPY main.conf /etc/mavlink-router/main.conf
USER router
ENTRYPOINT ["/usr/local/bin/mavlink-routerd", "-c", "/etc/mavlink-router/main.conf"]

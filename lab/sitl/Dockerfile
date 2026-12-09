# Image du drone simulé : ArduCopter SITL compilé depuis les sources officielles.
# Le tag ET son SHA sont épinglés : si le tag était déplacé, la construction échoue.

# --- Étape 1 : compilation ---------------------------------------------------
FROM debian:bookworm-slim AS build
ARG ARDUPILOT_TAG=Copter-4.7.3
ARG ARDUPILOT_SHA=d9c5097c3d8333435712ffed86bca8ce00c4bb46
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates git g++ make python3 python3-empy python3-future \
        python3-packaging python3-lxml python3-pexpect \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git clone --depth 1 --branch "${ARDUPILOT_TAG}" --recurse-submodules \
        --shallow-submodules https://github.com/ArduPilot/ardupilot.git \
    && test "$(git -C ardupilot rev-parse HEAD)" = "${ARDUPILOT_SHA}"
WORKDIR /src/ardupilot
RUN ./waf configure --board sitl && ./waf copter

# --- Étape 2 : exécution (binaire seul, utilisateur non-root) -----------------
FROM debian:bookworm-slim
RUN useradd --uid 1001 --create-home --shell /usr/sbin/nologin sitl
COPY --from=build /src/ardupilot/build/sitl/bin/arducopter /usr/local/bin/arducopter
COPY --from=build /src/ardupilot/Tools/autotest/default_params/copter.parm /opt/sitl/copter.parm
COPY lab.parm /opt/sitl/lab.parm
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
USER sitl
WORKDIR /home/sitl
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

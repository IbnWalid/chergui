#!/bin/sh
# Lance un drone ArduCopter simulé.
# Variables (définies dans compose.yaml) :
#   SYSID        identifiant MAVLink du drone (SYSID_THISMAV)
#   ROUTER_ADDR  adresse IP:port du routeur MAVLink qui reçoit sa télémétrie
#   HOME         position de départ lat,lon,alt,cap
set -eu
: "${SYSID:?SYSID manquant}"
: "${ROUTER_ADDR:?ROUTER_ADDR manquant}"
: "${HOME_POS:=33.5731,-7.5898,10,0}"
exec arducopter \
    --model quad \
    --speedup 1 \
    --sysid "${SYSID}" \
    --home "${HOME_POS}" \
    --defaults /opt/sitl/copter.parm,/opt/sitl/lab.parm \
    --serial0 "udpclient:${ROUTER_ADDR}"

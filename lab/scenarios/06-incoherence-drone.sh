#!/usr/bin/env bash
# Scénario CHG-007 « cohérence interne » : décalage d'altitude du GPS SIMULÉ du
# drone 2 (SIM_GPS1_ALT_OFS = 60 m) ; son baromètre ne bouge pas. Un seul drone
# est touché : anomalie individuelle, donc pas d'alerte de flotte CHG-008.
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 6 : le GPS simulé du drone 2 annonce 60 m de trop (baromètre inchangé)"
start=$(alert_count)
trap 'set_param 2 SIM_GPS1_ALT_OFS 0' EXIT
set_param 2 SIM_GPS1_ALT_OFS 60
conclude CHG-007 "$start" 30
expect_no_rule CHG-008 "$start"

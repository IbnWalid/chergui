"""Tests de l'étiquetage d'une session du labo (actions et trames fabriquées, sans Docker)."""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent / "benchmark"))
import label


def frame(kind, sysid=255, compid=191, **fields):
    """Message minimal, tel que l'étiqueteur le lit."""
    return SimpleNamespace(
        get_type=lambda: kind,
        get_srcSystem=lambda: sysid,
        get_srcComponent=lambda: compid,
        get_signed=lambda: False,
        **{"target_system": 0, **fields},
    )


def setting(at, name, value, sysid):
    action = {"kind": "setting", "start": at - 3, "end": at + 9, "sysid": sysid}
    return (at, frame("PARAM_SET", param_id=name, param_value=value)), action | {
        "name": name,
        "value": value,
    }


def rules(events):
    return sorted((e["rule"], e.get("sysid")) for e in events)


def test_fleet_glitch_labels_each_drone_and_the_fleet():
    (on, act_on), (off, act_off) = (setting(100, "SIM_GPS1_GLTCH_X", v, 0) for v in (0.5, 0))
    off = (130, off[1])
    act_off |= {"start": 127, "end": 139}
    events = label.action_events([act_on, act_off], [on, off])
    drones = [("CHG-004", s) for s in (1, 2, 3)]
    fleet = [("CHG-008", None)]
    assert rules(events) == sorted(
        [*drones, *drones, *fleet, *fleet, *[("CHG-007", s) for s in (1, 2, 3)]],
        key=lambda x: (x[0], x[1] or 0),
    )
    durable = next(e for e in events if e["rule"] == "CHG-007")
    assert (durable["start"][14:19], durable["end"][14:19]) == ("01:40", "02:25")


def test_small_anomalies_are_labelled_too():
    """Sous le seuil d'une règle, le phénomène reste un événement : il comptera comme manqué."""
    sent, action = setting(100, "SIM_GPS1_NUMSATS", 7, 0)
    assert rules(label.action_events([action], [sent])) == [("CHG-008", None)]
    sent, action = setting(100, "SIM_GPS1_ALT_OFS", 12, 3)
    assert rules(label.action_events([action], [sent])) == [("CHG-007", 3)]


def test_orders_are_grouped_and_queries_ignored():
    frames = [
        (10, frame("COMMAND_LONG", command=512)),  # lecture
        (20, frame("PARAM_SET")),
        (25, frame("SET_MODE", target_system=1)),
        (60, frame("COMMAND_LONG", command=400, target_system=1)),
        (61, frame("COMMAND_LONG", command=400, target_system=255)),  # vers la station
    ]
    first, second = label.order_events(frames)
    assert (first["start"][17:19], first["end"][17:19]) == ("20", "25")
    assert second["start"] == second["end"]

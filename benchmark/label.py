"""Étiquette une session du labo à partir des ACTIONS notées, jamais des alertes (ADR-0015).

L'heure exacte d'un réglage est celle de sa première trame ``PARAM_SET`` dans la capture ;
celle d'une commande non signée, sa trame. Le reste vient du journal des actions.

Une étiquette est posée pour tout phénomène réel que la documentation d'une règle décrit,
même s'il est sous le seuil de la règle : c'est ce qui rend le rappel honnête. Usage ::

    uv run python benchmark/label.py DOSSIER/anomalies.pcap   # écrit anomalies.yaml
"""

import hashlib
import json
import struct
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import yaml

from chergui.captures import read_pcap
from chergui.decoder import FrameDecoder

DRONES = (1, 2, 3)
COOLDOWN_S = 15  # anti-répétition du labo : des commandes plus proches sont un seul événement
SETTLE_S = 15  # durée laissée au simulateur pour répercuter un saut sur sa position estimée
# Ordres qui agissent sur un drone. Liste écrite à part de src/chergui/criticality.py.
ORDERS = {"PARAM_SET", "SET_MODE", "MISSION_COUNT", "MISSION_ITEM", "MISSION_ITEM_INT",
          "MISSION_CLEAR_ALL", "MISSION_SET_CURRENT", "SET_POSITION_TARGET_GLOBAL_INT",
          "SET_POSITION_TARGET_LOCAL_NED", "RC_CHANNELS_OVERRIDE", "MANUAL_CONTROL"}  # fmt: skip
COMMANDS = {"COMMAND_LONG", "COMMAND_INT"}
QUERIES = {410, 510, 512, 519, 520, 521, 528}  # MAV_CMD_GET_* et MAV_CMD_REQUEST_*


def station_frames(path: Path) -> Iterator[tuple[float, object]]:
    """(heure, message) des trames MAVLink2 qui ne viennent pas d'un drone."""
    with path.open("rb") as handle:
        for block in read_pcap(handle):
            if len(block) > 5 and block[0] == 0xFD and block[5] not in DRONES:
                for message in FrameDecoder().feed(bytes(block)):
                    yield block.captured_at.timestamp(), message


def order_events(frames: list[tuple[float, object]]) -> list[dict]:
    """CHG-003 : salves d'ordres non signés vers un drone, par émetteur."""
    bursts: dict[tuple[int, int], list[list[float]]] = {}
    for at, m in frames:
        kind = m.get_type()
        if kind not in ORDERS and not (kind in COMMANDS and m.command not in QUERIES):
            continue
        if m.get_signed() or getattr(m, "target_system", 0) not in (0, *DRONES):
            continue
        spans = bursts.setdefault((m.get_srcSystem(), m.get_srcComponent()), [])
        if spans and at - spans[-1][1] < COOLDOWN_S:
            spans[-1][1] = at
        else:
            spans.append([at, at])
    return [
        event("CHG-003", start, end, sysid, f"ordres non signés de {sysid}/{compid}")
        for (sysid, compid), spans in bursts.items()
        for start, end in spans
    ]


def event(rule: str, start: float, end: float, sysid: int | None, note: str) -> dict:
    """Événement au format du manifeste."""
    times = {
        k: datetime.fromtimestamp(v, UTC).isoformat() for k, v in (("start", start), ("end", end))
    }
    return {"rule": rule, **({} if sysid is None else {"sysid": sysid}), **times, "note": note}


def action_events(actions: list[dict], frames: list[tuple[float, object]]) -> list[dict]:
    """Événements déduits des actions du labo."""
    events = []
    settings = []
    for action in actions:
        if action["kind"] == "setting":
            # param_value est un flottant simple précision.
            value = struct.unpack("<f", struct.pack("<f", action["value"]))[0]
            sent = [
                at
                for at, m in frames
                if m.get_type() == "PARAM_SET"
                and m.param_id == action["name"]
                and m.param_value == value
                and action["start"] <= at <= action["end"]
            ]
            if not sent:
                raise SystemExit(f"réglage absent de la capture : {action}")
            settings.append((sent[0], action))
        elif action["kind"] == "silence":
            seconds = action["end"] - action["start"]
            note = f"drone suspendu {seconds:.0f} s"
            events.append(event("CHG-009", action["start"], action["end"], action["sysid"], note))
        elif action["kind"] == "station":
            seen = [at for at, m in frames if m.get_srcSystem() == action["sysid"]]
            events.append(event("CHG-001", seen[0], seen[-1], action["sysid"], "station inconnue"))
        elif action["kind"] == "duplicate":
            for rule, note in (
                ("CHG-002", "4e drone simulé au même sysid"),
                ("CHG-004", "deux positions à 1,2 km pour un même sysid"),
                ("CHG-011", "Remote ID et télémétrie de deux drones au même sysid"),
            ):
                events.append(event(rule, action["start"], action["end"], action["sysid"], note))
    for index, (at, action) in enumerate(settings):
        name, value, target = action["name"], action["value"], action["sysid"]
        drones = [target] if target else list(DRONES)
        # Un réglage tient jusqu'au suivant du même nom, qui le ramène à la normale.
        until = next((t for t, a in settings[index + 1 :] if a["name"] == name), at)
        what = f"{name} = {value:g}"
        if "GLTCH" in name:
            for sysid in drones:
                events.append(event("CHG-004", at, at + SETTLE_S, sysid, f"saut GPS, {what}"))
                if value:
                    note = f"GPS décalé, {what}"
                    events.append(event("CHG-007", at, until + SETTLE_S, sysid, note))
            if not target:
                events.append(event("CHG-008", at, at + SETTLE_S, None, f"saut de flotte, {what}"))
        elif "ALT_OFS" in name and value:
            events.append(event("CHG-007", at, until + SETTLE_S, target, f"altitude, {what}"))
        elif "NUMSATS" in name and value < 10 and not target:
            events.append(event("CHG-008", at, until, None, f"satellites, {what}"))
    return events


def label(path: Path) -> dict:
    """Entrée ``recordings`` du manifeste pour une session."""
    lines = path.with_suffix(".actions.jsonl").read_text().splitlines()
    frames = list(station_frames(path))
    events = action_events([json.loads(line) for line in lines], frames) + order_events(frames)
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"file": path.name, "sha256": digest, "events": sorted(events, key=lambda e: e["start"])}


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        capture = Path(arg)
        manifest = {
            "name": f"Labo simulé, session « {capture.stem} »",
            "fleet": str(Path(__file__).resolve().parent.parent / "lab" / "fleet.yaml"),
            "dedup_window_s": 2,  # comme le capteur du labo
            "recordings": [label(capture)],
        }
        text = yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False, width=120)
        capture.with_suffix(".yaml").write_text(text)

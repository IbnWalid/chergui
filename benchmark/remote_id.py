"""Corpus Remote ID hors ligne pour CHG-011 : cas fabriqués dans des fichiers, rien d'émis.

Aucun jeu public étiqueté et sous licence claire n'existe pour le Remote ID usurpé
(docs/datasets.md). Ce corpus fabrique donc, avec une graine fixe, des vols d'un drone dont
le Remote ID est fidèle, imprécis, en retard ou mensonger. Il est SYNTHÉTIQUE : il mesure
la logique de la règle, pas le monde réel. Avec ``--tracks``, les positions Remote ID
viennent de vraies captures radio converties (benchmark/convert.py odid) ; seule la
télémétrie est alors fabriquée.

Les cas sont définis par ce qu'ils représentent, sans regarder les seuils de la règle :
les écarts couvrent de 10 m à 5 km sur une échelle régulière. Usage ::

    uv run python benchmark/remote_id.py DOSSIER --tracks odid_*.tlog
"""

import argparse
import hashlib
import math
import random
import struct
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.captures import read_tlog
from chergui.decoder import FrameDecoder

SEED = 20261227
T0 = datetime(2026, 1, 1, tzinfo=UTC)
LAT0, LON0 = 48.0, 2.0
M_PER_DEG = 111_320.0
DURATION_S, START_S, STOP_S = 60, 20, 40
AUTOPILOT, MODULE = 1, 236  # compid de l'autopilote et du module Remote ID
FLEET = {
    "allowed_emitters": [{"name": "drone1", "sysid": 1, "compids": [AUTOPILOT, MODULE]}],
    "alerts": {"cooldown_s": 0},
}


@dataclass(frozen=True)
class Case:
    """Un vol : comportement du drone et de son Remote ID."""

    name: str
    speed: float = 8.0  # m/s
    noise: float = 2.0  # écart type du Remote ID, m
    delay: float = 0.5  # retard du Remote ID, s
    accuracy: int = 11  # MAV_ODID_HOR_ACC annoncé (11 : < 3 m)
    # Mensonge : décalage en mètres selon le temps écoulé depuis START_S, ou None.
    offset: Callable[[float], float] | None = None
    stop: float = STOP_S
    freeze: bool = False  # le Remote ID répète la position de START_S


def cases() -> list[Case]:
    """Tous les cas : fidèles d'abord, mensongers ensuite."""
    out = [Case(f"fidele-{v}ms", speed=v) for v in (0, 3, 8, 12, 16, 20)]
    out += [Case(f"precision-10m-{i}", noise=6, accuracy=10) for i in range(3)]
    out += [Case(f"precision-30m-{i}", noise=18, accuracy=9) for i in range(3)]
    out += [Case(f"precision-inconnue-{i}", noise=6, accuracy=0) for i in range(3)]
    out += [Case(f"retard-{d}s-{v}ms", speed=v, delay=d) for d in (1, 2, 3) for v in (10, 20)]
    for metres in (10, 20, 40, 80, 160, 320, 640, 1280, 5000):
        for speed in (0, 8, 16):
            out.append(Case(f"decale-{metres}m-{speed}ms", speed=speed, offset=_constant(metres)))
    out += [Case(f"derive-{v}ms", offset=lambda t, v=v: v * t) for v in (1, 3, 10)]
    out += [Case(f"fige-{v}ms", speed=v, offset=_constant(0), freeze=True) for v in (2, 8, 16)]
    out += [Case(f"bref-{s}s", offset=_constant(500), stop=START_S + s) for s in (2, 5)]
    # Le menteur annonce aussi une précision très mauvaise, qui élargit la tolérance.
    out += [Case(f"imprecision-annoncee-{a}", offset=_constant(500), accuracy=a) for a in (1, 5, 8)]
    return out


def seeded(name: str) -> random.Random:
    """Générateur propre à un cas : ajouter un cas ne change pas les autres."""
    return random.Random(f"{SEED}-{name}")  # noqa: S311 (corpus reproductible, pas un secret)


def _constant(metres: float) -> Callable[[float], float]:
    return lambda _elapsed: metres


def telemetry(lat: float, lon: float, speed: float, t: float) -> mavlink.MAVLink_message:
    """Position de télémétrie ; le drone vole vers le nord."""
    return mavlink.MAVLink_global_position_int_message(
        int(t * 1000), round(lat * 1e7), round(lon * 1e7), 50_000, 50_000,
        round(speed * 100), 0, 0, 0,
    )  # fmt: skip


def remote_id(lat: float, lon: float, accuracy: int, t: float) -> mavlink.MAVLink_message:
    """Position annoncée par le Remote ID."""
    return mavlink.MAVLink_open_drone_id_location_message(
        0, 0, bytes(20), 2, 0, 0, 0, round(lat * 1e7), round(lon * 1e7),
        50, 50, 0, 50, accuracy, 4, 4, 3, t % 3600, 2,
    )  # fmt: skip


def fly(case: Case, rng: random.Random) -> Iterator[tuple[float, int, mavlink.MAVLink_message]]:
    """(secondes, compid, message) : télémétrie à 4 Hz, Remote ID à 1 Hz."""

    def true_lat(t: float) -> float:
        return LAT0 + case.speed * t / M_PER_DEG

    bearing = rng.uniform(0, 2 * math.pi)
    phase = rng.uniform(0, 0.25)
    for tick in range(DURATION_S * 4):
        t = tick / 4
        noise = rng.gauss(0, 1) / M_PER_DEG  # GPS de l'autopilote : 1 m
        yield t, AUTOPILOT, telemetry(true_lat(t) + noise, LON0, case.speed, t)
        if tick % 4:
            continue
        t += phase
        lying = case.offset is not None and START_S <= t < case.stop
        seen = START_S if lying and case.freeze else max(0.0, t - case.delay)
        shift = case.offset(t - START_S) if lying else 0.0
        north = shift * math.cos(bearing) + rng.gauss(0, case.noise)
        east = shift * math.sin(bearing) + rng.gauss(0, case.noise)
        lat = true_lat(seen) + north / M_PER_DEG
        lon = LON0 + east / (M_PER_DEG * math.cos(math.radians(LAT0)))
        yield t, MODULE, remote_id(lat, lon, case.accuracy, t)


def read_track(path: Path) -> list[tuple[float, float, float, int]]:
    """Vraie trace Remote ID : (secondes, lat, lon, précision annoncée), positions nulles ôtées."""
    track = []
    with path.open("rb") as handle:
        for block in read_tlog(handle):
            for m in FrameDecoder().feed(bytes(block)):
                if m.get_type() == "OPEN_DRONE_ID_LOCATION" and (m.latitude or m.longitude):
                    at = block.captured_at.timestamp()
                    track.append((at, m.latitude / 1e7, m.longitude / 1e7, m.horizontal_accuracy))
    return [(at - track[0][0], *rest) for at, *rest in track]


def follow(
    track: list[tuple[float, float, float, int]], shift_m: float, rng: random.Random
) -> Iterator[tuple[float, int, mavlink.MAVLink_message]]:
    """Vraie trace Remote ID, télémétrie interpolée sur elle ; ``shift_m`` décale la trace."""
    knots = [p for i, p in enumerate(track) if i == 0 or p[1:3] != track[i - 1][1:3]]
    moments = [(k / 4, None) for k in range(int(track[-1][0] * 4) + 1)]
    moments += [(p[0], p) for p in track]
    for t, point in sorted(moments, key=lambda m: (m[0], m[1] is not None)):
        if point is not None:
            yield t, MODULE, remote_id(point[1] + shift_m / M_PER_DEG, point[2], point[3], t)
            continue
        after = next((i for i, k in enumerate(knots) if k[0] >= t), len(knots) - 1)
        a, b = knots[max(after - 1, 0)], knots[after]
        share = min(max((t - a[0]) / (b[0] - a[0]), 0), 1) if b[0] > a[0] else 0
        lat, lon = a[1] + (b[1] - a[1]) * share, a[2] + (b[2] - a[2]) * share
        yield t, AUTOPILOT, telemetry(lat + rng.gauss(0, 1) / M_PER_DEG, lon, 0, t)


def write(path: Path, flight: Iterator[tuple[float, int, mavlink.MAVLink_message]]) -> str:
    """Écrit un vol en ``.tlog`` ; renvoie son empreinte SHA-256."""
    packers = {c: mavlink.MAVLink(None, srcSystem=1, srcComponent=c) for c in (AUTOPILOT, MODULE)}
    base = round(T0.timestamp()) * 1_000_000
    rows = []
    for t, compid, message in sorted(flight, key=lambda f: f[0]):
        frame = message.pack(packers[compid])
        packers[compid].seq = (packers[compid].seq + 1) % 256
        rows.append(struct.pack(">Q", base + round(t * 1e6)) + frame)
    data = b"".join(rows)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def entry(path: Path, digest: str, lie: tuple[float, float] | None, note: str) -> dict:
    """Entrée du manifeste."""
    events = []
    if lie is not None:
        start, end = ((T0 + timedelta(seconds=s)).isoformat() for s in lie)
        events = [{"rule": "CHG-011", "sysid": 1, "start": start, "end": end, "note": note}]
    return {"file": path.name, "sha256": digest, "rules": ["CHG-011"], "events": events}


def generate(folder: Path, tracks: list[Path]) -> list[Path]:
    """Écrit le corpus, la flotte et les manifestes ; renvoie les manifestes."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "fleet.yaml").write_text(yaml.safe_dump(FLEET))
    synthetic, real = [], []
    for case in cases():
        path = folder / f"{case.name}.tlog"
        digest = write(path, fly(case, seeded(case.name)))
        lie = (START_S, case.stop) if case.offset else None
        synthetic.append(entry(path, digest, lie, case.name))
    for source in tracks:
        track = read_track(source)
        if len(track) < 2:
            print(f"{source.name} : aucune position valide (0/0), trace ignorée", file=sys.stderr)
            continue
        for metres in (0, 20, 40, 80, 500):
            path = folder / f"reel-{source.stem}-{metres}m.tlog"
            digest = write(path, follow(track, metres, seeded(path.name)))
            lie = (0, track[-1][0]) if metres else None
            real.append(entry(path, digest, lie, path.stem))
    manifests = []
    for name, title, recordings in (
        ("synthetique", "Remote ID synthétique (CHG-011)", synthetic),
        ("traces-reelles", "Remote ID : traces radio réelles, télémétrie fabriquée", real),
    ):
        if recordings:
            manifest = folder / f"{name}.yaml"
            data = {"name": title, "fleet": "fleet.yaml", "grace_s": 5, "recordings": recordings}
            manifest.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
            manifests.append(manifest)
    return manifests


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--tracks", nargs="*", type=Path, default=[])
    args = parser.parse_args(argv)
    for manifest in generate(args.folder, args.tracks):
        print(manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

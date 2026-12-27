"""Banc d'évaluation : compare les alertes de Chergui à des captures étiquetées (ADR-0015).

Commande ``chergui bench MANIFESTE…``. Un manifeste YAML décrit des captures horodatées
(``.pcap``, ``.tlog``) et les **événements** réels qu'elles contiennent ::

    name: exemple
    fleet: fleet.yaml          # configuration du capteur, relative au manifeste
    dedup_window_s: 2          # comme --dedup-window (0 par défaut)
    grace_s: 15                # une alerte peut suivre la fin de l'événement
    recordings:
      - file: vol.pcap
        sha256: …              # facultatif, vérifié s'il est présent
        rules: [CHG-004]       # règles évaluées (défaut : toutes sauf posture et santé)
        events:
          - {rule: CHG-004, sysid: 1, start: 2026-01-02T03:04:05Z, end: …, note: …}

Définitions, par règle :

- **rappel** : événements détectés / événements. Détecté = au moins une alerte de la même
  règle (et du même sysid s'il est donné) entre ``start`` et ``end + grace_s``. Une alerte
  ne valide qu'un événement, le dernier commencé ;
- **précision** : alertes tombées dans un événement / alertes émises ;
- **faux positifs par heure** : les autres alertes / durée des captures évaluées ;
- **délai** : de ``start`` à la première alerte juste (médiane et maximum).

Le banc lit et compte. Il ne règle aucun seuil et n'écrit que son rapport.
"""

import hashlib
import io
import json
import statistics
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from chergui.config import ConfigError, load_config, take_options
from chergui.engine import RuleEngine
from chergui.rules import RULES, build_rules
from chergui.sensor import SensorStats, watch
from chergui.sources import SourceSpec, iter_chunks

DEFAULT_GRACE_S = 15.0
RULE_IDS = frozenset(rule.id for rule in RULES.values())
MANIFEST_KEYS = {"name", "description", "fleet", "dedup_window_s", "grace_s", "recordings"}
RECORDING_KEYS = {"file", "sha256", "rules", "events", "note"}
EVENT_KEYS = {"rule", "sysid", "start", "end", "note"}


class BenchError(ValueError):
    """Manifeste ou capture inutilisable ; le message dit pourquoi."""


@dataclass(frozen=True)
class Event:
    """Fait réel que la règle ``rule`` devrait signaler."""

    rule: str
    start: datetime
    end: datetime
    sysid: int | None = None
    note: str = ""

    def covers(self, alert: dict[str, Any], grace: timedelta) -> bool:
        """Indique si une alerte (format JSON) correspond à cet événement."""
        at = datetime.fromisoformat(alert["timestamp"])
        # Les alertes sont datées à la milliseconde (tronquée) : même précision ici.
        start = self.start - timedelta(milliseconds=1)
        return (
            alert["rule"]["id"] == self.rule
            and (self.sysid is None or alert["sysid"] == self.sysid)
            and start <= at <= self.end + grace
        )


@dataclass(frozen=True)
class Recording:
    """Capture étiquetée."""

    path: Path
    events: tuple[Event, ...]
    rules: frozenset[str] | None = None  # None : toutes les règles de détection
    sha256: str | None = None


@dataclass(frozen=True)
class Manifest:
    """Jeu d'évaluation : captures, étiquettes et configuration du capteur."""

    name: str
    fleet: Path
    recordings: tuple[Recording, ...]
    dedup_window_s: float = 0.0
    grace_s: float = DEFAULT_GRACE_S


@dataclass
class RuleScore:
    """Décomptes d'une règle, cumulables d'une capture à l'autre."""

    events: int = 0
    detected: int = 0
    true_alerts: int = 0
    false_alerts: int = 0
    hours: float = 0.0
    delays_s: list[float] = field(default_factory=list)

    def add(self, other: "RuleScore") -> None:
        """Ajoute les décomptes d'une autre capture."""
        self.events += other.events
        self.detected += other.detected
        self.true_alerts += other.true_alerts
        self.false_alerts += other.false_alerts
        self.hours += other.hours
        self.delays_s += other.delays_s

    def to_dict(self) -> dict[str, Any]:
        """Décomptes et mesures ; ``None`` quand une mesure n'a pas de sens (0 / 0)."""
        alerts = self.true_alerts + self.false_alerts
        return {
            "events": self.events,
            "detected": self.detected,
            "recall": self.detected / self.events if self.events else None,
            "true_alerts": self.true_alerts,
            "false_alerts": self.false_alerts,
            "precision": self.true_alerts / alerts if alerts else None,
            "hours": round(self.hours, 4),
            "false_per_hour": self.false_alerts / self.hours if self.hours else None,
            "delay_median_s": statistics.median(self.delays_s) if self.delays_s else None,
            "delay_max_s": max(self.delays_s) if self.delays_s else None,
        }


def load_manifest(path: str | Path) -> Manifest:
    """Lit et valide un manifeste ; lève :class:`BenchError` s'il est inutilisable."""
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise BenchError(f"{path} : {error}") from error
    _check_keys(data, MANIFEST_KEYS, {"name", "fleet", "recordings"}, str(path))
    try:
        numbers = take_options(
            {k: data[k] for k in ("dedup_window_s", "grace_s") if k in data},
            {"dedup_window_s": (float, 0.0), "grace_s": (float, DEFAULT_GRACE_S)},
            str(path),
        )
    except ConfigError as error:
        raise BenchError(str(error)) from error
    if min(numbers.values()) < 0:
        raise BenchError(f"{path} : dedup_window_s et grace_s doivent être ≥ 0")
    if not isinstance(data["recordings"], list) or not data["recordings"]:
        raise BenchError(f"{path} : « recordings » doit être une liste non vide")
    recordings = tuple(
        _parse_recording(item, path.parent, f"{path} : recordings[{i}]")
        for i, item in enumerate(data["recordings"])
    )
    return Manifest(str(data["name"]), path.parent / str(data["fleet"]), recordings, **numbers)


def _parse_recording(item: object, base: Path, where: str) -> Recording:
    _check_keys(item, RECORDING_KEYS, {"file"}, where)
    events = []
    for index, raw in enumerate(item.get("events") or []):
        spot = f"{where}.events[{index}]"
        _check_keys(raw, EVENT_KEYS, {"rule", "start", "end"}, spot)
        start, end = _moment(raw["start"], spot), _moment(raw["end"], spot)
        if end < start:
            raise BenchError(f"{spot} : « end » précède « start »")
        sysid = raw.get("sysid")
        if sysid is not None and type(sysid) is not int:
            raise BenchError(f"{spot} : « sysid » doit être un entier, reçu {sysid!r}")
        events.append(Event(str(raw["rule"]), start, end, sysid, str(raw.get("note", ""))))
    rules = frozenset(map(str, item["rules"])) if item.get("rules") else None
    # Une faute de frappe compterait en silence comme un événement manqué.
    if unknown := sorted(({e.rule for e in events} | (rules or set())) - RULE_IDS):
        raise BenchError(f"{where} : règle inconnue {unknown}")
    outside = {e.rule for e in events} - (rules or {e.rule for e in events})
    if outside:
        raise BenchError(f"{where} : événements de règles non évaluées {sorted(outside)}")
    return Recording(base / str(item["file"]), tuple(events), rules, item.get("sha256"))


def _check_keys(item: object, allowed: set[str], required: set[str], where: str) -> None:
    if not isinstance(item, dict):
        raise BenchError(f"{where} : dictionnaire attendu")
    if unknown := sorted(set(item) - allowed):
        raise BenchError(f"{where} : clé(s) inconnue(s) {unknown}")
    if missing := sorted(required - set(item)):
        raise BenchError(f"{where} : clé(s) absente(s) {missing}")


def _moment(value: object, where: str) -> datetime:
    try:
        moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError as error:
        raise BenchError(f"{where} : date ISO 8601 attendue, reçu {value!r}") from error
    if moment.tzinfo is None:
        raise BenchError(f"{where} : fuseau horaire manquant dans {value!r}")
    return moment


def replay(recording: Recording, manifest: Manifest) -> tuple[list[dict[str, Any]], float]:
    """Passe une capture dans le capteur complet ; renvoie (alertes, durée en heures)."""
    path = recording.path
    if recording.sha256 is not None:
        try:
            with path.open("rb") as handle:
                found = hashlib.file_digest(handle, "sha256").hexdigest()
        except OSError as error:
            raise BenchError(f"{path} : {error}") from error
        if found != recording.sha256:
            raise BenchError(f"{path} : empreinte SHA-256 différente de celle du manifeste")
    if path.suffix not in (".pcap", ".tlog"):
        raise BenchError(f"{path} : capture horodatée attendue (.pcap ou .tlog)")
    try:
        fleet = load_config(manifest.fleet)
    except ConfigError as error:
        raise BenchError(str(error)) from error
    first = last = None

    def timed() -> Iterator[bytes]:
        nonlocal first, last
        for chunk in iter_chunks(SourceSpec("file", str(path))):
            last = chunk.captured_at
            first = first or last
            yield chunk

    out = io.StringIO()
    engine = RuleEngine(build_rules(fleet), fleet.cooldown_s)
    try:
        watch(timed(), engine, [out], stats=SensorStats(), dedup_window_s=manifest.dedup_window_s)
    except OSError as error:
        raise BenchError(f"{path} : {error}") from error
    if first is None:
        raise BenchError(f"{path} : aucune trame exploitable")
    alerts = [json.loads(line) for line in out.getvalue().splitlines()]
    return alerts, (last - first).total_seconds() / 3600


def score(
    alerts: list[dict[str, Any]], recording: Recording, hours: float, grace_s: float
) -> tuple[dict[str, RuleScore], list[dict[str, Any]], list[Event]]:
    """Compare les alertes aux étiquettes ; renvoie (scores, fausses alertes, manqués)."""
    grace = timedelta(seconds=grace_s)
    kept = [
        a
        for a in alerts
        if a["rule"]["category"] == "detection"
        and (recording.rules is None or a["rule"]["id"] in recording.rules)
    ]
    names = {a["rule"]["id"] for a in kept} | {e.rule for e in recording.events}
    scores = {name: RuleScore(hours=hours) for name in sorted(names | (recording.rules or set()))}
    false_alerts = []
    hits: dict[int, list[datetime]] = {}  # indice de l'événement → heures de ses alertes
    for alert in kept:
        # Une alerte ne valide qu'UN événement, le dernier commencé : l'alerte du retour à
        # la normale ne doit pas faire croire que l'aller avait été vu.
        covering = [i for i, e in enumerate(recording.events) if e.covers(alert, grace)]
        entry = scores[alert["rule"]["id"]]
        if covering:
            entry.true_alerts += 1
            latest = max(covering, key=lambda i: recording.events[i].start)
            hits.setdefault(latest, []).append(datetime.fromisoformat(alert["timestamp"]))
        else:
            entry.false_alerts += 1
            false_alerts.append(alert)
    missed = []
    for index, event in enumerate(recording.events):
        entry = scores[event.rule]
        entry.events += 1
        if index in hits:
            entry.detected += 1
            entry.delays_s.append(max(0.0, (min(hits[index]) - event.start).total_seconds()))
        else:
            missed.append(event)
    return scores, false_alerts, missed


def evaluate(manifest: Manifest) -> dict[str, Any]:
    """Évalue toutes les captures d'un manifeste et renvoie le rapport (JSON)."""
    results = []
    for recording in manifest.recordings:
        alerts, hours = replay(recording, manifest)
        results.append((recording, hours, *score(alerts, recording, hours, manifest.grace_s)))
    # Une règle évaluée sans aucune alerte ni événement dans une capture y compte quand
    # même ses heures : l'ignorer gonflerait le taux de faux positifs.
    everywhere = set().union(*(scores for _r, _h, scores, _f, _m in results))
    totals = {name: RuleScore() for name in sorted(everywhere)}
    for recording, hours, scores, _false, _missed in results:
        for name, total in totals.items():
            if name in scores:
                total.add(scores[name])
            elif recording.rules is None:
                total.hours += hours
    return {
        "name": manifest.name,
        "grace_s": manifest.grace_s,
        "hours": round(sum(hours for _r, hours, *_rest in results), 4),
        "rules": {name: total.to_dict() for name, total in totals.items()},
        "recordings": [
            {
                "file": recording.path.name,
                "hours": round(hours, 4),
                "rules": {name: s.to_dict() for name, s in scores.items()},
                "false_alerts": [
                    {
                        "timestamp": a["timestamp"],
                        "rule": a["rule"]["id"],
                        "sysid": a["sysid"],
                        "description": a["description"],
                    }
                    for a in false_alerts
                ],
                "missed": [
                    {
                        "start": e.start.isoformat(timespec="milliseconds"),
                        "rule": e.rule,
                        "sysid": e.sysid,
                        "note": e.note,
                    }
                    for e in missed
                ],
            }
            for recording, hours, scores, false_alerts, missed in results
        ],
    }


def _number(value: float | None, digits: int = 2, suffix: str = "") -> str:
    return "—" if value is None else f"{value:.{digits}f}{suffix}".replace(".", ",")


def to_markdown(report: dict[str, Any]) -> str:
    """Rapport lisible : un tableau par règle, puis ce qui a été manqué ou signalé à tort."""
    lines = [
        f"## {report['name']}",
        "",
        f"{len(report['recordings'])} capture(s), {_number(report['hours'])} h ; "
        f"tolérance après la fin d'un événement : {report['grace_s']:g} s.",
        "",
        "| Règle | Événements | Détectés | Rappel | Alertes justes | Fausses | Précision "
        "| Faux positifs / h | Délai médian | Délai max |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, r in report["rules"].items():
        lines.append(
            f"| {name} | {r['events']} | {r['detected']} | {_number(r['recall'])} "
            f"| {r['true_alerts']} | {r['false_alerts']} | {_number(r['precision'])} "
            f"| {_number(r['false_per_hour'])} | {_number(r['delay_median_s'], 1, ' s')} "
            f"| {_number(r['delay_max_s'], 1, ' s')} |"
        )
    missed = [(rec["file"], m) for rec in report["recordings"] for m in rec["missed"]]
    wrong = [(rec["file"], a) for rec in report["recordings"] for a in rec["false_alerts"]]
    if missed:
        lines += ["", f"Événements manqués ({len(missed)}) :", ""]
        lines += [
            f"- `{file}` {m['rule']}"
            + (f" sysid {m['sysid']}" if m["sysid"] is not None else "")
            + (f" : {m['note']}" if m["note"] else "")
            for file, m in missed
        ]
    if wrong:
        lines += ["", f"Fausses alertes ({len(wrong)}) :", ""]
        lines += [f"- `{file}` {a['rule']} : {a['description']}" for file, a in wrong]
    return "\n".join(lines) + "\n"

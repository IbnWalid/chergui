"""Audit de posture MAVLink (``chergui audit``) : rapport par liaison, JSON et Markdown.

L'audit observe le trafic pendant une durée donnée et dresse, pour chaque liaison
émettrice (couple sysid/compid), le bilan de ce qu'un attaquant présent sur le
lien pourrait exploiter : trames MAVLink 1 (jamais signables), trames non
signées, commandes non signées par criticité (``chergui.criticality``), et âge
de la clé de signature si l'exploitant déclare sa date de rotation.

Ce que l'audit ne sait pas faire, et le dit dans chaque rapport : le capteur n'a
pas la clé. « Signée » signifie « porte un bloc de signature », jamais « signature
valide ».

Note de posture par liaison (sur 100, lettre A à E), barème explicite (ADR-0009) :

- trames MAVLink 1 : −20 (la signature est impossible sur ces trames) ;
- part de trames non signées : −50 × proportion ;
- commandes critiques non signées (envoyées ou reçues) : −20 ; de contrôle : −10 ;
- signature attendue (``signing_expected``) mais trames non signées : −10 ;
- clé plus ancienne que ``max_key_age_days`` : −10.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import FleetConfig
from chergui.criticality import CONTROL, CRITICAL, LEVELS, READ, criticality
from chergui.decoder import has_signature, mavlink_version, signature_info

KEY_DISCLAIMER = (
    "Le capteur n'a pas la clé de signature : « signée » signifie qu'un bloc de "
    "signature est présent, pas qu'il est valide. La validité ne se vérifie que sur le "
    "drone ou avec la clé."
)
GRADES = ((90, "A"), (75, "B"), (60, "C"), (40, "D"), (0, "E"))


@dataclass
class _Link:
    """Compteurs d'une liaison émettrice."""

    frames: int = 0
    mavlink1: int = 0
    signed: int = 0
    link_ids: set = field(default_factory=set)
    types: Counter = field(default_factory=Counter)
    sent_unsigned: Counter = field(default_factory=Counter)
    received_unsigned: Counter = field(default_factory=Counter)
    first_seen: datetime | None = None
    last_seen: datetime | None = None


class Auditor:
    """Accumule les observations puis produit le rapport de posture."""

    def __init__(self, fleet: FleetConfig, max_key_age_days: int = 90) -> None:
        """Prépare l'audit pour une flotte déclarée."""
        self.fleet = fleet
        self.max_key_age_days = max_key_age_days
        self._links: dict[tuple[int, int], _Link] = {}
        self.started: datetime | None = None
        self.ended: datetime | None = None

    def observe(self, message: mavlink.MAVLink_message, received_at: datetime) -> None:
        """Prend en compte un message reçu."""
        self.started = self.started or received_at
        self.ended = received_at
        key = (message.get_srcSystem(), message.get_srcComponent())
        link = self._links.setdefault(key, _Link(first_seen=received_at))
        link.last_seen = received_at
        link.frames += 1
        link.types[message.get_type()] += 1
        if mavlink_version(message) == 1:
            link.mavlink1 += 1
        signed = has_signature(message)
        if signed:
            link.signed += 1
            info = signature_info(message)
            if info is not None:
                link.link_ids.add(info[0])
        level = criticality(message)
        if level is None or signed:
            return
        link.sent_unsigned[level] += 1
        target = getattr(message, "target_system", getattr(message, "target", None))
        for (sysid, _compid), other in self._links.items():
            if sysid == target and sysid not in self.fleet.ground_station_sysids:
                other.received_unsigned[level] += 1
                break

    def report(self, today: date | None = None) -> dict[str, Any]:
        """Renvoie le rapport complet (dictionnaire sérialisable en JSON)."""
        today = today or (self.ended.date() if self.ended else date.today())
        links = [self._link_report(key, link, today) for key, link in sorted(self._links.items())]
        duration = (
            (self.ended - self.started).total_seconds() if self.started and self.ended else 0.0
        )
        scores = [entry["posture"]["score"] for entry in links if entry["declared"]]
        return {
            "report": "chergui-audit",
            "format_version": 1,
            "observed_from": self.started.isoformat(timespec="seconds") if self.started else None,
            "observed_to": self.ended.isoformat(timespec="seconds") if self.ended else None,
            "duration_s": round(duration, 1),
            "key_disclaimer": KEY_DISCLAIMER,
            "fleet": {
                "links": len(links),
                "declared_links": sum(1 for entry in links if entry["declared"]),
                "undeclared_links": [
                    f"{entry['sysid']}/{entry['compid']}"
                    for entry in links
                    if not entry["declared"]
                ],
                "worst_grade": _grade(min(scores)) if scores else None,
            },
            "links": links,
        }

    def _link_report(self, key: tuple[int, int], link: _Link, today: date) -> dict[str, Any]:
        sysid, compid = key
        emitter = self.fleet.emitter(sysid)
        declared = self.fleet.is_allowed(sysid, compid)
        unsigned = link.frames - link.signed
        expected = bool(emitter and emitter.signing_expected)
        key_info = _key_age(emitter, today, self.max_key_age_days)
        score, findings, advice = self._score(key, link, unsigned, expected, key_info)
        return {
            "sysid": sysid,
            "compid": compid,
            "name": emitter.name if emitter else None,
            "role": emitter.role if emitter else None,
            "declared": declared,
            "frames": link.frames,
            "mavlink1_ratio": _ratio(link.mavlink1, link.frames),
            "mavlink2_ratio": _ratio(link.frames - link.mavlink1, link.frames),
            "signed_ratio": _ratio(link.signed, link.frames),
            "signing_expected": expected,
            "link_ids": sorted(link.link_ids),
            "unsigned_commands_sent": {level: link.sent_unsigned[level] for level in LEVELS},
            "unsigned_commands_received": {
                level: link.received_unsigned[level] for level in LEVELS
            },
            "signing_key": key_info,
            "top_types": dict(link.types.most_common(5)),
            "posture": {"score": score, "grade": _grade(score), "findings": findings},
            "recommendations": advice,
        }

    def _score(self, key, link, unsigned, expected, key_info):
        score = 100.0
        findings, advice = [], []
        if not self.fleet.is_allowed(*key):
            findings.append("liaison absente de la liste blanche de la flotte")
            advice.append(
                "Identifier cet émetteur ; s'il est légitime, le déclarer dans la flotte."
            )
        if link.mavlink1:
            score -= 20
            findings.append(f"{link.mavlink1} trame(s) MAVLink 1 : signature impossible")
            advice.append("Passer la liaison en MAVLink 2 (ex. ArduPilot : SERIALn_PROTOCOL = 2).")
        if unsigned:
            score -= 50 * unsigned / link.frames
            findings.append(f"{unsigned} trame(s) sur {link.frames} sans signature")
            advice.append(
                "Activer la signature MAVLink 2 sur le drone et la station sol, avec une clé "
                "propre à la flotte (ArduPilot : commande « signing » de MAVProxy, ou Mission "
                "Planner)."
            )
        commands = link.sent_unsigned + link.received_unsigned
        if commands[CRITICAL]:
            score -= 20
            findings.append(f"{commands[CRITICAL]} commande(s) critique(s) non signée(s)")
        elif commands[CONTROL]:
            score -= 10
            findings.append(f"{commands[CONTROL]} commande(s) de contrôle non signée(s)")
        if commands[READ]:
            findings.append(f"{commands[READ]} demande(s) de lecture non signée(s) (information)")
        if expected and unsigned:
            score -= 10
            findings.append("signature attendue par la flotte, mais trames non signées")
            advice.append(
                "Vérifier la configuration de signature : la politique n'est pas appliquée."
            )
        if key_info["status"] == "too_old":
            score -= 10
            findings.append(f"clé de signature âgée de {key_info['age_days']} jours")
            advice.append("Renouveler la clé de signature et mettre à jour signing_key_rotated.")
        elif key_info["status"] == "unknown" and link.signed:
            advice.append("Déclarer la date de rotation de la clé (signing_key_rotated).")
        return max(0, round(score)), findings, advice


def _key_age(emitter, today: date, max_days: int) -> dict[str, Any]:
    """Âge de la clé déclaré par l'exploitant (le capteur, lui, ne voit pas la clé)."""
    rotated = emitter.signing_key_rotated if emitter else None
    if rotated is None:
        return {"rotated": None, "age_days": None, "status": "unknown"}
    age = (today - rotated).days
    return {
        "rotated": rotated.isoformat(),
        "age_days": age,
        "max_age_days": max_days,
        "status": "too_old" if age > max_days else "ok",
    }


def _ratio(part: int, total: int) -> float:
    return round(part / total, 3) if total else 0.0


def _grade(score: float) -> str:
    return next(letter for floor, letter in GRADES if score >= floor)


def to_markdown(report: dict[str, Any]) -> str:
    """Met le rapport en forme pour un lecteur humain (Markdown)."""
    lines = [
        "# Audit de posture MAVLink (Chergui)",
        "",
        f"Observation : {report['observed_from']} → {report['observed_to']} "
        f"({report['duration_s']} s), {report['fleet']['links']} liaison(s).",
        "",
        f"> {report['key_disclaimer']}",
        "",
        "| Liaison | Nom | Note | Trames | MAVLink 2 | Signées | link_id | "
        "Commandes non signées (lecture / contrôle / critique) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for link in report["links"]:
        sent, received = link["unsigned_commands_sent"], link["unsigned_commands_received"]
        commands = " / ".join(str(sent[level] + received[level]) for level in LEVELS)
        lines.append(
            f"| {link['sysid']}/{link['compid']} | {link['name'] or '(inconnu)'} | "
            f"{link['posture']['grade']} ({link['posture']['score']}) | {link['frames']} | "
            f"{link['mavlink2_ratio']:.0%} | {link['signed_ratio']:.0%} | "
            f"{', '.join(map(str, link['link_ids'])) or '—'} | {commands} |"
        )
    if report["fleet"]["undeclared_links"]:
        lines += [
            "",
            "**Liaisons non déclarées** : " + ", ".join(report["fleet"]["undeclared_links"]),
        ]
    lines += ["", "## Détail par liaison"]
    for link in report["links"]:
        key = link["signing_key"]
        expected = "oui" if link["signing_expected"] else "non"
        key_text = (
            f"clé tournée le {key['rotated']} ({key['age_days']} jours)"
            if key["rotated"]
            else "date de rotation de la clé non déclarée"
        )
        lines += [
            "",
            f"### {link['name'] or 'inconnu'} — sysid {link['sysid']} / compid {link['compid']} "
            f"— note {link['posture']['grade']} ({link['posture']['score']}/100)",
            "",
            f"- Signature attendue par la flotte : {expected} ; {key_text}.",
        ]
        lines += [f"- Constat : {finding}." for finding in link["posture"]["findings"]]
        lines += [f"- Recommandation : {advice}" for advice in link["recommendations"]]
    return "\n".join(lines) + "\n"

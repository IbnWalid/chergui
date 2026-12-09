"""Configuration de la flotte (YAML) : émetteurs autorisés et réglages des règles.

Exemple (voir lab/fleet.yaml) ::

    allowed_emitters:
      - {name: drone1, sysid: 1, compids: [1], signing_expected: true}
      - {name: station-sol, sysid: 255, compids: [190], role: ground_station}
    alerts:
      cooldown_s: 60
    rules:
      gps_jump: {max_speed_mps: 50}

La validation est stricte : une clé inconnue est une erreur. Une faute de frappe
(« cooldown_sec ») ne doit pas désactiver un réglage en silence.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

TOP_LEVEL_KEYS = {"allowed_emitters", "alerts", "rules"}
DEFAULT_COOLDOWN_S = 60.0
ROLES = {"vehicle", "ground_station"}


class ConfigError(ValueError):
    """Configuration invalide ; le message dit quoi corriger."""


@dataclass(frozen=True)
class Emitter:
    """Émetteur autorisé : un sysid et ses composants (compid) légitimes."""

    name: str
    sysid: int
    compids: frozenset[int]
    # « vehicle » (par défaut) ou « ground_station » : sert à savoir dans quel sens
    # va un message (une commande vise un véhicule, pas une station sol).
    role: str = "vehicle"
    # La signature MAVLink2 est-elle censée être activée sur cette liaison ?
    # Rend plus graves CHG-003 (commande non signée) et CHG-005 (liaison sans signature).
    signing_expected: bool = False
    # Date de la dernière rotation de la clé de signature, si l'exploitant la déclare
    # (le capteur n'a pas la clé : il ne peut que rapporter son âge, chergui audit).
    signing_key_rotated: date | None = None


@dataclass(frozen=True)
class FleetConfig:
    """Configuration complète, validée."""

    emitters: tuple[Emitter, ...]
    cooldown_s: float = DEFAULT_COOLDOWN_S
    # Une section par règle (nom → options), validée par la règle elle-même.
    rules: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    def is_allowed(self, sysid: int, compid: int) -> bool:
        """Indique si le couple (sysid, compid) figure dans la liste blanche."""
        return any(e.sysid == sysid and compid in e.compids for e in self.emitters)

    @property
    def ground_station_sysids(self) -> frozenset[int]:
        """Renvoie les sysid déclarés comme stations sol."""
        return frozenset(e.sysid for e in self.emitters if e.role == "ground_station")

    def emitter(self, sysid: int) -> Emitter | None:
        """Renvoie l'émetteur déclaré pour un sysid, ou None s'il est inconnu."""
        return next((e for e in self.emitters if e.sysid == sysid), None)

    def signing_expected(self, sysid: int | None) -> bool:
        """Indique si la signature est attendue pour ce sysid (inconnu : non)."""
        emitter = self.emitter(sysid) if sysid is not None else None
        return emitter is not None and emitter.signing_expected

    def emitter_name(self, sysid: int) -> str | None:
        """Renvoie le nom déclaré pour un sysid, ou None s'il est inconnu."""
        return next((e.name for e in self.emitters if e.sysid == sysid), None)


def load_config(path: str | Path) -> FleetConfig:
    """Lit et valide un fichier YAML de configuration."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise ConfigError(f"lecture impossible de {path} : {error}") from error
    except yaml.YAMLError as error:
        raise ConfigError(f"YAML invalide dans {path} : {error}") from error
    return parse_config(data)


def parse_config(data: object) -> FleetConfig:
    """Valide une configuration déjà chargée (dictionnaire) et la convertit."""
    if not isinstance(data, dict):
        raise ConfigError("la configuration doit être un dictionnaire YAML")
    _reject_unknown(data, TOP_LEVEL_KEYS, "racine")
    emitters = _parse_emitters(data.get("allowed_emitters"))
    alerts = data.get("alerts") or {}
    if not isinstance(alerts, dict):
        raise ConfigError("« alerts » doit être un dictionnaire")
    cooldown = take_options(alerts, {"cooldown_s": (float, DEFAULT_COOLDOWN_S)}, "alerts")[
        "cooldown_s"
    ]
    if cooldown < 0:
        raise ConfigError("alerts.cooldown_s doit être positif ou nul")
    rules = data.get("rules") or {}
    if not isinstance(rules, dict) or not all(isinstance(v, dict | None) for v in rules.values()):
        raise ConfigError("« rules » doit associer à chaque règle un dictionnaire d'options")
    return FleetConfig(emitters, cooldown, {name: (opts or {}) for name, opts in rules.items()})


def take_options(
    options: Mapping[str, Any], schema: Mapping[str, tuple[type, Any]], where: str
) -> dict[str, Any]:
    """Valide des options selon un schéma ``nom → (type, valeur par défaut)``.

    Les entiers sont acceptés là où un flottant est attendu. Lève ``ConfigError``
    pour une clé inconnue ou un type incorrect.
    """
    _reject_unknown(options, set(schema), where)
    result = {}
    for name, (expected, default) in schema.items():
        value = options.get(name, default)
        if expected is float and isinstance(value, int) and not isinstance(value, bool):
            value = float(value)
        if not isinstance(value, expected) or (expected is not bool and isinstance(value, bool)):
            raise ConfigError(f"{where}.{name} : {expected.__name__} attendu, reçu {value!r}")
        result[name] = value
    return result


def _parse_emitters(raw: object) -> tuple[Emitter, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("« allowed_emitters » doit être une liste non vide")
    emitters = []
    seen = set()
    for index, item in enumerate(raw):
        where = f"allowed_emitters[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} doit être un dictionnaire")
        _reject_unknown(
            item,
            {"name", "sysid", "compids", "role", "signing_expected", "signing_key_rotated"},
            where,
        )
        rotated = item.get("signing_key_rotated")
        if rotated is not None and (not isinstance(rotated, date) or hasattr(rotated, "hour")):
            raise ConfigError(f"{where}.signing_key_rotated : date AAAA-MM-JJ attendue")
        signing_expected = item.get("signing_expected", False)
        if not isinstance(signing_expected, bool):
            raise ConfigError(f"{where}.signing_expected : true ou false attendu")
        name, sysid, compids = item.get("name"), item.get("sysid"), item.get("compids")
        role = item.get("role", "vehicle")
        if role not in ROLES:
            raise ConfigError(f"{where}.role : {sorted(ROLES)} attendu, reçu {role!r}")
        if not isinstance(name, str) or not name:
            raise ConfigError(f"{where}.name : texte non vide attendu")
        if not _is_byte(sysid) or sysid == 0:
            raise ConfigError(f"{where}.sysid : entier 1-255 attendu, reçu {sysid!r}")
        if not isinstance(compids, list) or not compids or not all(_is_byte(c) for c in compids):
            raise ConfigError(f"{where}.compids : liste d'entiers 0-255 attendue")
        if sysid in seen:
            raise ConfigError(f"{where} : sysid {sysid} déclaré deux fois")
        seen.add(sysid)
        emitters.append(Emitter(name, sysid, frozenset(compids), role, signing_expected, rotated))
    return tuple(emitters)


def _is_byte(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 255


def _reject_unknown(mapping: Mapping[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        raise ConfigError(f"{where} : clé(s) inconnue(s) {unknown} ; attendues : {sorted(allowed)}")

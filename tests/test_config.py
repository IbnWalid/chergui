"""Tests de la configuration de la flotte (YAML, validation stricte)."""

from pathlib import Path

import pytest

from chergui.config import ConfigError, load_config, parse_config, take_options

REPO = Path(__file__).parent.parent

VALID = {
    "allowed_emitters": [
        {"name": "drone1", "sysid": 1, "compids": [1]},
        {"name": "gcs", "sysid": 255, "compids": [190, 230], "role": "ground_station"},
    ],
    "alerts": {"cooldown_s": 30},
    "rules": {"exemple": {"seuil": 3}},
}


def test_parse_valid_config():
    config = parse_config(VALID)
    assert config.cooldown_s == 30.0
    assert config.is_allowed(1, 1)
    assert config.is_allowed(255, 230)
    assert not config.is_allowed(1, 2)
    assert not config.is_allowed(4, 1)
    assert config.emitter_name(255) == "gcs"
    assert config.ground_station_sysids == {255}
    assert config.rules == {"exemple": {"seuil": 3}}


def test_lab_config_is_valid():
    config = load_config(REPO / "lab" / "fleet.yaml")
    assert {e.sysid for e in config.emitters} == {1, 2, 3, 255}


def test_defaults_when_optional_sections_missing():
    config = parse_config({"allowed_emitters": VALID["allowed_emitters"]})
    assert config.cooldown_s == 60.0
    assert config.rules == {}


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "dictionnaire"),
        ({"allowed_emitters": []}, "liste non vide"),
        ({**VALID, "alertes": {}}, "clé(s) inconnue(s)"),
        ({**VALID, "alerts": {"cooldown_sec": 5}}, "clé(s) inconnue(s)"),
        ({**VALID, "alerts": {"cooldown_s": -1}}, "positif"),
        ({**VALID, "alerts": {"cooldown_s": "60"}}, "float attendu"),
        ({"allowed_emitters": [{"name": "x", "sysid": 0, "compids": [1]}]}, "sysid"),
        ({"allowed_emitters": [{"name": "x", "sysid": 300, "compids": [1]}]}, "sysid"),
        ({"allowed_emitters": [{"name": "x", "sysid": True, "compids": [1]}]}, "sysid"),
        ({"allowed_emitters": [{"name": "x", "sysid": 1, "compids": []}]}, "compids"),
        ({"allowed_emitters": [{"name": "x", "sysid": 1, "compids": [256]}]}, "compids"),
        ({"allowed_emitters": [{"name": "", "sysid": 1, "compids": [1]}]}, "name"),
        ({"allowed_emitters": [{"name": "x", "sysid": 1, "compid": [1]}]}, "clé(s) inconnue(s)"),
        (
            {
                "allowed_emitters": [
                    {"name": "a", "sysid": 1, "compids": [1]},
                    {"name": "b", "sysid": 1, "compids": [2]},
                ]
            },
            "deux fois",
        ),
        ({**VALID, "rules": {"exemple": 3}}, "dictionnaire d'options"),
        ({"allowed_emitters": [{"name": "x", "sysid": 1, "compids": [1], "role": "gcs"}]}, "role"),
    ],
)
def test_invalid_configs_are_rejected_with_clear_message(data, message):
    with pytest.raises(ConfigError, match=message.replace("(", r"\(").replace(")", r"\)")):
        parse_config(data)


def test_load_config_reports_yaml_errors(tmp_path):
    path = tmp_path / "flotte.yaml"
    path.write_text("allowed_emitters: [\n")
    with pytest.raises(ConfigError, match="YAML invalide"):
        load_config(path)


def test_load_config_refuses_python_objects(tmp_path):
    """safe_load : un fichier YAML ne peut pas instancier d'objet Python."""
    path = tmp_path / "flotte.yaml"
    path.write_text("!!python/object/apply:os.system ['echo pirate']\n")
    with pytest.raises(ConfigError, match="YAML invalide"):
        load_config(path)


def test_take_options_accepts_int_for_float_and_rejects_bool():
    assert take_options({"x": 3}, {"x": (float, 1.0)}, "r") == {"x": 3.0}
    with pytest.raises(ConfigError):
        take_options({"x": True}, {"x": (float, 1.0)}, "r")
    with pytest.raises(ConfigError):
        take_options({"x": True}, {"x": (int, 1)}, "r")


def test_signing_key_rotation_date():
    from datetime import date

    import yaml

    data = yaml.safe_load(
        "allowed_emitters:\n"
        "  - {name: d1, sysid: 1, compids: [1], signing_key_rotated: 2026-10-01}\n"
    )
    assert parse_config(data).emitters[0].signing_key_rotated == date(2026, 10, 1)
    data["allowed_emitters"][0]["signing_key_rotated"] = "hier"
    with pytest.raises(ConfigError, match="signing_key_rotated"):
        parse_config(data)

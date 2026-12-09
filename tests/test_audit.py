"""Tests de l'audit de posture (``chergui audit``) : compteurs, note, rapports."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME
from pymavlink.dialects.v10 import ardupilotmega as mavlink1
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.audit import KEY_DISCLAIMER, Auditor, to_markdown
from chergui.cli import main
from chergui.config import load_config, parse_config
from chergui.decoder import FrameDecoder

REPO = Path(__file__).parent.parent
RECORDING = REPO / "tests/data/sitl_3drones_10s.bin"


def fleet(**drone1):
    """Flotte : drone1 (options passées en argument) et une station sol 255/190."""
    return parse_config(
        {
            "allowed_emitters": [
                {"name": "drone1", "sysid": 1, "compids": [1], **drone1},
                {"name": "sol", "sysid": 255, "compids": [190], "role": "ground_station"},
            ]
        }
    )


def frames(sysid, compid, messages, *, signed=False, link_id=0, v1=False):
    """Octets de ``messages`` émis par sysid/compid (MAVLink 1, 2 ou 2 signé)."""
    dialect = mavlink1 if v1 else mavlink
    packer = dialect.MAVLink(None, srcSystem=sysid, srcComponent=compid)
    if signed:
        packer.signing.secret_key = bytes(32)  # clé factice des tests
        packer.signing.sign_outgoing = True
        packer.signing.link_id = link_id
        packer.signing.timestamp = 1
    return b"".join(m.pack(packer) for m in messages)


def heartbeat(dialect=mavlink):
    return dialect.MAVLink_heartbeat_message(2, 3, 0, 0, 3, 3)


def change_speed():
    # MAV_CMD_DO_CHANGE_SPEED : commande de contrôle (DO_SET_MODE serait critique)
    return mavlink.MAVLink_command_long_message(1, 1, 178, 0, 1, 4, -1, 0, 0, 0, 0)


def arm():
    return mavlink.MAVLink_command_long_message(1, 1, 400, 0, 1, 0, 0, 0, 0, 0, 0)


def home_request():
    return mavlink.MAVLink_command_long_message(1, 1, 410, 0, 0, 0, 0, 0, 0, 0, 0)


def audit(data, config=None, **kwargs):
    auditor = Auditor(config or fleet(), **kwargs)
    for i, message in enumerate(FrameDecoder().feed(data)):
        auditor.observe(message, FIXED_TIME + timedelta(seconds=i / 10))
    return auditor.report(today=date(2026, 12, 9))


def link(report, sysid, compid):
    return next(x for x in report["links"] if (x["sysid"], x["compid"]) == (sysid, compid))


def test_signed_mavlink2_link_gets_an_a():
    report = audit(frames(1, 1, [heartbeat()] * 10, signed=True, link_id=3))
    drone = link(report, 1, 1)
    assert (drone["signed_ratio"], drone["mavlink2_ratio"], drone["link_ids"]) == (1.0, 1.0, [3])
    assert drone["posture"] == {"score": 100, "grade": "A", "findings": []}
    assert drone["recommendations"] == [
        "Déclarer la date de rotation de la clé (signing_key_rotated)."
    ]


def test_mavlink1_and_unsigned_link_is_penalised():
    data = frames(1, 1, [heartbeat(mavlink1)] * 5, v1=True) + frames(1, 1, [heartbeat()] * 5)
    drone = link(audit(data), 1, 1)
    assert (drone["mavlink1_ratio"], drone["signed_ratio"]) == (0.5, 0.0)
    assert drone["posture"]["score"] == 30  # 100 − 20 (MAVLink 1) − 50 (tout non signé)
    assert drone["posture"]["grade"] == "E"
    assert any("MAVLink 2" in advice for advice in drone["recommendations"])


def test_unsigned_commands_by_criticality_sent_and_received():
    data = frames(1, 1, [heartbeat()], signed=True) + frames(
        255, 190, [home_request(), change_speed(), arm(), arm()]
    )
    report = audit(data)
    station, drone = link(report, 255, 190), link(report, 1, 1)
    assert station["unsigned_commands_sent"] == {"read": 1, "control": 1, "critical": 2}
    assert drone["unsigned_commands_received"] == {"read": 1, "control": 1, "critical": 2}
    assert "2 commande(s) critique(s) non signée(s)" in drone["posture"]["findings"]
    assert drone["posture"]["score"] == 80  # signé à 100 %, mais commandes critiques reçues


def test_signing_expected_but_absent():
    drone = link(audit(frames(1, 1, [heartbeat()] * 4), fleet(signing_expected=True)), 1, 1)
    assert drone["signing_expected"] is True
    assert drone["posture"]["score"] == 40  # 100 − 50 − 10


@pytest.mark.parametrize(
    ("rotated", "status", "score"),
    [(date(2026, 11, 1), "ok", 100), (date(2026, 1, 1), "too_old", 90)],
)
def test_declared_key_age(rotated, status, score):
    data = frames(1, 1, [heartbeat()] * 4, signed=True)
    drone = link(audit(data, fleet(signing_key_rotated=rotated)), 1, 1)
    assert drone["signing_key"]["status"] == status
    assert drone["signing_key"]["age_days"] == (date(2026, 12, 9) - rotated).days
    assert drone["posture"]["score"] == score


def test_undeclared_link_is_flagged():
    report = audit(frames(1, 1, [heartbeat()], signed=True) + frames(42, 1, [heartbeat()]))
    assert report["fleet"]["undeclared_links"] == ["42/1"]
    assert not link(report, 42, 1)["declared"]
    assert report["fleet"]["worst_grade"] == "A"  # seules les liaisons déclarées sont notées


def test_report_states_that_the_sensor_has_no_key():
    report = audit(frames(1, 1, [heartbeat()]))
    assert report["key_disclaimer"] == KEY_DISCLAIMER
    assert KEY_DISCLAIMER in to_markdown(report)


def test_markdown_has_one_row_and_one_section_per_link():
    text = to_markdown(audit(frames(1, 1, [heartbeat()]) + frames(255, 190, [change_speed()])))
    assert "| 1/1 | drone1 |" in text and "| 255/190 | sol |" in text
    assert text.count("\n### ") == 2


def test_cli_audit_on_a_recording(tmp_path, capsys):
    output = tmp_path / "audit.json"
    code = main(
        [
            "audit",
            "--source",
            f"file:{RECORDING}",
            "--config",
            str(REPO / "lab/fleet.yaml"),
            "--duration",
            "0",
            "--format",
            "json",
            "--output",
            str(output),
        ]
    )
    assert code == 0
    report = json.loads(output.read_text())
    assert [(x["sysid"], x["compid"]) for x in report["links"]] == [(1, 1), (2, 1), (3, 1)]
    assert all(x["frames"] > 400 and x["signed_ratio"] == 0.0 for x in report["links"])
    assert capsys.readouterr().out == ""


def test_cli_audit_markdown_on_stdout(capsys):
    fleet_file = str(REPO / "lab/fleet.yaml")
    assert main(["audit", "--source", f"file:{RECORDING}", "--config", fleet_file]) == 0
    assert capsys.readouterr().out.startswith("# Audit de posture MAVLink")


def test_cli_audit_rejects_bad_config(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("allowed_emitters: 3\n")
    assert main(["audit", "--source", f"file:{RECORDING}", "--config", str(bad)]) == 2


def test_lab_fleet_loads():
    assert load_config(REPO / "lab/fleet.yaml").emitters

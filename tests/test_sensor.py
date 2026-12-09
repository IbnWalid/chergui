"""Tests de la boucle du capteur et de la commande ``chergui listen``."""

import io
import json

from conftest import make_heartbeat

from chergui.cli import main
from chergui.sensor import SensorStats, run


def test_run_writes_one_json_line_per_message(fixed_clock):
    out = io.StringIO()
    chunks = [make_heartbeat(1) + make_heartbeat(2, signed=True), make_heartbeat(3, 190)]
    stats = run(chunks, out, clock=fixed_clock)
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert lines == [
        {
            "timestamp": "2026-01-02T03:04:05.678+00:00",
            "sysid": 1,
            "compid": 1,
            "type": "HEARTBEAT",
            "signature_present": False,
        },
        {
            "timestamp": "2026-01-02T03:04:05.678+00:00",
            "sysid": 2,
            "compid": 1,
            "type": "HEARTBEAT",
            "signature_present": True,
        },
        {
            "timestamp": "2026-01-02T03:04:05.678+00:00",
            "sysid": 3,
            "compid": 190,
            "type": "HEARTBEAT",
            "signature_present": False,
        },
    ]
    assert stats == SensorStats(messages=3, bad_frames=0)


def test_run_updates_caller_stats_even_if_interrupted(fixed_clock):
    """Un Ctrl+C au milieu du flux ne doit pas faire perdre le bilan."""
    stats = SensorStats()

    def chunks():
        yield make_heartbeat()
        raise KeyboardInterrupt

    try:
        run(chunks(), io.StringIO(), clock=fixed_clock, stats=stats)
    except KeyboardInterrupt:
        pass
    assert stats.messages == 1


def test_cli_listen_replays_file(tmp_path, capsys):
    path = tmp_path / "capture.bin"
    path.write_bytes(make_heartbeat(7) * 3)
    assert main(["listen", "--source", f"file:{path}"]) == 0
    captured = capsys.readouterr()
    records = [json.loads(line) for line in captured.out.splitlines()]
    assert [r["sysid"] for r in records] == [7, 7, 7]
    assert "3 messages" in captured.err


def test_cli_listen_rejects_bad_source(capsys):
    assert main(["listen", "--source", "serial:/dev/ttyUSB0"]) == 2
    assert "source invalide" in capsys.readouterr().err


def test_cli_listen_reports_missing_file(tmp_path, capsys):
    assert main(["listen", "--source", f"file:{tmp_path / 'absent.bin'}"]) == 1
    assert "source inaccessible" in capsys.readouterr().err


def test_cli_listen_treats_broken_pipe_as_normal_end(tmp_path, monkeypatch, capsys):
    """« chergui listen … | head » : l'arrêt du lecteur n'est pas une panne de source."""

    def broken_run(*_args, **_kwargs):
        raise BrokenPipeError

    monkeypatch.setattr("chergui.cli.run", broken_run)
    path = tmp_path / "capture.bin"
    path.write_bytes(make_heartbeat())
    assert main(["listen", "--source", f"file:{path}"]) == 0
    assert "source inaccessible" not in capsys.readouterr().err

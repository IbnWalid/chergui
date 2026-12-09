"""Tests de l'abandon des privilèges (sans être root : les appels système sont simulés)."""

import pytest
from conftest import make_heartbeat

from chergui import privileges
from chergui.cli import main
from chergui.privileges import PrivilegeError, drop_privileges, effective_capabilities, parse_user


def test_parse_user():
    assert parse_user("1001:1002") == (1001, 1002)
    for bad in ("1001", "a:b", "0:1001", "1001:0", ""):
        with pytest.raises(ValueError):
            parse_user(bad)


class FakeOs:
    """Imite les appels système utiles, dans l'ordre où ils sont faits."""

    def __init__(self, euid=0, uid=0, gid=0, can_go_back=False):
        self.euid, self.uid, self.gid, self.can_go_back = euid, uid, gid, can_go_back
        self.calls = []

    def geteuid(self):
        return self.euid

    def getuid(self):
        return self.uid

    def getgid(self):
        return self.gid

    def setgroups(self, groups):
        self.calls.append(("setgroups", groups))

    def setgid(self, gid):
        self.calls.append(("setgid", gid))
        self.gid = gid

    def setuid(self, uid):
        if uid == 0 and self.uid != 0 and not self.can_go_back:
            raise PermissionError
        self.calls.append(("setuid", uid))
        self.uid = self.euid = uid


@pytest.fixture
def fake_os(monkeypatch):
    def install(**kwargs):
        fake = FakeOs(**kwargs)
        monkeypatch.setattr(privileges, "os", fake)
        monkeypatch.setattr(privileges, "effective_capabilities", lambda: 0)
        return fake

    return install


def test_root_drops_groups_then_gid_then_uid(fake_os):
    fake = fake_os()
    drop_privileges(1001, 1001)
    assert fake.calls == [("setgroups", []), ("setgid", 1001), ("setuid", 1001)]


def test_regaining_root_is_detected(fake_os):
    fake_os(can_go_back=True)
    with pytest.raises(PrivilegeError, match="retour à root"):
        drop_privileges(1001, 1001)


def test_remaining_capabilities_are_detected(fake_os, monkeypatch):
    fake_os()
    monkeypatch.setattr(privileges, "effective_capabilities", lambda: 0x2000)
    with pytest.raises(PrivilegeError, match="capacités"):
        drop_privileges(1001, 1001)


def test_non_root_already_target_is_accepted_otherwise_refused(fake_os):
    fake_os(euid=1001, uid=1001, gid=1001)
    drop_privileges(1001, 1001)
    fake_os(euid=1000, uid=1000, gid=1000)
    with pytest.raises(PrivilegeError, match="pas root"):
        drop_privileges(1001, 1001)


def test_effective_capabilities_reads_proc_status(tmp_path):
    status = tmp_path / "status"
    status.write_text("Name:\tpython\nCapEff:\t0000000000002000\n")
    assert effective_capabilities(status) == 0x2000
    assert effective_capabilities(tmp_path / "absent") == 0


def test_cli_drops_privileges_once_source_is_open(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr("chergui.cli.drop_privileges", lambda uid, gid: calls.append((uid, gid)))
    capture = tmp_path / "trafic.bin"
    capture.write_bytes(make_heartbeat())
    code = main(["listen", "--source", f"file:{capture}", "--drop-privileges", "1001:1001"])
    assert (code, calls) == (0, [(1001, 1001)])
    assert '"HEARTBEAT"' in capsys.readouterr().out


def test_cli_stops_if_privileges_cannot_be_dropped(tmp_path, monkeypatch, capsys):
    def refuse(uid, gid):
        raise PrivilegeError("refusé")

    monkeypatch.setattr("chergui.cli.drop_privileges", refuse)
    capture = tmp_path / "trafic.bin"
    capture.write_bytes(make_heartbeat())
    code = main(["listen", "--source", f"file:{capture}", "--drop-privileges", "1001:1001"])
    captured = capsys.readouterr()
    assert code == 1 and captured.out == ""
    assert "abandon des privilèges impossible" in captured.err


def test_cli_rejects_bad_user(tmp_path, capsys):
    assert main(["listen", "--source", "file:x", "--drop-privileges", "root"]) == 2


def test_kernel_refusal_becomes_privilege_error(fake_os, monkeypatch):
    fake = fake_os()

    def refuse(groups):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(fake, "setgroups", refuse)
    with pytest.raises(PrivilegeError, match="refusé par le noyau"):
        drop_privileges(1001, 1001)

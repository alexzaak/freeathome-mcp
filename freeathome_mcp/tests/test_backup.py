"""Unit tests for backup export and the XMPP RPC helpers (synthetic data, no network)."""

from xml.etree import ElementTree as ET

import pytest

from freeathome_mcp.core import backup
from freeathome_mcp.utils import fah_xmpp


def make_backup(name="Test", date="202601021530", sig="AB12", body="x" * 100):
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<backup signature="{sig}" mrhaVersion="1.2.3" mrhaBuild="42">\n <header>\n'
            f'  <value name="name">{name}</value>\n  <value name="user">Installer</value>\n'
            f'  <value name="comment"></value>\n  <value name="date">{date}</value>\n'
            f'  <value name="devices">7</value>\n </header>\n <project>{body}</project>\n</backup>\n').encode()


class FakeRpc:
    def __init__(self, backups):
        self.backups = backups
        self.calls = []

    def call(self, method, *params):
        self.calls.append((method, params))
        assert method == "RemoteInterface.getBackup"
        i = params[0]
        return self.backups[i] if i < len(self.backups) else b"<error>1</error>"


def test_scram_rfc5802_vector():
    final = fah_xmpp.scram_client_final(
        "pencil", "n=user,r=fyko+d2lbbFgONRv9qkxdawL",
        "r=fyko+d2lbbFgONRv9qkxdawL3rfcNHYJY1ZVvWVs7j,s=QSXCR+Q6sek8bf92,i=4096")
    assert final == "c=biws,r=fyko+d2lbbFgONRv9qkxdawL3rfcNHYJY1ZVvWVs7j,p=v0X8v3Bz2T0CJGbJQyF0X+HI4Ts="


def test_scram_rejects_foreign_nonce():
    with pytest.raises(fah_xmpp.FahAuthError):
        fah_xmpp.scram_client_final("pw", "n=u,r=abc", "r=zzz123,s=QSXCR+Q6sek8bf92,i=4096")


@pytest.mark.parametrize("xml,expected", [
    ("<value><int>5</int></value>", 5),
    ("<value><boolean>1</boolean></value>", True),
    ("<value><base64>aGk=</base64></value>", b"hi"),
    ("<value><nil/></value>", None),
    ("<value>plain</value>", "plain"),
    ("<value><array><data><value><string>a</string></value><value><int>2</int></value></data></array></value>",
     ["a", 2]),
    ("<value><struct><member><name>k</name><value><int>1</int></value></member></struct></value>", {"k": 1}),
])
def test_parse_rpc_value(xml, expected):
    assert fah_xmpp.parse_rpc_value(ET.fromstring(xml)) == expected


def test_parse_header():
    m = backup.parse_header(make_backup(name="17.04.26", date="202604171203", sig="8BBC"))
    assert m["name"] == "17.04.26"
    assert m["date"] == "2026-04-17T12:03"
    assert m["firmware"] == "1.2.3-42"
    assert m["signature"] == "8BBC"
    assert m["devices"] == 7 and m["user"] == "Installer"


def test_parse_header_rejects_garbage():
    with pytest.raises(ValueError):
        backup.parse_header(b"<error>1</error>")


def test_filename_is_safe_and_sortable():
    m = backup.parse_header(make_backup(name="Automatische Sicherung/1", sig="E59E"))
    assert backup.filename(m) == "free@home_20260102T1530_Automatische-Sicherung-1_E59E.fhbackup"


def test_list_stops_after_empty_ids():
    rpc = FakeRpc([make_backup(sig="A"), make_backup(sig="B")])
    res = backup.list_backups(rpc)
    assert [b["id"] for b in res] == [0, 1]
    assert len(rpc.calls) == 2 + backup.EMPTY_STREAK


def test_export_writes_once_and_skips_existing(tmp_path):
    rpc = FakeRpc([make_backup(date="202601010725", sig="A"), make_backup(date="202601020725", sig="B")])
    first = backup.export_backups(rpc, str(tmp_path))
    assert [b["status"] for b in first] == ["written", "written"]
    assert (tmp_path / backup.filename(first[0])).read_bytes() == rpc.backups[0]
    second = backup.export_backups(rpc, str(tmp_path))
    assert [b["status"] for b in second] == ["exists", "exists"]
    assert not list(tmp_path.glob("*.part"))


def test_export_latest_only(tmp_path):
    rpc = FakeRpc([make_backup(date="202601030725", sig="NEW"), make_backup(date="202601010725", sig="OLD")])
    res = backup.export_backups(rpc, str(tmp_path), latest=True)
    assert len(res) == 1 and res[0]["signature"] == "NEW"

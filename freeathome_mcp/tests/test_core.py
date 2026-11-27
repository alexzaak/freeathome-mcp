"""Unit tests with a synthetic configuration (no real ids)."""

import copy

import pytest

from freeathome_mcp.core import control, model
from freeathome_mcp.utils import fah_backend as be


def dp(pid, value=""):
    return {"pairingID": pid, "value": value}


CFG = {
    "sysapName": "Test", "connectionState": "online",
    "sysap": {"sysapModel": "MODEL", "version": "1.0", "locale": "en"},
    "floorplan": {"floors": {"01": {"name": "Ground", "rooms": {
        "01": {"name": "Kitchen"}, "02": {"name": "Bedroom"}}}}},
    "devices": {
        "DEV1": {"displayName": "Actuator", "deviceId": "B001", "floor": "01", "room": "01",
                 "channels": {
                     "ch0000": {"displayName": "Ceiling", "functionID": "12", "floor": "01", "room": "01",
                                "inputs": {"idp0000": dp(1), "idp0002": dp(17)},
                                "outputs": {"odp0000": dp(256, "1"), "odp0001": dp(272, "40")}},
                     "ch0001": {"displayName": "Socket", "functionID": "7", "floor": "01", "room": "01",
                                "inputs": {"idp0000": dp(1)}, "outputs": {"odp0000": dp(256, "0")}},
                     "ch0002": {"functionID": ""}}},
        "DEV2": {"displayName": "Rocker", "deviceId": "S001", "floor": "01", "room": "02",
                 "channels": {
                     "ch0000": {"displayName": "Rocker", "functionID": "1", "floor": "01", "room": "02",
                                "inputs": {"idp0000": dp(256, "0")}, "outputs": {"odp0000": dp(1, "0")}},
                     "ch0001": {"displayName": "Blind", "functionID": "9", "floor": "01", "room": "02",
                                "inputs": {"idp0000": dp(32), "idp0001": dp(33), "idp0002": dp(35)},
                                "outputs": {"odp0000": dp(288, "0"), "odp0001": dp(289, "100")}},
                     "ch00b1": {"displayName": "Temp", "functionID": "C1", "floor": "01", "room": "02",
                                "inputs": {"idp0010": dp(320)},
                                "outputs": {"odp0000": dp(304, "21.5"), "odp0001": dp(51, "22")}}}},
    },
}


class FakeClient:
    def __init__(self, cfg=CFG, follow=True):
        self.cfg = copy.deepcopy(cfg)
        self.writes = []
        self.follow = follow  # mirror input to its feedback output

    def sysap_config(self):
        return self.cfg

    def _ch(self, d, c):
        return self.cfg["devices"][d]["channels"][c]

    def get_datapoint(self, d, c, p):
        ch = self._ch(d, c)
        return (ch["outputs"].get(p) or ch["inputs"].get(p))["value"]

    def set_datapoint(self, d, c, p, v):
        self.writes.append((d, c, p, str(v)))
        if not self.follow:
            return "OK"
        ch = self._ch(d, c)
        pid = ch["inputs"][p]["pairingID"]
        for cmd, info in model.FEATURES.values():
            if cmd == pid and info:
                ch["outputs"][model.find_dp(ch, "outputs", info)]["value"] = str(v)
        return "OK"


# --- model -----------------------------------------------------------------
def test_capabilities_actuator():
    caps = model.capabilities(CFG["devices"]["DEV1"]["channels"]["ch0000"])
    assert caps == {"switch": {"input": "idp0000", "output": "odp0000"},
                    "dim": {"input": "idp0002", "output": "odp0001"}}


def test_sensor_not_controllable():
    assert model.capabilities(CFG["devices"]["DEV2"]["channels"]["ch0000"]) == {}


def test_blind_and_rtc_caps():
    ch = CFG["devices"]["DEV2"]["channels"]
    assert set(model.capabilities(ch["ch0001"])) == {"blind_move", "blind_position", "blind_stop"}
    assert set(model.capabilities(ch["ch00b1"])) == {"thermostat_setpoint"}


def test_state_numbers():
    st = model.state(CFG["devices"]["DEV2"]["channels"]["ch00b1"])
    assert st == {"measured_temperature": 21.5, "set_point_temperature": 22}


def test_state_skips_empty():
    assert model.state({"outputs": {"odp0": dp(256, "")}}) == {}


def test_rooms():
    rs = {r["room"]: r["channels"] for r in model.rooms(CFG)}
    assert rs == {"Kitchen": 2, "Bedroom": 3}


def test_unnamed_channels_hidden():
    assert all(c["channel"] != "ch0002" for c in model.iter_channels(CFG))


def test_filters():
    assert len(model.list_channels(CFG, room="kitchen")) == 2
    assert [c["name"] for c in model.list_channels(CFG, capability="dim")] == ["Ceiling"]
    assert len(model.list_channels(CFG, controllable=True)) == 4
    assert [c["name"] for c in model.list_channels(CFG, query="sock")] == ["Socket"]


def test_get_channel_errors():
    with pytest.raises(KeyError):
        model.get_channel(CFG, "NOPE", "ch0000")
    with pytest.raises(KeyError):
        model.get_channel(CFG, "DEV1", "ch9999")


def test_get_channel_detail():
    d = model.get_channel(CFG, "DEV1", "ch0000")
    assert d["room"] == "Kitchen" and d["outputs"]["odp0000"]["name"] == "info_on_off"


def test_system_info():
    s = model.system_info(CFG)
    assert s["devices"] == 2 and s["rooms"] == 2 and s["version"] == "1.0"


# --- control ---------------------------------------------------------------
def test_dry_run_never_writes():
    c = FakeClient()
    r = control.set_switch(c, "DEV1", "ch0001", True)
    assert r["dry_run"] and c.writes == [] and r["old"] == "0"
    assert r["plan"]["datapoint"] == "DEV1.ch0001.idp0000"


def test_switch_confirm_verified():
    c = FakeClient()
    r = control.set_switch(c, "DEV1", "ch0001", True, confirm=True)
    assert c.writes == [("DEV1", "ch0001", "idp0000", "1")]
    assert r["verified"] and r["read_back"] == "1"


def test_not_verified(monkeypatch):
    c = FakeClient(follow=False)
    r = control._execute(c, "DEV1", "ch0001", "switch", "1", True, settle=0)
    assert not r["verified"] and r["read_back"] == "0"


def test_dim_and_range():
    c = FakeClient()
    assert control.set_dim(c, "DEV1", "ch0000", 70, confirm=True)["verified"]
    with pytest.raises(ValueError):
        control.set_dim(c, "DEV1", "ch0000", 101)


def test_dim_zero_is_switch_off():
    c = FakeClient()
    r = control.set_dim(c, "DEV1", "ch0000", 0, confirm=True)
    assert c.writes == [("DEV1", "ch0000", "idp0000", "0")] and r["verified"]
    with pytest.raises(ValueError):
        control.set_dim(c, "DEV1", "ch0001", 0)  # switch-only channel


def test_blind_range_and_write():
    c = FakeClient()
    with pytest.raises(ValueError):
        control.set_blind_position(c, "DEV2", "ch0001", -1)
    r = control.set_blind_position(c, "DEV2", "ch0001", 50, confirm=True, settle=0)
    assert r["verified"] and c.writes[-1][2] == "idp0002"


def test_setpoint_rounding_and_range():
    c = FakeClient()
    r = control.set_setpoint(c, "DEV2", "ch00b1", 21.3)
    assert r["new"] == "21.5"
    with pytest.raises(ValueError):
        control.set_setpoint(c, "DEV2", "ch00b1", 35)


def test_unsupported_capability():
    with pytest.raises(ValueError, match="does not support"):
        control.set_dim(FakeClient(), "DEV1", "ch0001", 10)


def test_sensor_write_rejected():
    with pytest.raises(ValueError):
        control.set_switch(FakeClient(), "DEV2", "ch0000", True)


# --- backend ---------------------------------------------------------------
def test_config_defaults(monkeypatch):
    for k in ("FREE_AT_HOME_USERNAME", "FREE_AT_HOME_VERIFY_TLS", "FREE_AT_HOME_TIMEOUT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FREE_AT_HOME_LOCAL_HOST", "sysap.example/")
    monkeypatch.setenv("FREE_AT_HOME_PASSWORD", "s3cret")
    cfg = be.Config()
    assert cfg.host == "https://sysap.example" and cfg.username == "installer"
    pub = cfg.public()
    assert "s3cret" not in str(pub) and pub["password_set"]
    assert cfg.ssl_context().verify_mode.name == "CERT_NONE"


def test_config_requires_host(monkeypatch):
    monkeypatch.delenv("FREE_AT_HOME_LOCAL_HOST", raising=False)
    with pytest.raises(be.FahError):
        be.Config()


def test_flag_overrides_env(monkeypatch):
    monkeypatch.setenv("FREE_AT_HOME_LOCAL_HOST", "https://env.example")
    assert be.Config(host="https://flag.example", verify_tls=True).host == "https://flag.example"


def test_dp_path_validation():
    c = be.Client(be.Config(host="https://x", password=""))
    with pytest.raises(ValueError):
        c._dp_path("DEV/../x", "ch0000", "idp0000")
    assert c._dp_path("D", "ch0000", "idp0000").endswith("/D.ch0000.idp0000")


def test_lockout_guard(monkeypatch):
    import urllib.error
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise urllib.error.HTTPError("u", 401, "no", {}, None)

    monkeypatch.setattr(be.urllib.request, "urlopen", boom)
    c = be.Client(be.Config(host="https://x", password="p"))
    with pytest.raises(be.FahAuthError):
        c.configuration()
    with pytest.raises(be.FahAuthError, match="refusing"):
        c.configuration()
    assert len(calls) == 1

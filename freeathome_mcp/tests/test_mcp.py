"""Offline MCP tests: exact tool list, dry-run default, error mapping."""

import asyncio
import json

import pytest

from freeathome_mcp import mcp_server
from freeathome_mcp.tests.test_core import FakeClient

FORBIDDEN = ("set_datapoint", "raw_set", "raw_write", "configure", "set_parameter")


def tools(server):
    return sorted(t.name for t in asyncio.run(server.list_tools()))


def call(server, name, args):
    res = asyncio.run(server.call_tool(name, args))
    if isinstance(res, tuple) and isinstance(res[1], dict):
        return res[1].get("result", res[1])
    content = res[0] if isinstance(res, tuple) else res
    items = [json.loads(c.text) for c in content]
    return items if len(items) != 1 or isinstance(items[0], list) else items[0]


def test_exact_tool_list():
    expected = sorted(mcp_server.READ_TOOLS + mcp_server.WRITE_TOOLS)
    assert tools(mcp_server.build_server(FakeClient())) == expected


def test_only_proven_writes_exposed():
    assert set(mcp_server.WRITE_TOOLS) == set(mcp_server.PROVEN_WRITES)
    assert set(mcp_server.PROVEN_WRITES) <= set(mcp_server.ALL_WRITES)
    assert set(mcp_server.WRITE_TOOLS) == {"set_switch", "set_dim_level", "set_blind_position",
                                           "set_thermostat_setpoint"}
    names = tools(mcp_server.build_server(FakeClient()))
    assert "stop_blind" not in names  # unproven
    assert not any(f in names for f in FORBIDDEN)


def test_all_writes_dry_run_by_default(monkeypatch):
    monkeypatch.setattr(mcp_server, "WRITE_TOOLS", mcp_server.ALL_WRITES)
    fake = FakeClient()
    s = mcp_server.build_server(fake)
    args = {"set_switch": {"device": "DEV1", "channel": "ch0001", "on": True},
            "set_dim_level": {"device": "DEV1", "channel": "ch0000", "level": 10},
            "set_blind_position": {"device": "DEV2", "channel": "ch0001", "position": 10},
            "stop_blind": {"device": "DEV2", "channel": "ch0001"},
            "set_thermostat_setpoint": {"device": "DEV2", "channel": "ch00b1", "celsius": 20}}
    for name, a in args.items():
        r = call(s, name, a)
        assert r["dry_run"] is True, name
    assert fake.writes == []


def test_read_tools():
    s = mcp_server.build_server(FakeClient())
    assert call(s, "system_info", {})["name"] == "Test"
    assert len(call(s, "list_channels", {"controllable": True})) == 4


def test_error_mapping():
    s = mcp_server.build_server(FakeClient())
    with pytest.raises(Exception, match="not found"):
        call(s, "get_channel", {"device": "NOPE", "channel": "ch0000"})


def test_write_descriptions_require_approval(monkeypatch):
    monkeypatch.setattr(mcp_server, "WRITE_TOOLS", mcp_server.ALL_WRITES)
    for t in asyncio.run(mcp_server.build_server(FakeClient()).list_tools()):
        if t.name in mcp_server.ALL_WRITES:
            assert "explicit approval" in t.description

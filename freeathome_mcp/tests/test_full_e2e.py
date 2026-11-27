"""Live E2E (read-only + dry runs) against the real SysAP. Needs FREE_AT_HOME_* env.

No graceful degradation: these fail if the SysAP is not configured/reachable.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys

import pytest

from freeathome_mcp.core import control, model
from freeathome_mcp.utils.fah_backend import Client, Config


@pytest.fixture(scope="module")
def client():
    assert os.environ.get("FREE_AT_HOME_LOCAL_HOST"), "FREE_AT_HOME_LOCAL_HOST must be set"
    return Client(Config())


@pytest.fixture(scope="module")
def cfg(client):
    return client.sysap_config()


def _resolve_cli(name):
    path = shutil.which(name)
    if path:
        return [path]
    if os.environ.get("FREE_AT_HOME_FORCE_INSTALLED") == "1":
        raise RuntimeError(f"{name} not installed")
    return [sys.executable, "-m", "freeathome_mcp"]


CLI = _resolve_cli("freeathome")


def test_system_online(cfg):
    s = model.system_info(cfg)
    assert s["connection_state"] == "online" and s["devices"] > 0
    print(f"\n  SysAP {s['model']} {s['version']}: {s['devices']} devices, {s['rooms']} rooms")


def test_rooms_and_controllable(cfg):
    assert model.rooms(cfg)
    assert model.list_channels(cfg, controllable=True)


def test_get_datapoint_matches_config(client, cfg):
    ch = model.list_channels(cfg, capability="switch")[0]
    detail = model.get_channel(cfg, ch["device"], ch["channel"])
    odp = detail["capabilities"]["switch"]["output"]
    live = client.get_datapoint(ch["device"], ch["channel"], odp)
    assert live == detail["outputs"][odp]["value"]


def test_dry_run_live(client, cfg):
    ch = model.list_channels(cfg, capability="switch")[0]
    r = control.set_switch(client, ch["device"], ch["channel"], True)
    assert r["dry_run"] and r["old"] in ("0", "1") and r["read_back"] is None


def test_cli_help():
    assert subprocess.run(CLI + ["--help"], capture_output=True).returncode == 0


def test_cli_json_info():
    r = subprocess.run(CLI + ["--json", "info"], capture_output=True, text=True, check=True)
    assert json.loads(r.stdout)["devices"] > 0


def test_cli_write_needs_yes(cfg):
    ch = model.list_channels(cfg, capability="switch")[0]
    r = subprocess.run(CLI + ["switch", ch["device"], ch["channel"], "on"], capture_output=True)
    assert r.returncode == 2


def test_mcp_stdio(cfg):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    sw = model.list_channels(cfg, capability="switch")[0]
    exe = shutil.which("freeathome-mcp")
    params = (StdioServerParameters(command=exe, env=dict(os.environ)) if exe else
              StdioServerParameters(command=sys.executable,
                                    args=["-m", "freeathome_mcp.mcp_server"], env=dict(os.environ)))

    async def run():
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                names = {t.name for t in (await s.list_tools()).tools}
                assert "system_info" in names and "set_switch" in names
                dry = await s.call_tool("set_switch", {"device": sw["device"],
                                                       "channel": sw["channel"], "on": True})
                assert json.loads(dry.content[0].text)["dry_run"] is True
                res = await s.call_tool("system_info", {})
                return json.loads(res.content[0].text)

    assert asyncio.run(run())["connection_state"] == "online"

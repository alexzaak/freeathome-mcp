"""MCP server (stdio) for free@home: read tools + live-proven, confirm-gated writes.

Configuration (env):
  FREE_AT_HOME_LOCAL_HOST   SysAP URL, e.g. https://sysap.home.arpa (required)
  FREE_AT_HOME_USERNAME     SysAP user name with 'Local API' enabled (default: installer)
  FREE_AT_HOME_PASSWORD     password of that user
  FREE_AT_HOME_VERIFY_TLS   false (default, self-signed SysAP cert) / true / CA bundle path
  FREE_AT_HOME_TIMEOUT      HTTP timeout in seconds (default 15)
"""

import functools

from mcp.server.fastmcp import FastMCP

from freeathome_mcp.core import control, model
from freeathome_mcp.utils.fah_backend import (Client, Config, FahAuthError, FahError,
                                              FahUnreachable)

CONFIRM_NOTE = ("WRITE TOOL. With confirm=false (default) it only returns the planned request "
                "and changes nothing. Before calling with confirm=true you MUST show the plan "
                "to the user and get their explicit approval.")

READ_TOOLS = ("system_info", "list_rooms", "list_channels", "get_channel", "get_datapoint")
# All implemented writes. Only those in PROVEN_WRITES (live-tested) are exposed.
ALL_WRITES = ("set_switch", "set_dim_level", "set_blind_position", "stop_blind",
              "set_thermostat_setpoint")
# Live-proven on a SysAP 3.6.0 (see README "Write tools"). stop_blind: accepted by the
# SysAP but has no feedback datapoint and was only sent to a stationary blind -> hidden.
PROVEN_WRITES = ("set_switch", "set_dim_level", "set_blind_position", "set_thermostat_setpoint")
WRITE_TOOLS = tuple(t for t in ALL_WRITES if t in PROVEN_WRITES)

INSTRUCTIONS = (
    "Controls a Busch-Jaeger/ABB free@home installation via the SysAP local API. "
    "Find channels with list_channels (filter by room, capability or query); address them by "
    "device + channel id. Write tools default to a dry run; show the plan to the user and get "
    "explicit approval before calling with confirm=true. Blind position: 0=open, 100=closed.")


def _errors(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except FahAuthError as e:
            raise RuntimeError(f"authentication failed (SysAP): {e}") from e
        except FahUnreachable as e:
            raise RuntimeError(f"device unreachable: {e}") from e
        except (FahError, KeyError, ValueError) as e:
            raise RuntimeError(str(e).strip("'\"")) from e
    return wrapper


def build_server(client=None):
    state = {"client": client}

    def c():
        if state["client"] is None:
            state["client"] = Client(Config())
        return state["client"]

    mcp = FastMCP("freeathome", instructions=INSTRUCTIONS)

    @mcp.tool()
    @_errors
    def system_info() -> dict:
        """SysAP name, model, firmware version, device/room counts and connection state."""
        return model.system_info(c().sysap_config())

    @mcp.tool()
    @_errors
    def list_rooms() -> list:
        """All floors and rooms with the number of channels in each."""
        return model.rooms(c().sysap_config())

    @mcp.tool()
    @_errors
    def list_channels(room: str = "", capability: str = "", controllable: bool = False,
                      query: str = "") -> list:
        """List channels (lights, blinds, thermostats, sensors) with room, capabilities
        and current state. Filters: room (exact name), capability (switch, dim,
        blind_position, blind_move, blind_stop, thermostat_setpoint), controllable,
        query (substring of name/device/room)."""
        return model.list_channels(c().sysap_config(), room or None, capability or None,
                                   controllable, query or None)

    @mcp.tool()
    @_errors
    def get_channel(device: str, channel: str) -> dict:
        """Full detail of one channel: capabilities, state and all input/output datapoints."""
        return model.get_channel(c().sysap_config(), device, channel)

    @mcp.tool()
    @_errors
    def get_datapoint(device: str, channel: str, datapoint: str) -> dict:
        """Read a single datapoint live, e.g. datapoint='odp0000'."""
        return {"datapoint": f"{device}.{channel}.{datapoint}",
                "value": c().get_datapoint(device, channel, datapoint)}

    if "set_switch" in WRITE_TOOLS:
        @mcp.tool(description="Switch a channel on or off. " + CONFIRM_NOTE)
        @_errors
        def set_switch(device: str, channel: str, on: bool, confirm: bool = False) -> dict:
            return control.set_switch(c(), device, channel, on, confirm=confirm)

    if "set_dim_level" in WRITE_TOOLS:
        @mcp.tool(description="Set a dimmer to 0..100 %. " + CONFIRM_NOTE)
        @_errors
        def set_dim_level(device: str, channel: str, level: int, confirm: bool = False) -> dict:
            return control.set_dim(c(), device, channel, level, confirm=confirm)

    if "set_blind_position" in WRITE_TOOLS:
        @mcp.tool(description="Move a blind to 0..100 % (0=open, 100=closed). " + CONFIRM_NOTE)
        @_errors
        def set_blind_position(device: str, channel: str, position: int,
                               confirm: bool = False) -> dict:
            return control.set_blind_position(c(), device, channel, position, confirm=confirm)

    if "stop_blind" in WRITE_TOOLS:
        @mcp.tool(description="Stop a moving blind. " + CONFIRM_NOTE)
        @_errors
        def stop_blind(device: str, channel: str, confirm: bool = False) -> dict:
            return control.stop_blind(c(), device, channel, confirm=confirm)

    if "set_thermostat_setpoint" in WRITE_TOOLS:
        @mcp.tool(description=(f"Set a room thermostat setpoint in °C "
                               f"({control.SETPOINT_MIN}..{control.SETPOINT_MAX}, 0.5 steps). "
                               + CONFIRM_NOTE))
        @_errors
        def set_thermostat_setpoint(device: str, channel: str, celsius: float,
                                    confirm: bool = False) -> dict:
            return control.set_setpoint(c(), device, channel, celsius, confirm=confirm)

    return mcp


def main():
    build_server().run()


if __name__ == "__main__":
    main()

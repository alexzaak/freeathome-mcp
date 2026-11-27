"""Interpret the free@home configuration dump.

Capabilities are detected from ABB pairing IDs, not from function IDs: a channel is
controllable for a feature when it has an *input* datapoint with the command pairing ID
and (usually) an *output* datapoint with the matching info pairing ID. Sensors (wall
rockers etc.) have these the other way round and are therefore not reported as
controllable. Pairing IDs come from the ABB free@home local API documentation.
"""

# pairing id -> readable name (subset relevant for state and control)
PAIRING_NAMES = {
    1: "switch_on_off", 2: "timed_start_stop", 3: "forced", 4: "scene_control",
    6: "timed_movement", 16: "relative_set_value", 17: "absolute_set_value",
    18: "night", 32: "move_up_down", 33: "stop_step_up_down",
    35: "set_blind_position", 36: "set_slat_position",
    48: "heating_cooling_demand", 51: "set_point_temperature",
    54: "fan_speed_level", 56: "controller_on_off", 58: "eco_mode",
    256: "info_on_off", 272: "info_dim_value", 273: "info_error",
    288: "info_move_up_down", 289: "info_blind_position", 290: "info_slat_position",
    304: "measured_temperature", 305: "valve_position",
    320: "set_absolute_setpoint_temperature", 330: "window_door",
    357: "info_force", 1024: "brightness_level",
}

# feature -> (command input pairing, info output pairing)
FEATURES = {
    "switch": (1, 256),
    "dim": (17, 272),
    "blind_position": (35, 289),
    "blind_move": (32, 288),
    "blind_stop": (33, None),
    "thermostat_setpoint": (320, 51),
}


def _dps(channel, direction):
    return channel.get(direction) or {}


def find_dp(channel, direction, pairing):
    """Return the datapoint id (e.g. 'idp0000') with the pairing id, or None."""
    for dp, info in _dps(channel, direction).items():
        if info.get("pairingID") == pairing:
            return dp
    return None


def capabilities(channel):
    caps = {}
    for feat, (cmd, info) in FEATURES.items():
        idp = find_dp(channel, "inputs", cmd)
        if not idp:
            continue
        odp = find_dp(channel, "outputs", info) if info else None
        if info and not odp:
            continue  # command without feedback -> a sensor-like/group channel; skip
        caps[feat] = {"input": idp, "output": odp}
    return caps


def _num(v):
    try:
        f = float(v)
        return int(f) if f.is_integer() else f
    except (TypeError, ValueError):
        return None


def state(channel):
    """Human-meaningful current state from known output datapoints."""
    st = {}
    for dp, info in _dps(channel, "outputs").items():
        name = PAIRING_NAMES.get(info.get("pairingID"))
        val = info.get("value")
        if name in ("info_on_off", "info_dim_value", "info_blind_position",
                    "info_move_up_down", "measured_temperature", "set_point_temperature",
                    "valve_position", "window_door", "heating_cooling_demand",
                    "controller_on_off", "info_slat_position") and val not in ("", None):
            st[name] = _num(val) if _num(val) is not None else val
    return st


def room_index(cfg):
    idx = {}
    for fid, floor in (cfg.get("floorplan", {}).get("floors") or {}).items():
        for rid, room in (floor.get("rooms") or {}).items():
            idx[(fid, rid)] = {"floor": floor.get("name"), "room": room.get("name")}
    return idx


def rooms(cfg):
    out = []
    counts = {}
    for ch in iter_channels(cfg):
        if ch["room"]:
            counts[(ch["floor"], ch["room"])] = counts.get((ch["floor"], ch["room"]), 0) + 1
    for (fid, rid), r in room_index(cfg).items():
        out.append({"floor_id": fid, "room_id": rid, **r,
                    "channels": counts.get((r["floor"], r["room"]), 0)})
    return out


def iter_channels(cfg, include_unnamed=False):
    ridx = room_index(cfg)
    for dev_id, dev in (cfg.get("devices") or {}).items():
        for ch_id, ch in (dev.get("channels") or {}).items():
            if not ch.get("functionID") and not include_unnamed:
                continue
            fl = ch.get("floor") or dev.get("floor")
            rm = ch.get("room") or dev.get("room")
            loc = ridx.get((fl, rm), {})
            yield {
                "device": dev_id,
                "channel": ch_id,
                "name": ch.get("displayName") or "",
                "device_name": dev.get("displayName") or "",
                "device_type": dev.get("deviceId"),
                "function_id": ch.get("functionID"),
                "category": ch.get("category") or [],
                "floor": loc.get("floor"),
                "room": loc.get("room"),
                "capabilities": sorted(capabilities(ch)),
                "state": state(ch),
                "unresponsive": bool(dev.get("unresponsive")),
            }


def list_channels(cfg, room=None, capability=None, controllable=False, query=None):
    out = []
    for ch in iter_channels(cfg):
        if room and (ch["room"] or "").lower() != room.lower():
            continue
        if capability and capability not in ch["capabilities"]:
            continue
        if controllable and not ch["capabilities"]:
            continue
        if query and query.lower() not in (ch["name"] + " " + ch["device_name"] + " "
                                           + (ch["room"] or "")).lower():
            continue
        out.append(ch)
    return out


def get_channel(cfg, device, channel):
    dev = (cfg.get("devices") or {}).get(device)
    if not dev:
        raise KeyError(f"device {device!r} not found")
    ch = (dev.get("channels") or {}).get(channel)
    if ch is None:
        raise KeyError(f"channel {channel!r} not found on device {device!r}")
    loc = room_index(cfg).get((ch.get("floor") or dev.get("floor"), ch.get("room") or dev.get("room")), {})

    def dps(direction):
        return {dp: {"pairing_id": i.get("pairingID"),
                     "name": PAIRING_NAMES.get(i.get("pairingID")),
                     "value": i.get("value")} for dp, i in _dps(ch, direction).items()}

    return {"device": device, "channel": channel, "name": ch.get("displayName"),
            "device_name": dev.get("displayName"), "device_type": dev.get("deviceId"),
            "function_id": ch.get("functionID"), "category": ch.get("category") or [],
            "floor": loc.get("floor"), "room": loc.get("room"),
            "capabilities": capabilities(ch), "state": state(ch),
            "inputs": dps("inputs"), "outputs": dps("outputs")}


def system_info(cfg):
    s = cfg.get("sysap") or {}
    devs = cfg.get("devices") or {}
    return {"name": cfg.get("sysapName"), "connection_state": cfg.get("connectionState"),
            "model": s.get("sysapModel"), "version": s.get("version"),
            "locale": s.get("locale"), "devices": len(devs),
            "unresponsive_devices": sum(1 for d in devs.values() if d.get("unresponsive")),
            "rooms": len(room_index(cfg))}

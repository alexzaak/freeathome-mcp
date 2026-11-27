"""Confirm-gated writes: plan -> (dry run unless confirmed) -> read -> write -> read back.

Every function returns {"action", "target", "plan", "dry_run", "old", "new", "read_back",
"verified"}. Nothing is written unless confirm=True.
"""

import time

from freeathome_mcp.core import model

# Client-side guards. Setpoint range is a conservative guard, not read from the device.
SETPOINT_MIN, SETPOINT_MAX = 7.0, 30.0


def _lookup(client, device, channel, feature):
    cfg = client.sysap_config()
    ch = model.get_channel(cfg, device, channel)
    cap = ch["capabilities"].get(feature)
    if not cap:
        raise ValueError(f"{device}.{channel} ({ch['name']}) does not support {feature!r}; "
                         f"supported: {sorted(ch['capabilities'])}")
    return ch, cap


def _read(client, device, channel, dp):
    if not dp:
        return None
    return client.get_datapoint(device, channel, dp)


def _execute(client, device, channel, feature, value, confirm, expect=None,
             settle=3.0, poll=0.5, compare=None):
    ch, cap = _lookup(client, device, channel, feature)
    target = {"device": device, "channel": channel, "name": ch["name"], "room": ch["room"]}
    plan = {"method": "PUT", "datapoint": f"{device}.{channel}.{cap['input']}",
            "value": str(value), "feedback": cap["output"] and f"{device}.{channel}.{cap['output']}"}
    old = _read(client, device, channel, cap["output"])
    res = {"action": feature, "target": target, "plan": plan, "old": old,
           "new": str(value), "dry_run": not confirm, "read_back": None, "verified": False}
    if not confirm:
        res["note"] = "dry run: nothing written. Call again with confirm=true after user approval."
        return res
    client.set_datapoint(device, channel, cap["input"], value)
    want = str(value) if expect is None else str(expect)
    cmp = compare or (lambda a, b: str(a) == str(b))
    rb = None
    if cap["output"]:
        deadline = time.monotonic() + settle
        while True:
            rb = _read(client, device, channel, cap["output"])
            if cmp(rb, want) or time.monotonic() >= deadline:
                break
            time.sleep(poll)
        res["verified"] = cmp(rb, want)
    res["read_back"] = rb
    return res


def _num_eq(a, b, tol=0.0):
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return False


def set_switch(client, device, channel, on: bool, confirm=False):
    return _execute(client, device, channel, "switch", "1" if on else "0", confirm)


def set_dim(client, device, channel, level: int, confirm=False):
    """Absolute dim level. level=0 is sent as switch-off: live test showed the actuator
    keeps the light on when 0 % is written to the dim datapoint."""
    level = int(level)
    if not 0 <= level <= 100:
        raise ValueError("dim level must be 0..100 %")
    if level == 0:
        _lookup(client, device, channel, "dim")
        res = _execute(client, device, channel, "switch", "0", confirm)
        res["action"] = "dim"
        res["note_level0"] = "level 0 is sent as switch-off"
        return res
    return _execute(client, device, channel, "dim", level, confirm,
                    compare=lambda a, b: _num_eq(a, b, 2))


def set_blind_position(client, device, channel, position: int, confirm=False, settle=60.0):
    """position: 0 = fully open, 100 = fully closed (free@home convention)."""
    position = int(position)
    if not 0 <= position <= 100:
        raise ValueError("blind position must be 0..100 % (0=open, 100=closed)")
    return _execute(client, device, channel, "blind_position", position, confirm,
                    settle=settle, poll=2.0, compare=lambda a, b: _num_eq(a, b, 3))


def stop_blind(client, device, channel, confirm=False):
    return _execute(client, device, channel, "blind_stop", "1", confirm)


def set_setpoint(client, device, channel, celsius: float, confirm=False):
    c = round(float(celsius) * 2) / 2  # 0.5 °C steps
    if not SETPOINT_MIN <= c <= SETPOINT_MAX:
        raise ValueError(f"setpoint must be {SETPOINT_MIN}..{SETPOINT_MAX} °C")
    return _execute(client, device, channel, "thermostat_setpoint", c, confirm,
                    settle=8.0, poll=1.0, compare=lambda a, b: _num_eq(a, b, 0.01))

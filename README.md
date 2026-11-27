# freeathome-mcp

MCP server and CLI for **Busch-Jaeger / ABB free@home**. It talks directly to the
System Access Point (SysAP) in your LAN via its **local REST API** (`/fhapi/v1/api/rest`):
it lists rooms and channels, reads states and datapoints, and switches lights, dims,
moves blinds and changes room-thermostat setpoints. No cloud is involved.
Inspired by [tobiaswegner/freeathome-mcp](https://github.com/tobiaswegner/freeathome-mcp)
(TypeScript, XMPP); this is an independent Python implementation on the official local API.

> [!WARNING]
> **General Disclaimer.** This is an unofficial project, not affiliated with Busch-Jaeger
> or ABB. It comes with no guarantee of any kind; use it at your own risk. It controls
> real electrical installations. Be especially careful when an AI agent can call the
> write tools: always review the plan before approving. The local API behaviour
> documented here was observed on one installation and may differ on others.

> [!WARNING]
> **Tested systems.** Only the following has been tested:
>
> | Component | Version |
> |---|---|
> | SysAP model | `MRHA_SYSAP_V2` (System Access Point 2.0) |
> | Firmware | 3.6.0 (build 16632) |
> | Devices | wired (TP) switch/dimmer/blind actuators, room thermostats (RTC) |

## Tools

| Tool | Kind | Description |
|---|---|---|
| `system_info` | read | name, model, firmware, device/room counts |
| `list_rooms` | read | floors and rooms |
| `list_channels` | read | channels with room, capabilities, state; filters `room`, `capability`, `controllable`, `query` |
| `get_channel` | read | all input/output datapoints of a channel |
| `get_datapoint` | read | one datapoint, live |
| `set_switch` | write | on/off |
| `set_dim_level` | write | 0..100 % (0 = switch off) |
| `set_blind_position` | write | 0 = open … 100 = closed |
| `set_thermostat_setpoint` | write | 7..30 °C, 0.5 steps |

### Write safety

Every write does: plan → **dry run unless `confirm=true`** → read current value → write →
poll the actuator's feedback datapoint → return `old`, `new`, `read_back`, `verified`.
Tool descriptions and server instructions tell the agent to show the plan and get your
explicit approval first. Only datapoints with a known command/feedback pairing are writable;
there is no raw-write tool, and parameters, pairings and users are never touched.

| Write | Status |
|---|---|
| `set_switch` | **live-proven** (on/off, actuator feedback) |
| `set_dim_level` | **live-proven** (10 % → off). Writing 0 % to the dim datapoint keeps the light on, so 0 is sent as switch-off |
| `set_blind_position` | **live-proven** (100 → 90 → 100 %, position feedback) |
| `set_thermostat_setpoint` | **live-proven** (+0.5 °C and back) |
| stop blind | experimental, CLI only: accepted by the SysAP, but it has no feedback and was not tested while a blind was moving |

The value ranges (0..100 %, 0.5 °C steps) follow the ABB local API docs. The 7..30 °C
setpoint range is a conservative client-side guard, not read from the device.

## Requirements

- A user on the SysAP with **Local API enabled** (SysAP web UI → Settings → free@home
  settings → Local API). Authentication uses the user **name**, not its UUID.
- Python ≥ 3.10 (`uvx` recommended).

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `FREE_AT_HOME_LOCAL_HOST` | – (required) | SysAP URL, e.g. `https://sysap.home.arpa` |
| `FREE_AT_HOME_USERNAME` | `installer` | SysAP user name with Local API enabled |
| `FREE_AT_HOME_PASSWORD` | – | password (single-quote it in your shell profile) |
| `FREE_AT_HOME_VERIFY_TLS` | `false` | the SysAP cert is self-signed; `true` or a CA bundle path enables verification |
| `FREE_AT_HOME_TIMEOUT` | `15` | HTTP timeout in seconds |

After the first `401`, the client refuses further logins in that process to avoid lockouts.

### OpenCode

```jsonc
"mcp": {
  "servers": {
    "freeathome": {
      "type": "local",
      "command": ["uvx", "--from", "git+https://github.com/alexzaak/freeathome-mcp.git", "freeathome-mcp"],
      "environment": {
        "FREE_AT_HOME_LOCAL_HOST": "{env:FREE_AT_HOME_LOCAL_HOST}",
        "FREE_AT_HOME_USERNAME": "{env:FREE_AT_HOME_USERNAME}",
        "FREE_AT_HOME_PASSWORD": "{env:FREE_AT_HOME_PASSWORD}"
      }
    }
  }
}
```

Update: `uvx --refresh-package freeathome-mcp --from git+https://github.com/alexzaak/freeathome-mcp.git freeathome-mcp`.

## CLI

```bash
freeathome info
freeathome list --controllable
freeathome list --room Bad --capability dim
freeathome dim <device> <channel> 30 --dry-run
freeathome dim <device> <channel> 30 --yes
```

`--json` gives machine output. Writes need `--yes` (or `--dry-run`); exit code 3 means the
write was sent but not verified. With no arguments, the CLI starts a REPL.

## Backups

The local REST API has no backup endpoints, so `freeathome backup` uses the SysAP's
XMPP-over-WebSocket RPC (`/xmpp-websocket/`, SCRAM-SHA-1 login with the same user), like the
web UI does. Read-only: it never creates, restores or deletes backups.

```bash
freeathome backup list                          # id, date, name, creator, firmware, size
freeathome backup export --dir ~/fah-backups    # every stored backup; existing files are skipped
freeathome backup export --dir ~/fah-backups --latest
```

Files are named `free@home_<YYYYMMDDTHHMM>_<name>_<signature>.fhbackup` and are the same
bytes the web UI saves via "Exportieren" (`RemoteInterface.getBackup`). They contain the full
installation configuration: store them like secrets. CLI only, not exposed as an MCP tool.

## Development

```bash
devbox run -- uv venv .venv
devbox run install
devbox run test-unit     # offline
devbox run test          # + live read-only E2E (needs FREE_AT_HOME_* env)
```

Details: [FREEATHOME.md](FREEATHOME.md) (protocol), [TEST.md](freeathome_mcp/tests/TEST.md),
[skills/freeathome/SKILL.md](skills/freeathome/SKILL.md).

## License

MIT

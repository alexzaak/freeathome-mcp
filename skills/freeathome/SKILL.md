---
name: "freeathome"
description: "Read and control a Busch-Jaeger/ABB free@home installation (lights, dimmers, blinds, room thermostats) via the SysAP local API, using the freeathome CLI or the freeathome-mcp MCP server."
---

# freeathome

Talks to the free@home System Access Point (SysAP) local REST API.

## Setup
Env: `FREE_AT_HOME_LOCAL_HOST`, `FREE_AT_HOME_USERNAME`, `FREE_AT_HOME_PASSWORD`
(user needs "Local API" enabled), optional `FREE_AT_HOME_VERIFY_TLS`, `FREE_AT_HOME_TIMEOUT`.

## CLI (`--json` for machine output; no subcommand = REPL)
| Command | Purpose |
|---|---|
| `freeathome info` / `config` | system info / effective config (no secrets) |
| `freeathome rooms` | floors and rooms |
| `freeathome list [--room R] [--capability C] [--controllable] [-q TEXT]` | channels with capabilities + state |
| `freeathome channel DEV CH` | all datapoints of a channel |
| `freeathome get DEV CH DP` | read one datapoint |
| `freeathome switch DEV CH on\|off` | write (needs `--yes` or `--dry-run`) |
| `freeathome dim DEV CH 0..100` | write; 0 = switch off |
| `freeathome blind DEV CH 0..100` | write; 0 = open, 100 = closed |
| `freeathome setpoint DEV CH 21.5` | write; 7..30 °C, 0.5 steps |
| `freeathome blind-stop DEV CH` | experimental, not exposed via MCP |

Exit codes: 0 ok, 1 error, 2 write without `--yes`/`--dry-run`, 3 written but not verified.

## Agent guidance
1. `list --controllable --json` (or MCP `list_channels`) to find device + channel ids.
2. Run the write as a dry run, show the plan to the user, apply only after explicit approval.
3. Check `verified` in the result; blinds may take up to 60 s.

# TEST.md — freeathome-mcp

## Part 1 — Test plan

| File | Kind | Planned |
|---|---|---|
| `test_core.py` | unit, synthetic config, fake client | ~20 |
| `test_mcp.py` | MCP tool list / dry-run / errors (offline) | ~6 |
| `test_full_e2e.py` | live SysAP reads + CLI subprocess + MCP stdio | ~8 |

**Unit (`model.py`, `control.py`, `fah_backend.py`)**
- capability detection by pairing id: actuator vs. sensor (reversed pairings), dimmer, blind, RTC
- state extraction, number parsing, empty values skipped
- rooms / channel filters (room, capability, controllable, query), unknown device/channel errors
- control: dry run never writes; confirm writes the right datapoint/value; read-back verified /
  not verified; range validation (dim, blind, setpoint); unsupported capability rejected
- backend: config precedence and defaults, no secrets in `public()`, id validation,
  lockout guard (no second request after 401)

**MCP (`mcp_server.py`)**
- exact tool list = read tools + `PROVEN_WRITES`; unproven/raw write tools absent
- write tools default to dry run; errors are mapped to clear messages

**E2E (live, read-only; needs `FREE_AT_HOME_*` env)**
- `system_info` online with devices; rooms non-empty; controllable channels found
- `get_datapoint` equals the value in `/configuration` for a switch channel
- dry-run write against a real channel (nothing written) returns plan + current value
- CLI subprocess: `--help`, `--json info`, `list --controllable`, write without `--yes` exits 2
- MCP over stdio: list tools, call `system_info`

**Workflows**
- "Which lights are on?": list_channels(capability=switch) → filter `info_on_off == 1`
- "Plan to close the bedroom blind": list → get_channel → set_blind_position dry run

## Part 2 — Results

Run: `devbox run test` against a live SysAP (firmware 3.6.0), 2026-11-27.

```
freeathome_mcp/tests/test_core.py::test_capabilities_actuator PASSED     [  2%]
freeathome_mcp/tests/test_core.py::test_sensor_not_controllable PASSED   [  5%]
freeathome_mcp/tests/test_core.py::test_blind_and_rtc_caps PASSED        [  7%]
freeathome_mcp/tests/test_core.py::test_state_numbers PASSED             [ 10%]
freeathome_mcp/tests/test_core.py::test_state_skips_empty PASSED         [ 12%]
freeathome_mcp/tests/test_core.py::test_rooms PASSED                     [ 15%]
freeathome_mcp/tests/test_core.py::test_unnamed_channels_hidden PASSED   [ 17%]
freeathome_mcp/tests/test_core.py::test_filters PASSED                   [ 20%]
freeathome_mcp/tests/test_core.py::test_get_channel_errors PASSED        [ 23%]
freeathome_mcp/tests/test_core.py::test_get_channel_detail PASSED        [ 25%]
freeathome_mcp/tests/test_core.py::test_system_info PASSED               [ 28%]
freeathome_mcp/tests/test_core.py::test_dry_run_never_writes PASSED      [ 30%]
freeathome_mcp/tests/test_core.py::test_switch_confirm_verified PASSED   [ 33%]
freeathome_mcp/tests/test_core.py::test_not_verified PASSED              [ 35%]
freeathome_mcp/tests/test_core.py::test_dim_and_range PASSED             [ 38%]
freeathome_mcp/tests/test_core.py::test_dim_zero_is_switch_off PASSED    [ 41%]
freeathome_mcp/tests/test_core.py::test_blind_range_and_write PASSED     [ 43%]
freeathome_mcp/tests/test_core.py::test_setpoint_rounding_and_range PASSED [ 46%]
freeathome_mcp/tests/test_core.py::test_unsupported_capability PASSED    [ 48%]
freeathome_mcp/tests/test_core.py::test_sensor_write_rejected PASSED     [ 51%]
freeathome_mcp/tests/test_core.py::test_config_defaults PASSED           [ 53%]
freeathome_mcp/tests/test_core.py::test_config_requires_host PASSED      [ 56%]
freeathome_mcp/tests/test_core.py::test_flag_overrides_env PASSED        [ 58%]
freeathome_mcp/tests/test_core.py::test_dp_path_validation PASSED        [ 61%]
freeathome_mcp/tests/test_core.py::test_lockout_guard PASSED             [ 64%]
freeathome_mcp/tests/test_full_e2e.py::test_system_online PASSED         [ 66%]
freeathome_mcp/tests/test_full_e2e.py::test_rooms_and_controllable PASSED [ 69%]
freeathome_mcp/tests/test_full_e2e.py::test_get_datapoint_matches_config PASSED [ 71%]
freeathome_mcp/tests/test_full_e2e.py::test_dry_run_live PASSED          [ 74%]
freeathome_mcp/tests/test_full_e2e.py::test_cli_help PASSED              [ 76%]
freeathome_mcp/tests/test_full_e2e.py::test_cli_json_info PASSED         [ 79%]
freeathome_mcp/tests/test_full_e2e.py::test_cli_write_needs_yes PASSED   [ 82%]
freeathome_mcp/tests/test_full_e2e.py::test_mcp_stdio PASSED             [ 84%]
freeathome_mcp/tests/test_mcp.py::test_exact_tool_list PASSED            [ 87%]
freeathome_mcp/tests/test_mcp.py::test_only_proven_writes_exposed PASSED [ 89%]
freeathome_mcp/tests/test_mcp.py::test_all_writes_dry_run_by_default PASSED [ 92%]
freeathome_mcp/tests/test_mcp.py::test_read_tools PASSED                 [ 94%]
freeathome_mcp/tests/test_mcp.py::test_error_mapping PASSED              [ 97%]
freeathome_mcp/tests/test_mcp.py::test_write_descriptions_require_approval PASSED [100%]
============================== 39 passed in 4.36s ==============================
```

**Summary:** 39 tests, 39 passed (26 unit, 6 MCP offline, 7 live E2E incl. CLI subprocess and MCP stdio).

**Live write tests** (manual, with owner consent, original state restored each time; not part of the suite):
switch on/off, dim 10 % -> off, thermostat setpoint +0.5 °C and back, blind 100 -> 90 -> 100 %.
All verified by actuator feedback datapoints. `stop_blind` was only sent to a stationary blind
(no feedback datapoint) and is therefore not exposed.

**Gaps:** live suite does not write (by design); blind move/stop and slats untested live;
scenes, timers, the cloud API and push updates (websocket) are not implemented.

# FREEATHOME.md — protocol notes

Facts below come from live probing of a SysAP (firmware 3.6.0) and from the official ABB
free@home local API documentation (pairing IDs). Nothing here is vendor-guaranteed.

## Transport

- SysAP web UI at `https://<host>/`, self-signed certificate.
- `GET /settings.json` — **unauthenticated**: firmware version, users (name, role, UUID,
  permissions). Used only during exploration; the tool does not call it.
- Local REST API at `/fhapi/v1/api/rest`, **HTTP Basic** with the user **name** (not the
  UUID) and password. The user needs "Local API" enabled on the SysAP. A wrong
  combination returns `401`; the client stops after the first 401 (lockout guard).
  (The reference TypeScript project uses the older XMPP/WebSocket interface instead.)

| Method | Path | Notes |
|---|---|---|
| GET | `/configuration` | `{<sysap-uuid>: {sysapName, sysap, devices, floorplan, users}}`; the local SysAP uuid is `00000000-0000-0000-0000-000000000000` |
| GET | `/datapoint/<sysap>/<device>.<channel>.<dp>` | `{<sysap>: {values: ["…"]}}` |
| PUT | `/datapoint/<sysap>/<device>.<channel>.<dp>` | body = value as text, answer `{<sysap>: {result: "OK"}}` |

## Data model

`devices[<serial>].channels[chXXXX]` with `displayName`, `functionID` (hex string),
`floor`/`room` (keys into `floorplan.floors[f].rooms[r]`), `inputs` (`idpXXXX`) and
`outputs` (`odpXXXX`). Each datapoint has a `pairingID` and a string `value`.
Channels with empty `functionID` are unused.

Commands are written to **inputs** of the actuator channel; state is read from its
**outputs**. Wall sensors carry the same pairing IDs the other way round, which is how the
tool tells actuators from sensors.

| Feature | input pairing | output pairing | values |
|---|---|---|---|
| switch | 1 | 256 | `0`/`1` |
| dim | 17 | 272 | 0..100; **writing 0 keeps the light on** → tool sends switch-off |
| blind position | 35 | 289 | 0 = open, 100 = closed; feedback follows motor travel |
| blind move | 32 | 288 | 0 up / 1 down (not exposed) |
| blind stop | 33 | – | no feedback (not exposed) |
| RTC setpoint | 320 | 51 | °C; measured temperature on 304 |

## Settings tiers

- **Safe (exposed):** switch, dim, blind position, RTC setpoint.
- **Possibly useful, not exposed:** blind move/stop, slats, scenes, eco mode, RTC on/off.
- **Don't touch:** device parameters (`parXXXX`), pairing/config, users, firmware updates.

"""`freeathome` CLI: read the SysAP and run confirm-gated writes.

Writes need --yes; --dry-run only prints the plan. Without either, writes exit 2.
Running `freeathome` without a subcommand starts a small REPL.
"""

import json
import shlex
import sys

import click

from freeathome_mcp.core import backup as backup_core
from freeathome_mcp.core import control, model
from freeathome_mcp.utils.fah_backend import Client, Config, FahError


def _client(ctx):
    if "client" not in ctx.obj:
        ctx.obj["client"] = Client(Config(host=ctx.obj.get("host")))
    return ctx.obj["client"]


def _out(ctx, data, human=None):
    if ctx.obj.get("json") or human is None:
        click.echo(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        human(data)


def _fail(e, code=1):
    click.echo(f"error: {e}", err=True)
    sys.exit(code)


@click.group(invoke_without_command=True)
@click.option("--json", "as_json", is_flag=True, help="Machine-readable JSON output.")
@click.option("--host", help="SysAP URL (overrides FREE_AT_HOME_LOCAL_HOST).")
@click.pass_context
def cli(ctx, as_json, host):
    """free@home (Busch-Jaeger / ABB) local API CLI."""
    ctx.ensure_object(dict)
    ctx.obj.update(json=as_json, host=host)
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_context
def info(ctx):
    """System info (name, model, firmware, device count)."""
    try:
        _out(ctx, model.system_info(_client(ctx).sysap_config()))
    except FahError as e:
        _fail(e)


@cli.command()
@click.pass_context
def config(ctx):
    """Show effective connection config (no secrets)."""
    try:
        _out(ctx, Config(host=ctx.obj.get("host")).public())
    except FahError as e:
        _fail(e)


@cli.command()
@click.pass_context
def rooms(ctx):
    """List floors and rooms."""
    def human(rs):
        for r in rs:
            click.echo(f"{r['floor']:<16} {r['room']:<28} {r['channels']} channels")
    try:
        _out(ctx, model.rooms(_client(ctx).sysap_config()), human)
    except FahError as e:
        _fail(e)


@cli.command("list")
@click.option("--room", help="Exact room name.")
@click.option("--capability", type=click.Choice(sorted(model.FEATURES)))
@click.option("--controllable", is_flag=True, help="Only channels with a known capability.")
@click.option("--query", "-q", help="Substring of name/device/room.")
@click.pass_context
def list_cmd(ctx, room, capability, controllable, query):
    """List channels with capabilities and state."""
    def human(chs):
        for c in chs:
            click.echo(f"{c['device']}.{c['channel']}  {(c['room'] or '-'):<20} "
                       f"{c['name']:<26} {','.join(c['capabilities']) or '-':<28} {c['state']}")
    try:
        cfg = _client(ctx).sysap_config()
        _out(ctx, model.list_channels(cfg, room, capability, controllable, query), human)
    except FahError as e:
        _fail(e)


@cli.command()
@click.argument("device")
@click.argument("channel")
@click.pass_context
def channel(ctx, device, channel):
    """Full detail of one channel incl. all datapoints."""
    try:
        _out(ctx, model.get_channel(_client(ctx).sysap_config(), device, channel))
    except (FahError, KeyError) as e:
        _fail(e)


@cli.command()
@click.argument("device")
@click.argument("channel")
@click.argument("datapoint")
@click.pass_context
def get(ctx, device, channel, datapoint):
    """Read one datapoint live (e.g. `get ABB7... ch0000 odp0000`)."""
    try:
        _out(ctx, {"datapoint": f"{device}.{channel}.{datapoint}",
                   "value": _client(ctx).get_datapoint(device, channel, datapoint)})
    except (FahError, ValueError) as e:
        _fail(e)


def _write(ctx, fn, yes, dry_run, *args):
    if not (yes or dry_run):
        _fail("write needs --yes (apply) or --dry-run (plan only)", 2)
    try:
        res = fn(_client(ctx), *args, confirm=bool(yes and not dry_run))
    except (FahError, KeyError, ValueError) as e:
        _fail(e)
    _out(ctx, res)
    if yes and not dry_run and not res["verified"]:
        sys.exit(3)


def _write_opts(f):
    f = click.option("--yes", is_flag=True, help="Apply the write.")(f)
    return click.option("--dry-run", is_flag=True, help="Only show the plan.")(f)


@cli.command()
@click.argument("device")
@click.argument("channel")
@click.argument("state", type=click.Choice(["on", "off"]))
@_write_opts
@click.pass_context
def switch(ctx, device, channel, state, yes, dry_run):
    """Switch a channel on/off."""
    _write(ctx, control.set_switch, yes, dry_run, device, channel, state == "on")


@cli.command()
@click.argument("device")
@click.argument("channel")
@click.argument("level", type=click.IntRange(0, 100))
@_write_opts
@click.pass_context
def dim(ctx, device, channel, level, yes, dry_run):
    """Set dimmer level 0..100 %."""
    _write(ctx, control.set_dim, yes, dry_run, device, channel, level)


@cli.command()
@click.argument("device")
@click.argument("channel")
@click.argument("position", type=click.IntRange(0, 100))
@_write_opts
@click.pass_context
def blind(ctx, device, channel, position, yes, dry_run):
    """Move blind to position (0=open, 100=closed)."""
    _write(ctx, control.set_blind_position, yes, dry_run, device, channel, position)


@cli.command("blind-stop")
@click.argument("device")
@click.argument("channel")
@_write_opts
@click.pass_context
def blind_stop(ctx, device, channel, yes, dry_run):
    """Stop a moving blind."""
    _write(ctx, control.stop_blind, yes, dry_run, device, channel)


@cli.command()
@click.argument("device")
@click.argument("channel")
@click.argument("celsius", type=float)
@_write_opts
@click.pass_context
def setpoint(ctx, device, channel, celsius, yes, dry_run):
    """Set room thermostat setpoint (°C, 0.5 steps)."""
    _write(ctx, control.set_setpoint, yes, dry_run, device, channel, celsius)


@cli.group()
def backup():
    """SysAP configuration backups (read-only: list and export)."""


def _rpc(ctx):
    from freeathome_mcp.utils.fah_xmpp import XmppRpc
    return XmppRpc(Config(host=ctx.obj.get("host")))


@backup.command("list")
@click.pass_context
def backup_list(ctx):
    """List backups stored on the SysAP."""
    def human(bs):
        for b in bs:
            click.echo(f"{b['id']:>3}  {b['date'] or '?':<16}  {b['name']:<26} "
                       f"{b['user']:<12} fw {b['firmware']:<14} {b['size']:>9} B")
    try:
        with _rpc(ctx) as rpc:
            _out(ctx, backup_core.list_backups(rpc), human)
    except (FahError, ValueError) as e:
        _fail(e)


@backup.command("export")
@click.option("--dir", "directory", required=True, type=click.Path(file_okay=False),
              help="Target directory; existing files are not overwritten.")
@click.option("--latest", is_flag=True, help="Only the newest backup.")
@click.pass_context
def backup_export(ctx, directory, latest):
    """Save backups as .fhbackup files (same format as the web UI export)."""
    def human(bs):
        for b in bs:
            click.echo(f"{b['status']:<8} {b['file']}")
    try:
        with _rpc(ctx) as rpc:
            res = backup_core.export_backups(rpc, directory, latest)
    except (FahError, ValueError, OSError) as e:
        _fail(e)
    if not res:
        _fail("no backups found on the SysAP")
    _out(ctx, res, human)


@cli.command()
@click.pass_context
def repl(ctx):
    """Interactive shell (default without subcommand)."""
    click.echo("free@home CLI — type 'help' or 'quit'.")
    while True:
        try:
            line = input("freeathome> ").strip()
        except (EOFError, KeyboardInterrupt):
            click.echo()
            break
        if line in ("quit", "exit"):
            break
        if not line:
            continue
        args = ["--help"] if line == "help" else shlex.split(line)
        if args and args[0] == "repl":
            continue
        try:
            cli.main(args=(["--json"] if ctx.obj.get("json") else []) + args,
                     prog_name="freeathome", obj=dict(ctx.obj), standalone_mode=False)
        except SystemExit:
            pass
        except click.ClickException as e:
            e.show()


def main():
    cli(obj={})


if __name__ == "__main__":
    main()

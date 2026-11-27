"""SysAP configuration backups: list and export (read-only).

Backups are addressed by a numeric id (0..n, contiguous). RemoteInterface.getBackup(id)
returns the backup XML, the same bytes the web UI saves as `free@home_<name>.fhbackup`
via "Exportieren". An unused id returns `<error>1</error>`.
"""

import os
import re
from datetime import datetime
from xml.etree import ElementTree as ET

MAX_ID = 256
EMPTY_STREAK = 3


def parse_header(data: bytes):
    """Metadata from a backup's <header> (no full parse of the ~1 MB body)."""
    head = data[:8192].decode("utf-8", "replace")
    root = re.search(r"<backup\b[^>]*>", head)
    hdr = re.search(r"<header>.*?</header>", head, re.S)
    if not root or not hdr:
        raise ValueError("not a free@home backup")
    attrs = dict(re.findall(r'(\w+)="([^"]*)"', root.group(0)))
    values = {e.get("name"): (e.text or "") for e in ET.fromstring(hdr.group(0)).findall("value")}
    date = values.get("date", "")
    try:
        iso = datetime.strptime(date, "%Y%m%d%H%M").strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        iso = None
    return {"name": values.get("name", ""), "date": iso, "user": values.get("user", ""),
            "comment": values.get("comment", ""), "devices": int(values.get("devices") or 0),
            "firmware": f"{attrs.get('mrhaVersion', '?')}-{attrs.get('mrhaBuild', '?')}",
            "signature": attrs.get("signature", ""), "size": len(data)}


def filename(meta):
    """Stable, sortable file name; unique per backup via the signature."""
    stamp = (meta["date"] or "unknown").replace(":", "").replace("-", "")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", meta["name"]).strip("-") or "backup"
    return f"free@home_{stamp}_{slug}_{meta['signature'] or 'nosig'}.fhbackup"


def _is_empty(data):
    return not data or data.strip().startswith(b"<error>")


def iter_backups(rpc):
    """Yield (id, bytes) for every stored backup."""
    empty = 0
    for i in range(MAX_ID):
        data = rpc.call("RemoteInterface.getBackup", i)
        if isinstance(data, str):
            data = data.encode()
        if _is_empty(data):
            empty += 1
            if empty >= EMPTY_STREAK:
                return
            continue
        empty = 0
        yield i, data


def list_backups(rpc):
    return [{"id": i, **parse_header(d)} for i, d in iter_backups(rpc)]


def export_backups(rpc, directory, latest=False):
    """Write backups to `directory`, skipping files that already exist.

    Returns one entry per backup with `file` and `status` (`written` / `exists`).
    """
    os.makedirs(directory, exist_ok=True)
    items = [(i, parse_header(d), d) for i, d in iter_backups(rpc)]
    if latest and items:
        items = [max(items, key=lambda t: t[1]["date"] or "")]
    out = []
    for i, meta, data in items:
        path = os.path.join(directory, filename(meta))
        if os.path.exists(path):
            status = "exists"
        else:
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
            status = "written"
        out.append({"id": i, **meta, "file": path, "status": status})
    return out

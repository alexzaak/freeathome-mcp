"""Minimal XMPP-over-WebSocket RPC client for the SysAP (used for backups).

The local REST API has no backup endpoints. The SysAP web UI talks XMPP over
WebSocket (<host>/xmpp-websocket/, RFC 7395 framing) and calls XML-RPC methods
(XEP-0009, jabber:iq:rpc) on the rpc JID published in <host>/settings.json.

Login: SASL SCRAM-SHA-1 (RFC 5802) with the user's JID local part; the JID is
looked up by user *name* in settings.json. Same credentials as the REST client.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.request
import uuid
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from freeathome_mcp.utils.fah_backend import Config, FahAuthError, FahError, FahUnreachable

DOMAIN = "busch-jaeger.de"
WS_PATH = "/xmpp-websocket/"
OPEN = f'<open xmlns="urn:ietf:params:xml:ns:xmpp-framing" to="{DOMAIN}" version="1.0"/>'


def _b64(b):
    return base64.b64encode(b).decode()


def scram_client_final(password, client_first_bare, server_first):
    """Return the SCRAM-SHA-1 client-final-message for the given exchange (RFC 5802)."""
    attrs = dict(kv.split("=", 1) for kv in server_first.split(","))
    if not attrs.get("r", "").startswith(client_first_bare.split("r=", 1)[1]):
        raise FahAuthError("SCRAM server nonce does not extend the client nonce")
    salted = hashlib.pbkdf2_hmac("sha1", password.encode(), base64.b64decode(attrs["s"]), int(attrs["i"]))
    client_key = hmac.new(salted, b"Client Key", hashlib.sha1).digest()
    stored_key = hashlib.sha1(client_key).digest()
    without_proof = f"c=biws,r={attrs['r']}"
    auth_msg = f"{client_first_bare},{server_first},{without_proof}".encode()
    sig = hmac.new(stored_key, auth_msg, hashlib.sha1).digest()
    proof = bytes(a ^ b for a, b in zip(client_key, sig))
    return f"{without_proof},p={_b64(proof)}"


def _rpc_value(v):
    if isinstance(v, bool):
        return f"<value><boolean>{int(v)}</boolean></value>"
    if isinstance(v, int):
        return f"<value><int>{v}</int></value>"
    return f"<value><string>{escape(str(v))}</string></value>"


def parse_rpc_value(el):
    """Convert an XML-RPC <value> element into a Python value (subset used by the SysAP)."""
    kids = list(el)
    if not kids:
        return el.text or ""
    c = kids[0]
    tag = c.tag.split("}")[-1]
    if tag in ("int", "i4"):
        return int(c.text)
    if tag == "boolean":
        return c.text == "1"
    if tag == "base64":
        return base64.b64decode(c.text or "")
    if tag == "nil":
        return None
    if tag == "array":
        data = next(iter(c), None)
        return [parse_rpc_value(v) for v in (data if data is not None else [])]
    if tag == "struct":
        out = {}
        for m in c:
            name = next(x for x in m if x.tag.split("}")[-1] == "name").text
            out[name] = parse_rpc_value(next(x for x in m if x.tag.split("}")[-1] == "value"))
        return out
    return c.text or ""


class XmppRpc:
    """One authenticated XMPP session to the SysAP. Use as a context manager."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.ws = None
        self.rpc_jid = None

    # --- transport -------------------------------------------------------
    def _settings(self):
        req = urllib.request.Request(self.cfg.host + "/settings.json")
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.timeout, context=self.cfg.ssl_context()) as r:
                return json.loads(r.read())
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise FahUnreachable(f"cannot read settings.json from {self.cfg.host}: {e}") from None

    def _send(self, s):
        self.ws.send(s)

    def _recv_until(self, pattern, timeout=None):
        timeout = timeout or self.cfg.timeout
        while True:
            try:
                m = self.ws.recv(timeout=timeout)
            except TimeoutError:
                raise FahError(f"SysAP did not answer within {timeout:.0f}s") from None
            if isinstance(m, bytes):
                m = m.decode()
            if re.search(pattern, m):
                return m
            if "<failure" in m:
                raise FahAuthError("XMPP login rejected: wrong user/password") from None

    def connect(self):
        try:
            from websockets.sync.client import connect as ws_connect
        except ImportError:  # pragma: no cover
            raise FahError("backups need the 'websockets' package (pip install websockets)") from None
        settings = self._settings()
        user = next((u for u in settings.get("users", [])
                     if u.get("name", "").lower() == self.cfg.username.lower()), None)
        if not user:
            raise FahAuthError(f"user {self.cfg.username!r} not found on the SysAP")
        self.rpc_jid = settings.get("rpcJid", f"mrha@{DOMAIN}/rpc")
        url = re.sub(r"^http", "ws", self.cfg.host) + WS_PATH
        try:
            self.ws = ws_connect(url, subprotocols=["xmpp"], ssl=self.cfg.ssl_context(),
                                 max_size=None, open_timeout=self.cfg.timeout)
        except OSError as e:
            raise FahUnreachable(f"XMPP WebSocket unreachable at {url}: {e}") from None

        self._send(OPEN)
        self._recv_until(r"SCRAM-SHA-1")
        first_bare = f"n={user['jid'].split('@')[0]},r={_b64(os.urandom(18))}"
        self._send('<auth xmlns="urn:ietf:params:xml:ns:xmpp-sasl" mechanism="SCRAM-SHA-1">'
                   f"{_b64(('n,,' + first_bare).encode())}</auth>")
        m = self._recv_until(r"<challenge")
        server_first = base64.b64decode(re.search(r">([^<]+)</challenge>", m).group(1)).decode()
        final = scram_client_final(self.cfg.password, first_bare, server_first)
        self._send(f'<response xmlns="urn:ietf:params:xml:ns:xmpp-sasl">{_b64(final.encode())}</response>')
        self._recv_until(r"<success")

        self._send(OPEN)
        self._recv_until(r"urn:ietf:params:xml:ns:xmpp-bind")
        self._send("<iq type='set' id='bind_1'><bind xmlns='urn:ietf:params:xml:ns:xmpp-bind'>"
                   f"<resource>freeathome-{uuid.uuid4().hex[:6]}</resource></bind></iq>")
        self._recv_until(r"bind_1")
        self._send(f"<iq to='{DOMAIN}' type='set' id='sess_1'>"
                   "<session xmlns='urn:ietf:params:xml:ns:xmpp-session'/></iq>")
        self._recv_until(r"sess_1")
        return self

    def close(self):
        if self.ws:
            try:
                self._send('<close xmlns="urn:ietf:params:xml:ns:xmpp-framing"/>')
            finally:
                self.ws.close()
                self.ws = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    # --- RPC ---------------------------------------------------------------
    def call(self, method, *params, timeout=120):
        iid = "rpc_" + uuid.uuid4().hex[:8]
        ps = "".join(f"<param>{_rpc_value(p)}</param>" for p in params)
        self._send(f"<iq type='set' to='{self.rpc_jid}' id='{iid}'><query xmlns='jabber:iq:rpc'>"
                   f"<methodCall><methodName>{method}</methodName><params>{ps}</params></methodCall>"
                   "</query></iq>")
        root = ET.fromstring(self._recv_until(iid, timeout=timeout))
        if root.get("type") == "error" or root.find(".//{*}fault") is not None:
            raise FahError(f"RPC {method} failed: {ET.tostring(root).decode()[:300]}")
        v = root.find(".//{*}param/{*}value")
        return None if v is None else parse_rpc_value(v)

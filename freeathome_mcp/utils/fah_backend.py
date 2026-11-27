"""HTTP client for the free@home local REST API (SysAP firmware >= 2.6, "Local API" enabled).

Endpoints (base: <host>/fhapi/v1/api/rest):
  GET  /configuration                                   full device/floorplan dump
  GET  /datapoint/<sysap>/<device>.<channel>.<dp>       read one datapoint
  PUT  /datapoint/<sysap>/<device>.<channel>.<dp>       write one datapoint (body = value)

Auth: HTTP Basic with the SysAP user *name* (not its UUID) and password.
The SysAP ships a self-signed certificate, so TLS verification is off by default
(FREE_AT_HOME_VERIFY_TLS=true or a CA bundle path enables it).
"""

import base64
import json
import os
import ssl
import urllib.error
import urllib.request

DEFAULT_SYSAP = "00000000-0000-0000-0000-000000000000"
DEFAULT_TIMEOUT = 15.0
API_PATH = "/fhapi/v1/api/rest"


class FahError(RuntimeError):
    """Generic backend error."""


class FahUnreachable(FahError):
    """SysAP could not be reached."""


class FahAuthError(FahError):
    """Login rejected. Further calls are blocked in this process to avoid a lockout."""


def _bool_env(v):
    return str(v).strip().lower() in ("1", "true", "yes", "on")


class Config:
    """Connection settings. Precedence: explicit argument > env > default."""

    def __init__(self, host=None, username=None, password=None, verify_tls=None, timeout=None):
        env = os.environ
        h = host or env.get("FREE_AT_HOME_LOCAL_HOST")
        if not h:
            raise FahError("FREE_AT_HOME_LOCAL_HOST is not set (e.g. https://sysap.local)")
        h = h.rstrip("/")
        if not h.startswith(("http://", "https://")):
            h = "https://" + h
        self.host = h
        self.username = username or env.get("FREE_AT_HOME_USERNAME") or "installer"
        self.password = password if password is not None else env.get("FREE_AT_HOME_PASSWORD", "")
        v = verify_tls if verify_tls is not None else env.get("FREE_AT_HOME_VERIFY_TLS", "false")
        self.verify_tls = v  # bool, "true"/"false" or CA bundle path
        self.timeout = float(timeout or env.get("FREE_AT_HOME_TIMEOUT") or DEFAULT_TIMEOUT)
        self.sysap = env.get("FREE_AT_HOME_SYSAP_ID") or DEFAULT_SYSAP

    def ssl_context(self):
        if not self.host.startswith("https://"):
            return None
        v = self.verify_tls
        if isinstance(v, str) and v and not v.lower() in ("0", "1", "true", "false", "yes", "no", "on", "off"):
            return ssl.create_default_context(cafile=os.path.expanduser(v))
        if v is True or (isinstance(v, str) and _bool_env(v)):
            return ssl.create_default_context()
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def public(self):
        """Config without secrets (for status output)."""
        return {"host": self.host, "username": self.username,
                "password_set": bool(self.password), "verify_tls": self.verify_tls,
                "timeout": self.timeout, "sysap": self.sysap}


class Client:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._auth_failed = False

    def _request(self, method, path, body=None):
        if self._auth_failed:
            raise FahAuthError("previous login was rejected; refusing to retry (lockout guard). "
                               "Check FREE_AT_HOME_USERNAME/PASSWORD and the 'Local API' "
                               "setting of the user, then restart.")
        url = self.cfg.host + API_PATH + path
        token = base64.b64encode(f"{self.cfg.username}:{self.cfg.password}".encode()).decode()
        data = body.encode() if isinstance(body, str) else body
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Authorization": "Basic " + token,
                                              "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.timeout,
                                        context=self.cfg.ssl_context()) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                self._auth_failed = True
                raise FahAuthError("authentication failed (HTTP 401): wrong user/password or "
                                   "'Local API' not enabled for this user") from None
            raise FahError(f"HTTP {e.code} for {method} {path}: "
                           f"{e.read()[:200].decode(errors='replace')}") from None
        except (urllib.error.URLError, OSError) as e:
            raise FahUnreachable(f"SysAP unreachable at {self.cfg.host}: {e}") from None
        try:
            return json.loads(raw)
        except ValueError:
            raise FahError(f"non-JSON answer for {method} {path}: {raw[:200]!r}") from None

    # --- API -------------------------------------------------------------
    def configuration(self):
        return self._request("GET", "/configuration")

    def sysap_config(self):
        conf = self.configuration()
        if self.cfg.sysap in conf:
            return conf[self.cfg.sysap]
        if len(conf) == 1:
            return next(iter(conf.values()))
        raise FahError(f"SysAP id {self.cfg.sysap} not in configuration: {list(conf)}")

    def _dp_path(self, device, channel, dp):
        for part in (device, channel, dp):
            if not part or any(c in str(part) for c in "./?#% "):
                raise ValueError(f"invalid id component: {part!r}")
        return f"/datapoint/{self.cfg.sysap}/{device}.{channel}.{dp}"

    def get_datapoint(self, device, channel, dp):
        res = self._request("GET", self._dp_path(device, channel, dp))
        values = (res.get(self.cfg.sysap) or next(iter(res.values()), {})).get("values")
        if not values:
            raise FahError(f"no value returned for {device}.{channel}.{dp}: {res}")
        return values[0]

    def set_datapoint(self, device, channel, dp, value):
        res = self._request("PUT", self._dp_path(device, channel, dp), str(value))
        result = (res.get(self.cfg.sysap) or next(iter(res.values()), {})).get("result")
        if str(result).upper() != "OK":
            raise FahError(f"SysAP rejected write {device}.{channel}.{dp}={value}: {res}")
        return result

#!/usr/bin/env python3
"""Small Home Assistant CLI for operating on a live HA server (stdlib only).

Talks to the REST and WebSocket APIs with a long-lived access token. The token
is never printed or passed on the command line; it is read from the first of:

    $HA_TOKEN_FILE
    ~/.config/home-assistant/token
    ~/.config/tesla-export/ha_token

Server URL: $HA_URL (default http://homeassistant.local:8123).

Read-only commands:
    ha.py whoami                         user, admin flag, HA version
    ha.py states [GLOB]                  entity_id / state / name, e.g. 'light.*'
    ha.py state ENTITY_ID                full state + attributes as JSON
    ha.py devices [GLOB]                 device registry (name, model, integration)
    ha.py template 'JINJA'               render a template server-side
    ha.py logs [--all]                   system log (warnings/errors)
    ha.py automation-get ID              UI automation config (by automation id)
    ha.py blueprints [DOMAIN]            installed blueprints (default: automation)
    ha.py ws TYPE [JSON]                 raw WebSocket command

Commands that change the server:
    ha.py call DOMAIN.SERVICE [JSON]     call a service (data as JSON)
    ha.py automation-put ID FILE.yaml    create/replace a UI automation
    ha.py blueprint-install FILE.yaml [--domain automation] [--path AnalyticsEarth/name.yaml] [--force]
    ha.py backup                         create a backup now (Supervisor local storage)
"""
import base64, fnmatch, json, os, secrets, socket, ssl, struct, sys
import urllib.error, urllib.request
from urllib.parse import urlparse

URL = os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/")
TOKEN_PATHS = [
    os.environ.get("HA_TOKEN_FILE", ""),
    "~/.config/home-assistant/token",
    "~/.config/tesla-export/ha_token",
]


def token():
    for p in TOKEN_PATHS:
        p = os.path.expanduser(p) if p else ""
        if p and os.path.isfile(p):
            return open(p).read().strip()
    sys.exit("No HA token found. Looked in: " + ", ".join(p for p in TOKEN_PATHS if p))


# ---------------------------------------------------------------- REST

def rest(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, method=method, headers={
        "Authorization": "Bearer " + token(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code} {method} {path}: {e.read()[:500].decode(errors='replace')}")
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode(errors="replace")


# ----------------------------------------------------------- WebSocket
# Hand-rolled RFC 6455 client: enough for HA's JSON-over-text-frames API.

class WS:
    def __init__(self):
        u = urlparse(URL)
        port = u.port or (443 if u.scheme == "https" else 80)
        s = socket.create_connection((u.hostname, port), timeout=30)
        if u.scheme == "https":
            s = ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname)
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        s.sendall((f"GET /api/websocket HTTP/1.1\r\nHost: {u.hostname}:{port}\r\n"
                   f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += s.recv(4096)
        head, self.buf = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0] + b" ":
            raise RuntimeError("handshake failed: " + head.split(b"\r\n")[0].decode())
        self.s, self.n = s, 0
        s.settimeout(300)
        assert self._recv()["type"] == "auth_required"
        self._send({"type": "auth", "access_token": token()})
        if self._recv()["type"] != "auth_ok":
            sys.exit("HA auth failed (token rejected)")

    def _send(self, obj):
        p = json.dumps(obj).encode()
        n = len(p)
        h = b"\x81" + (struct.pack("!B", n | 0x80) if n < 126 else
                       struct.pack("!BH", 126 | 0x80, n) if n < 65536 else
                       struct.pack("!BQ", 127 | 0x80, n))
        m = secrets.token_bytes(4)
        self.s.sendall(h + m + bytes(b ^ m[i % 4] for i, b in enumerate(p)))

    def _need(self, n):
        while len(self.buf) < n:
            d = self.s.recv(65536)
            if not d:
                raise RuntimeError("socket closed")
            self.buf += d

    def _recv(self):
        msg = b""
        while True:
            self._need(2)
            fin, op, ln, off = self.buf[0] & 0x80, self.buf[0] & 0x0F, self.buf[1] & 0x7F, 2
            if ln == 126:
                self._need(4); ln = struct.unpack("!H", self.buf[2:4])[0]; off = 4
            elif ln == 127:
                self._need(10); ln = struct.unpack("!Q", self.buf[2:10])[0]; off = 10
            self._need(off + ln)
            payload, self.buf = self.buf[off:off + ln], self.buf[off + ln:]
            if op == 8:
                raise RuntimeError("server closed connection")
            if op in (0, 1, 2):
                msg += payload
                if fin:
                    return json.loads(msg)

    def call(self, msg_type, **extra):
        self.n += 1
        self._send({"id": self.n, "type": msg_type, **extra})
        while True:
            m = self._recv()
            if m.get("id") == self.n and m.get("type") == "result":
                if not m.get("success"):
                    sys.exit(f"{msg_type} failed: {json.dumps(m.get('error'))}")
                return m.get("result")


def ws(msg_type, **extra):
    c = WS()
    try:
        return c.call(msg_type, **extra)
    finally:
        c.s.close()


# ------------------------------------------------------------ commands

def out(obj):
    print(json.dumps(obj, indent=2, default=str))


def load_yaml(path):
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML needed for this command (run with `uv run` or pip install pyyaml)")
    class Loader(yaml.SafeLoader):
        pass
    # Blueprints use HA-only tags (!input, !secret, ...); keep their values as plain data.
    Loader.add_multi_constructor("!", lambda loader, suffix, node: loader.construct_scalar(node)
                                 if isinstance(node, yaml.ScalarNode) else None)
    with open(path) as f:
        text = f.read()
    return text, yaml.load(text, Loader=Loader)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__); return
    cmd, args = argv[0], argv[1:]

    if cmd == "whoami":
        u, c = ws("auth/current_user"), ws("get_config")
        print(f"user={u['name']} admin={u['is_admin']} owner={u['is_owner']} "
              f"ha={c['version']} tz={c['time_zone']} url={URL}")

    elif cmd == "states":
        pat = args[0] if args else "*"
        for s in sorted(ws("get_states"), key=lambda s: s["entity_id"]):
            if fnmatch.fnmatch(s["entity_id"], pat):
                print(f"{s['entity_id']}\t{s['state']}\t{s['attributes'].get('friendly_name', '')}")

    elif cmd == "state":
        out(rest("GET", f"/api/states/{args[0]}"))

    elif cmd == "devices":
        pat = (args[0] if args else "*").lower()
        entries = {e["entry_id"]: e["domain"] for e in ws("config_entries/get")}
        for d in sorted(ws("config/device_registry/list"), key=lambda d: d.get("name_by_user") or d.get("name") or ""):
            name = d.get("name_by_user") or d.get("name") or ""
            doms = ",".join(sorted({entries.get(e, "?") for e in d.get("config_entries", [])}))
            line = f"{name}\t{d.get('manufacturer') or ''} {d.get('model') or ''}\t{doms}\t{d['id']}"
            if fnmatch.fnmatch(line.lower(), f"*{pat}*" if "*" not in pat else pat):
                print(line)

    elif cmd == "template":
        print(rest("POST", "/api/template", {"template": args[0]}))

    elif cmd == "logs":
        entries = ws("system_log/list")
        if "--all" not in args:
            entries = [e for e in entries if e["level"] in ("WARNING", "ERROR", "CRITICAL")]
        for e in sorted(entries, key=lambda e: -e.get("timestamp", 0)):
            print(f"[{e['level']}] x{e.get('count', 1)} {e['name']}: {e['message'][0][:300]}")

    elif cmd == "automation-get":
        out(rest("GET", f"/api/config/automation/config/{args[0]}"))

    elif cmd == "automation-put":
        _, cfg = load_yaml(args[1])
        cfg.setdefault("id", args[0])
        out(rest("POST", f"/api/config/automation/config/{args[0]}", cfg))
        out(ws("call_service", domain="automation", service="reload"))

    elif cmd == "blueprints":
        out(sorted(ws("blueprint/list", domain=args[0] if args else "automation")))

    elif cmd == "blueprint-install":
        text, bp = load_yaml(args[0])
        domain = args[args.index("--domain") + 1] if "--domain" in args else bp["blueprint"]["domain"]
        path = (args[args.index("--path") + 1] if "--path" in args
                else "AnalyticsEarth/" + os.path.basename(args[0]))
        out(ws("blueprint/save", domain=domain, path=path, yaml=text,
               allow_override="--force" in args))
        print(f"saved blueprints/{domain}/{path}")

    elif cmd == "backup":
        out(ws("backup/generate", agent_ids=["hassio.local"], include_homeassistant=True,
               include_database=True, include_all_addons=True, name=None))
        print("backup started; check progress with: ha.py ws backup/info")

    elif cmd == "call":
        domain, service = args[0].split(".", 1)
        data = json.loads(args[1]) if len(args) > 1 else {}
        out(ws("call_service", domain=domain, service=service, service_data=data))

    elif cmd == "ws":
        out(ws(args[0], **(json.loads(args[1]) if len(args) > 1 else {})))

    else:
        sys.exit(f"unknown command {cmd!r}; see --help")


if __name__ == "__main__":
    main(sys.argv[1:])

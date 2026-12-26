"""
WZATCO Projector Remote - backend.

Uses only the Python standard library and the `adb` command-line tool, so it
needs no pip packages. This makes it easy to run on Termux (Android phone).

Install adb:
  - Termux:  pkg install android-tools
  - PC:     download Android platform tools and add to PATH

Run:
  python server.py
Then open http://127.0.0.1:8000 on the phone (or http://<pc-ip>:8000 from a PC).
"""

import asyncio
import base64
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HOST = "0.0.0.0"
PORT = 8000
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

_state = {"host": None, "port": None}
_lock = threading.Lock()


# ---------------- adb helpers ----------------
def _adb_path():
    return shutil.which("adb")


def _run(args, timeout=15):
    adb = _adb_path()
    if not adb:
        raise RuntimeError(
            "adb not found. Install it: Termux -> 'pkg install android-tools'; "
            "PC -> Android platform tools."
        )
    try:
        r = subprocess.run([adb] + args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError("adb timed out")
    return r


def _target():
    if not _state["host"]:
        raise RuntimeError("Not connected to a projector")
    return "%s:%d" % (_state["host"], _state["port"])


def _shell(cmd):
    r = _run(["-s", _target(), "shell", cmd])
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 and not r.stdout:
        raise RuntimeError("ADB error: %s" % (r.stderr or r.stdout))
    return out.strip()


def _connect(host, port):
    with _lock:
        _run(["disconnect", "%s:%d" % (host, port)])
        r = _run(["connect", "%s:%d" % (host, port)])
        msg = (r.stdout or "") + (r.stderr or "")
        if "connected" not in msg.lower() and "already connected" not in msg.lower():
            raise RuntimeError("Could not connect: %s" % msg.strip())
        r2 = _run(["-s", "%s:%d" % (host, port), "shell", "echo ok"])
        if "ok" not in (r2.stdout or ""):
            _run(["disconnect", "%s:%d" % (host, port)])
            raise RuntimeError("Connected but shell failed: %s" % ((r2.stderr or r2.stdout) or "unknown"))
        _state["host"] = host
        _state["port"] = port


def _disconnect():
    with _lock:
        if _state["host"]:
            try:
                _run(["disconnect", "%s:%d" % (_state["host"], _state["port"])])
            except Exception:
                pass
        _state["host"] = None
        _state["port"] = None


def _scan(ports, subnet=None):
    if subnet:
        net = ipaddress.ip_network(subnet, strict=False)
    else:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        net = ipaddress.ip_network(ip + "/24", strict=False)
    hosts = [str(h) for h in net.hosts()]

    async def probe(host, port):
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=0.6)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            return (host, port)
        except Exception:
            return None

    async def run_all():
        results = []
        batch = 64
        for i in range(0, len(hosts), batch):
            chunk = hosts[i:i + batch]
            tasks = [probe(h, p) for h in chunk for p in ports]
            for r in await asyncio.gather(*tasks):
                if r:
                    results.append({"host": r[0], "port": r[1]})
        return results

    return asyncio.run(run_all())


# ---------------- HTTP handler ----------------
class Handler(BaseHTTPRequestHandler):
    server_version = "ProjRemote/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b"", content_type="application/json", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json")

    def _err(self, msg, code=400):
        self._json(code, {"detail": str(msg)})

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain")

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        q = parse_qs(u.query)
        try:
            if path == "/" or path == "/index.html":
                return self._serve_file(os.path.join(STATIC_DIR, "index.html"))
            if path == "/sw.js":
                return self._serve_file(os.path.join(STATIC_DIR, "sw.js"))
            if path.startswith("/static/"):
                rel = path[len("/static/"):]
                return self._serve_file(os.path.join(STATIC_DIR, rel))
            if path == "/api/status":
                return self._json(200, {"connected": _state["host"] is not None,
                                        "host": _state["host"], "port": _state["port"]})
            if path == "/api/screenshot":
                _shell("screencap -p /sdcard/scr.png")
                out = _shell("base64 /sdcard/scr.png")
                data = base64.b64decode(out.replace("\n", "").replace("\r", ""))
                return self._send(200, data, "image/png")
            if path == "/api/media":
                try:
                    out = _shell("dumpsys media_session")
                except Exception:
                    out = ""
                import re
                pos_m = re.search(r"position=(\d+)", out)
                dur_m = re.search(r"duration=(\d+)", out)
                state_m = re.search(r"state=(\d+)", out)
                position = int(pos_m.group(1)) if pos_m else 0
                duration = int(dur_m.group(1)) if dur_m else 0
                state = int(state_m.group(1)) if state_m else 0
                playing = (state == 3)
                return self._json(200, {"position": position, "duration": duration, "playing": playing, "state": state})
            return self._err("not found", 404)
        except Exception as e:
            return self._err(e, 500)

    def do_POST(self):
        u = urlparse(self.path)
        path = u.path
        q = parse_qs(u.query)
        body = self._body()
        try:
            if path == "/api/connect":
                host = (body.get("host") or "").strip()
                port = int(body.get("port") or 3333)
                if not host:
                    return self._err("host required")
                _connect(host, port)
                return self._json(200, {"ok": True, "host": host, "port": port})
            if path == "/api/disconnect":
                _disconnect()
                return self._json(200, {"ok": True})
            if path == "/api/key":
                _shell("input keyevent %d" % int(body.get("keycode")))
                return self._json(200, {"ok": True})
            if path == "/api/text":
                safe = str(body.get("text") or "").replace(" ", "%s")
                _shell("input text %s" % safe)
                return self._json(200, {"ok": True})
            if path == "/api/shell":
                return self._json(200, {"output": _shell(str(body.get("cmd") or ""))})
            if path == "/api/tap":
                x = int(body.get("x", q.get("x", [0])[0]))
                y = int(body.get("y", q.get("y", [0])[0]))
                _shell("input tap %d %d" % (x, y))
                return self._json(200, {"ok": True})
            if path == "/api/swipe":
                x1 = int(body.get("x1", q.get("x1", [0])[0]))
                y1 = int(body.get("y1", q.get("y1", [0])[0]))
                x2 = int(body.get("x2", q.get("x2", [0])[0]))
                y2 = int(body.get("y2", q.get("y2", [0])[0]))
                dur = int(body.get("dur", q.get("dur", [300])[0]))
                _shell("input swipe %d %d %d %d %d" % (x1, y1, x2, y2, dur))
                return self._json(200, {"ok": True})
            if path == "/api/launch":
                pkg = body.get("package") or q.get("package", [""])[0]
                act = body.get("activity") or q.get("activity", [""])[0]
                if pkg and act:
                    _shell("am start -n %s/%s" % (pkg, act))
                elif pkg:
                    _shell("monkey -p %s -c android.intent.category.LAUNCHER 1" % pkg)
                else:
                    return self._err("package required")
                return self._json(200, {"ok": True})
            if path == "/api/settings":
                target = body.get("target") or q.get("target", ["main"])[0]
                mapping = {
                    "main": "am start -a android.settings.SETTINGS",
                    "display": "am start -a android.settings.DISPLAY_SETTINGS",
                    "sound": "am start -a android.settings.SOUND_SETTINGS",
                    "wifi": "am start -a android.settings.WIFI_SETTINGS",
                    "bluetooth": "am start -a android.settings.BLUETOOTH_SETTINGS",
                    "apps": "am start -a android.settings.APPLICATION_SETTINGS",
                    "developer": "am start -a android.settings.APPLICATION_DEVELOPMENT_SETTINGS",
                }
                _shell(mapping.get(target, mapping["main"]))
                return self._json(200, {"ok": True})
            if path == "/api/keylayout":
                out = _shell("ls /system/usr/keylayout/ 2>/dev/null; echo '---'; "
                             "for f in /system/usr/keylayout/*.kl; do echo \"===== $f =====\"; "
                             "cat \"$f\" 2>/dev/null; done")
                return self._json(200, {"output": out})
            if path == "/api/scan":
                ports = body.get("ports") or [3333, 5555]
                subnet = body.get("subnet")
                found = _scan(ports, subnet)
                return self._json(200, {"found": found})
            return self._err("not found", 404)
        except Exception as e:
            return self._err(e, 500)

    def _serve_file(self, path):
        if not os.path.isfile(path):
            return self._err("not found", 404)
        ext = os.path.splitext(path)[1].lower()
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".json": "application/json",
            ".js": "application/javascript",
            ".css": "text/css",
            ".png": "image/png",
            ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
        }.get(ext, "application/octet-stream")
        with open(path, "rb") as f:
            data = f.read()
        return self._send(200, data, ctype)


def main():
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print("WZATCO Projector Remote running on http://0.0.0.0:%d" % PORT)
    print("Open http://127.0.0.1:%d on this device." % PORT)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

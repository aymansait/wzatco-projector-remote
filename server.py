"""
WZATCO Projector Remote - backend.

Uses the `adb` command-line tool (Android platform tools) instead of a Python
ADB library, so it runs on Termux and PCs without needing to compile
cryptography.

Install adb:
  - Termux:  pkg install android-tools
  - PC:     download Android platform tools and add to PATH
"""

import asyncio
import base64
import ipaddress
import shutil
import socket
import subprocess
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

app = FastAPI(title="WZATCO Projector Remote")

_host: Optional[str] = None
_port: Optional[int] = None


def _adb() -> str:
    path = shutil.which("adb")
    if not path:
        raise HTTPException(
            status_code=500,
            detail="adb not found. Install it: Termux -> 'pkg install android-tools'; "
            "PC -> Android platform tools.",
        )
    return path


def _target() -> str:
    if not _host:
        raise HTTPException(status_code=400, detail="Not connected to a projector")
    return "%s:%d" % (_host, _port)


def _run(args, timeout=15):
    try:
        r = subprocess.run(
            [_adb()] + args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="adb timed out")
    except Exception as e:
        raise HTTPException(status_code=500, detail="adb error: %s" % e)
    return r


def _connected() -> bool:
    return _host is not None


def _shell(cmd: str) -> str:
    if not _host:
        raise HTTPException(status_code=400, detail="Not connected to a projector")
    r = _run(["-s", _target(), "shell", cmd])
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 and not r.stdout:
        raise HTTPException(status_code=500, detail="ADB error: %s" % (r.stderr or r.stdout))
    return out.strip()


class ConnectReq(BaseModel):
    host: str
    port: int = 3333
    try_auth: bool = False


class CmdReq(BaseModel):
    cmd: str


class KeyReq(BaseModel):
    keycode: int


class TextReq(BaseModel):
    text: str


class ScanReq(BaseModel):
    subnet: Optional[str] = None
    ports: list = [3333, 5555]


@app.get("/api/status")
def status():
    return {"connected": _connected(), "host": _host, "port": _port}


@app.post("/api/connect")
def connect(req: ConnectReq):
    global _host, _port
    host = req.host.strip()
    port = req.port
    # disconnect any stale entry
    _run(["disconnect", "%s:%d" % (host, port)])
    r = _run(["connect", "%s:%d" % (host, port)])
    msg = (r.stdout or "") + (r.stderr or "")
    if "connected" not in msg.lower() and "already connected" not in msg.lower():
        raise HTTPException(status_code=400, detail="Could not connect: %s" % msg.strip())
    # sanity check
    r2 = _run(["-s", "%s:%d" % (host, port), "shell", "echo ok"])
    if "ok" not in (r2.stdout or ""):
        _run(["disconnect", "%s:%d" % (host, port)])
        raise HTTPException(status_code=400, detail="Connected but shell failed: %s" % ((r2.stderr or r2.stdout) or "unknown"))
    _host = host
    _port = port
    return {"ok": True, "host": _host, "port": _port}


@app.post("/api/disconnect")
def disconnect():
    global _host, _port
    if _host:
        _run(["disconnect", "%s:%d" % (_host, _port)])
    _host = None
    _port = None
    return {"ok": True}


@app.post("/api/key")
def send_key(req: KeyReq):
    _shell("input keyevent %d" % int(req.keycode))
    return {"ok": True}


@app.post("/api/text")
def send_text(req: TextReq):
    safe = req.text.replace(" ", "%s")
    _shell("input text %s" % safe)
    return {"ok": True}


@app.post("/api/shell")
def run_shell(req: CmdReq):
    out = _shell(req.cmd)
    return {"output": out}


@app.post("/api/tap")
def tap(x: int = 0, y: int = 0):
    _shell("input tap %d %d" % (x, y))
    return {"ok": True}


@app.post("/api/swipe")
def swipe(x1: int, y1: int, x2: int, y2: int, dur: int = 300):
    _shell("input swipe %d %d %d %d %d" % (x1, y1, x2, y2, dur))
    return {"ok": True}


@app.get("/api/screenshot")
def screenshot():
    _shell("screencap -p /sdcard/scr.png")
    out = _shell("base64 /sdcard/scr.png")
    try:
        data = base64.b64decode(out.replace("\n", "").replace("\r", ""))
    except Exception as e:
        raise HTTPException(status_code=500, detail="Screenshot failed: %s" % e)
    return Response(content=data, media_type="image/png")


@app.post("/api/launch")
def launch(package: str = "", activity: str = ""):
    if package and activity:
        _shell("am start -n %s/%s" % (package, activity))
    elif package:
        _shell("monkey -p %s -c android.intent.category.LAUNCHER 1" % package)
    else:
        raise HTTPException(status_code=400, detail="package required")
    return {"ok": True}


@app.post("/api/settings")
def open_settings(target: str = "main"):
    mapping = {
        "main": "am start -a android.settings.SETTINGS",
        "display": "am start -a android.settings.DISPLAY_SETTINGS",
        "sound": "am start -a android.settings.SOUND_SETTINGS",
        "wifi": "am start -a android.settings.WIFI_SETTINGS",
        "bluetooth": "am start -a android.settings.BLUETOOTH_SETTINGS",
        "apps": "am start -a android.settings.APPLICATION_SETTINGS",
        "developer": "am start -a android.settings.APPLICATION_DEVELOPMENT_SETTINGS",
    }
    cmd = mapping.get(target, mapping["main"])
    _shell(cmd)
    return {"ok": True}


@app.post("/api/keylayout")
def keylayout():
    out = _shell("ls /system/usr/keylayout/ 2>/dev/null; echo '---'; for f in /system/usr/keylayout/*.kl; do echo \"===== $f =====\"; cat \"$f\" 2>/dev/null; done")
    return {"output": out}


@app.post("/api/scan")
async def scan(req: ScanReq):
    ports = req.ports or [3333, 5555]
    if req.subnet:
        try:
            net = ipaddress.ip_network(req.subnet, strict=False)
        except Exception:
            raise HTTPException(status_code=400, detail="bad subnet")
    else:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            net = ipaddress.ip_network(ip + "/24", strict=False)
        except Exception:
            raise HTTPException(status_code=400, detail="could not determine subnet; pass subnet")
    hosts = [str(h) for h in net.hosts()]

    async def probe(host, port):
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=0.6
            )
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            return (host, port)
        except Exception:
            return None

    results = []
    batch = 64
    for i in range(0, len(hosts), batch):
        chunk = hosts[i:i + batch]
        tasks = [probe(h, p) for h in chunk for p in ports]
        for r in await asyncio.gather(*tasks):
            if r:
                results.append({"host": r[0], "port": r[1]})
    return {"found": results, "scanned": len(hosts) * len(ports)}


app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def index():
    return FileResponse("static/index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

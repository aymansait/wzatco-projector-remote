"""
WZATCO Projector Remote - backend.
"""

import asyncio
import base64
import ipaddress
import socket
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from adb_shell.adb_device import AdbDeviceTcp
from adb_shell.auth.sign_pythonrsa import PythonRSASigner

app = FastAPI(title="WZATCO Projector Remote")

_device = None
_host = None
_port = None
_signer = None


def _get_signer():
    global _signer
    if _signer is None:
        try:
            _signer = PythonRSASigner.Generate()
        except Exception:
            _signer = None
    return _signer


def _connected():
    return _device is not None


def _shell(cmd):
    global _device
    if _device is None:
        raise HTTPException(status_code=400, detail="Not connected to a projector")
    try:
        out = _device.shell(cmd)
        if isinstance(out, (bytes, bytearray)):
            out = out.decode("utf-8", errors="replace")
        return (out or "").strip()
    except Exception as e:
        _device = None
        raise HTTPException(status_code=500, detail="ADB error: %s" % e)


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
    global _device, _host, _port
    if _device is not None:
        try:
            _device.close()
        except Exception:
            pass
        _device = None
    dev = AdbDeviceTcp(req.host.strip(), req.port)
    try:
        if req.try_auth:
            signer = _get_signer()
            dev.connect(rsa_keys=[signer] if signer else None, auth_timeout_s=8.0)
        else:
            dev.connect(rsa_keys=None, auth_timeout_s=4.0)
    except Exception as e:
        try:
            dev.close()
        except Exception:
            pass
        raise HTTPException(status_code=400, detail="Could not connect: %s" % e)
    try:
        dev.shell("echo ok")
    except Exception as e:
        try:
            dev.close()
        except Exception:
            pass
        _device = None
        raise HTTPException(status_code=400, detail="Connected but shell failed: %s" % e)
    _device = dev
    _host = req.host.strip()
    _port = req.port
    return {"ok": True, "host": _host, "port": _port}


@app.post("/api/disconnect")
def disconnect():
    global _device, _host, _port
    if _device is not None:
        try:
            _device.close()
        except Exception:
            pass
    _device = None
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
        raise HTTPException(status_code=500, detail="Screenshot decode failed: %s" % e)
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

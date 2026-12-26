# WZATCO Projector Remote

A phone-friendly web remote for **WZATCO** (and other Android-based) projectors.
It talks to the projector over **ADB on your Wi-Fi**, so it works even when the
original remote is lost and the stock "EShare / Easy Share" app lacks the buttons
you need (focus, keystone, etc.).

## How it works

WZATCO projectors run Android and expose ADB over the network (usually port **3333**,
sometimes 5555). This app sends `input keyevent` / shell commands to the projector,
giving you a full remote plus dedicated **Focus (F+/F-)** and **Keystone** controls.

## Setup

1. **Enable ADB on the projector** (one time):
   - On the projector: Settings → About → tap "Build number" 7 times → Developer options.
   - In Developer options: turn on **USB debugging** and **Network debugging** (or
     "ADB over network"). Note the port shown (often 3333).
   - Reboot the projector if ADB is not reachable; on some WZATCO firmware the ADB
     port only opens after toggling USB debugging off/on.
2. **Run this server** on any computer on the same Wi-Fi:
   ```bash
   ./start.sh
   ```
   (or `python3 -m venv venv && venv/bin/pip install -r requirements.txt && venv/bin/python server.py`)
3. **Open on your phone**: `http://<computer-ip>:8000` in the phone browser.
   Use "Add to Home Screen" for an app-like feel.
4. Enter the projector's IP and port, tap **Connect** (or **Scan Network**).

## Features

- D-pad, OK, Back, Home, Menu, Source, Power
- Volume +/-, Mute
- Media controls (play/pause, prev/next)
- **Focus in / Focus out** (F+ / F-) for motorized lens
- **Keystone** adjust (left/right/up/down) + reset + zoom
- Trackpad mouse mode + text input
- Screenshot capture
- Launch apps by package name
- Custom shell command input (for power users)
- Key-layout reader to discover the exact focus/keystone codes for your model

## Finding focus / keystone codes

Different WZATCO models use different key codes. The default buttons try the most
common ones. If they do not work on your model, open **Tools → Key Code Finder**
to read the projector's key-layout files, then use **Tools → Shell Command** with
`input keyevent <code>` to test. Update the codes in the frontend if needed.

## Notes

- Phone and projector must be on the **same Wi-Fi**.
- Some WZATCO firmware randomises the Wi-Fi MAC / IP after reboot; use **Scan Network**.
- ADB on WZATCO is open to anyone on the LAN (no pairing prompt). Turn USB
  debugging off when you are done for security.
- For Google TV based models (e.g. Blaze Max) that require pairing, tick
  "Use pairing auth" before connecting.

## Files

- `server.py` — FastAPI backend (ADB bridge)
- `static/index.html` — mobile web remote
- `requirements.txt` — Python deps
## Phone-only setup (no PC) via Termux

If you want the remote to run entirely on your Android phone:

1. Install **Termux** from F-Droid.
2. In Termux:
   ```bash
   pkg install python git
   git clone https://github.com/aymansait/wzatco-projector-remote.git
   cd wzatco-projector-remote
   pip install -r requirements.txt
   python server.py
   ```
3. Open `http://127.0.0.1:8000` in your phone browser and connect to the projector.

The server runs on the phone; the browser on the same phone talks to it over localhost,
and the server talks to the projector over Wi-Fi (ADB).

## Troubleshooting

- **"Could not connect"**: Make sure USB debugging + Network debugging are on in
  Developer options, and reboot the projector. On some WZATCO firmware ADB only
  opens after toggling USB debugging off/on.
- **Wrong IP after reboot**: WZATCO firmware sometimes randomises the Wi-Fi MAC.
  Use **Scan Network**.
- **Focus / keystone buttons do nothing**: Your model uses different key codes.
  Open **Tools → Key Code Finder**, then test codes with **Tools → Shell Command**
  (`input keyevent <code>`). Update the codes in `static/index.html`.
- **Google TV models (Blaze Max etc.)**: tick "Use pairing auth" before connecting.

#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if [ ! -d venv ]; then
  python3 -m venv venv
  venv/bin/pip install -r requirements.txt
fi
echo "Starting WZATCO Projector Remote on http://0.0.0.0:8000"
echo "Open http://<this-machine-ip>:8000 on your phone (same Wi-Fi)."
venv/bin/python server.py
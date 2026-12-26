#!/bin/bash
# Start (or stop) the WZATCO projector remote backend.
# Termux (Android phone): pkg install python android-tools
# Usage:
#   ./start.sh        -> start server in background
#   ./start.sh stop   -> stop a running server
#   ./start.sh fg     -> run in foreground (see logs)

BASE="$(cd "$(dirname "$0")" && pwd)"
PIDFILE="$BASE/.server.pid"
LOGFILE="$BASE/server.log"

cd "$BASE"

if [ "$1" = "stop" ]; then
  if [ -f "$PIDFILE" ]; then
    PID=$(cat "$PIDFILE")
    kill "$PID" 2>/dev/null && echo "Stopped server (pid $PID)"
    rm -f "$PIDFILE"
  else
    pkill -f "python.*server.py" 2>/dev/null && echo "Stopped server" || echo "Not running"
  fi
  exit 0
fi

if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Server already running (pid $(cat "$PIDFILE")). Use './start.sh stop' to stop."
  exit 0
fi

if [ "$1" = "fg" ]; then
  exec python3 server.py
fi

nohup python3 server.py > "$LOGFILE" 2>&1 &
echo $! > "$PIDFILE"
echo "Server started (pid $!). Open http://127.0.0.1:8000"
echo "Logs: $LOGFILE  |  Stop: ./start.sh stop"

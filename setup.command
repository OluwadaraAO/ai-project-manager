#!/usr/bin/env bash
# AI Project Manager - setup (macOS: double-click; Linux: run ./setup.command)
set -e
cd "$(dirname "$0")"

PY=python3
command -v "$PY" >/dev/null 2>&1 || PY=python

echo "========================================"
echo "  AI Project Manager - setup"
echo "========================================"
echo
echo "Installing the core (capture hook, /plan + /work-board commands)..."
echo
"$PY" install.py

echo
read -r -p "Set up the Trello loop now? (y/N): " T
case "$T" in [Yy]*) "$PY" loop/setup_trello.py ;; esac

echo
read -r -p "Set up Teams block-alerts now? (y/N): " M
case "$M" in [Yy]*) "$PY" dashboard/setup_teams.py ;; esac

echo
echo "========================================"
echo "  Done.  Start the dashboard with:"
echo "    $PY dashboard/server.py   (then open http://127.0.0.1:8787)"
echo "========================================"

#!/usr/bin/env python3
"""Launcher for the AI Project Manager dashboard.

Starts the local server (if it isn't already up) and opens the browser.
Run with pythonw so no console window flashes. The desktop shortcut that
install.py creates points here; you can also just double-click this file.
"""
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE / "server.py"
URL = "http://127.0.0.1:8787"
PORT = 8787


def already_running():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        return s.connect_ex(("127.0.0.1", PORT)) == 0
    finally:
        s.close()


def main():
    if not already_running():
        # pythonw on Windows (no console), python elsewhere
        exe = sys.executable
        pyw = exe.replace("python.exe", "pythonw.exe")
        if not Path(pyw).exists():
            pyw = exe
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | \
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([pyw, str(SERVER)], cwd=str(HERE),
                         creationflags=flags, close_fds=True)
        # wait for the port to come up (max ~5s)
        for _ in range(25):
            if already_running():
                break
            time.sleep(0.2)
    webbrowser.open(URL)


if __name__ == "__main__":
    main()

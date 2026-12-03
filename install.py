#!/usr/bin/env python3
"""AI Project Manager - installer.

Sets this clone up for YOUR machine (nothing here is hard-coded to anyone):

  1. Registers the dashboard capture hook in ~/.claude/settings.json, by MERGING
     (your other settings are untouched; a .bak is written first). Any stale hook
     from a previous location of this repo is replaced.
  2. Installs the /plan and /work-board slash-commands into ~/.claude/commands/,
     with this repo's real path filled in.
  3. (Windows) Drops an "Open Dashboard" launcher on your Desktop.

    py install.py              # install / update
    py install.py --uninstall  # remove the hooks + the two commands

Re-running is safe and idempotent.
"""
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
HOOK = REPO / "dashboard" / "dash_hook.py"
SERVER = REPO / "dashboard" / "server.py"
SETTINGS = Path.home() / ".claude" / "settings.json"
CMD_DIR = Path.home() / ".claude" / "commands"

PYEXE = sys.executable.replace("\\", "/")
HOOKP = str(HOOK).replace("\\", "/")
CMD = f'"{PYEXE}" "{HOOKP}"'

TOOL_EVENTS = ["PreToolUse", "PostToolUse", "PostToolUseFailure"]
PLAIN_EVENTS = ["UserPromptSubmit", "Notification", "Stop"]


def handler():
    return {"type": "command", "command": CMD, "timeout": 10, "async": True}


def _is_our_hook(h):
    # any command that runs this repo's (or a prior location's) dash_hook.py
    c = (h or {}).get("command", "")
    return "dash_hook.py" in c


def load():
    if SETTINGS.exists():
        try:
            return json.loads(SETTINGS.read_text(encoding="utf-8"))
        except Exception as e:
            sys.exit(f"Could not parse {SETTINGS}: {e}")
    return {}


def save(data):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    if SETTINGS.exists():
        shutil.copy2(SETTINGS, SETTINGS.with_suffix(".json.bak"))
    SETTINGS.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _clean_groups(groups):
    """Drop any group whose only hooks are ours (old or new), so we can re-add
    a single clean entry. Groups that also hold other hooks keep those."""
    out = []
    for g in groups or []:
        kept = [h for h in g.get("hooks", []) if not _is_our_hook(h)]
        if kept:
            out.append({**g, "hooks": kept})
    return out


def install():
    data = load()
    hooks = data.setdefault("hooks", {})
    for ev in TOOL_EVENTS:
        groups = _clean_groups(hooks.get(ev, []))
        groups.append({"matcher": "*", "hooks": [handler()]})
        hooks[ev] = groups
    for ev in PLAIN_EVENTS:
        groups = _clean_groups(hooks.get(ev, []))
        groups.append({"hooks": [handler()]})
        hooks[ev] = groups
    save(data)
    print("Hooks registered in:", SETTINGS)
    print("  command:", CMD)

    install_commands()

    launcher = write_launcher()
    if launcher:
        print("Desktop launcher:", launcher)

    print("\nNext:")
    print("  1. Start the dashboard:")
    print(f'       py "{SERVER}"')
    print("     then open http://127.0.0.1:8787")
    print("  2. (optional) Trello loop: copy loop/secrets.env.example to")
    print("     loop/secrets.env and add your Trello key + token.")
    print("  3. (optional) Teams alerts: put your webhook URL in")
    print("     dashboard/teams_webhook.txt")


def install_commands():
    CMD_DIR.mkdir(parents=True, exist_ok=True)
    repo_fwd = str(REPO).replace("\\", "/")
    for name in ("plan.md", "work-board.md"):
        src = REPO / "commands" / name
        if not src.exists():
            continue
        text = src.read_text(encoding="utf-8").replace("__REPO__", repo_fwd)
        (CMD_DIR / name).write_text(text, encoding="utf-8")
        print("Command installed:", CMD_DIR / name)


def write_launcher():
    # Windows only: a hidden-launch .vbs on the Desktop.
    if sys.platform != "win32":
        return None
    desktop = Path.home() / "Desktop"
    if not desktop.exists():
        return None
    server_fwd = str(SERVER).replace("/", "\\")
    pyw = PYEXE.replace("python.exe", "pythonw.exe").replace("/", "\\")
    vbs = (
        'Set s = CreateObject("WScript.Shell")\n'
        f's.Run """{pyw}"" ""{server_fwd}""", 0, False\n'
        'WScript.Sleep 1200\n'
        's.Run "http://127.0.0.1:8787"\n'
    )
    out = desktop / "Open Dashboard.vbs"
    try:
        out.write_text(vbs, encoding="utf-8")
        return out
    except Exception:
        return None


def uninstall():
    data = load()
    hooks = data.get("hooks", {})
    for ev in list(hooks.keys()):
        kept = _clean_groups(hooks.get(ev, []))
        if kept:
            hooks[ev] = kept
        else:
            del hooks[ev]
    if not hooks:
        data.pop("hooks", None)
    save(data)
    for name in ("plan.md", "work-board.md"):
        p = CMD_DIR / name
        if p.exists():
            p.unlink()
    print("Removed the capture hooks and the /plan, /work-board commands.")


if __name__ == "__main__":
    if "--uninstall" in sys.argv:
        uninstall()
    else:
        install()

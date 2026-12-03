#!/usr/bin/env python3
"""AI Project Manager - installer.

Sets this clone up for YOUR machine (nothing here is hard-coded to anyone):

  1. Registers the dashboard capture hook in ~/.claude/settings.json, by MERGING
     (your other settings are untouched; a .bak is written first). Any stale hook
     from a previous location of this repo is replaced.
  2. Installs the /plan and /work-board slash-commands into ~/.claude/commands/,
     with this repo's real path filled in.
  3. (Windows) Puts an "AI Project Manager" shortcut (with icon) on your Desktop.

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
    print("     (Windows: or use the 'AI Project Manager' desktop icon.)")
    print("  2. (optional) Trello loop — guided:")
    print(f'       py "{REPO / "loop" / "setup_trello.py"}"')
    print("  3. (optional) Teams alerts — guided:")
    print(f'       py "{REPO / "dashboard" / "setup_teams.py"}"')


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


LAUNCHER = REPO / "dashboard" / "open_dashboard.pyw"
ICON = REPO / "dashboard" / "static" / "icon.ico"
SHORTCUT_NAME = "AI Project Manager"  # -> "<name>.lnk"


def _desktop():
    """The user's real Desktop. On Windows this is often redirected into
    OneDrive, so ask the registry for the true path before falling back."""
    if sys.platform == "win32":
        try:
            import winreg
            import os
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
            val, _ = winreg.QueryValueEx(key, "Desktop")
            winreg.CloseKey(key)
            d = Path(os.path.expandvars(val))
            if d.exists():
                return d
        except Exception:
            pass
    d = Path.home() / "Desktop"
    return d if d.exists() else None


def write_launcher():
    """Windows only: a real .lnk on the Desktop with the project icon.

    Points at open_dashboard.pyw (starts the server, opens the browser).
    Falls back to a plain .vbs if the .lnk can't be made. On macOS/Linux
    there is no desktop shortcut; start the dashboard with `py dashboard/server.py`.
    """
    if sys.platform != "win32":
        return None
    desktop = _desktop()
    if not desktop:
        return None

    # remove any launcher from a previous version so we don't leave two
    for stale in ("Open Dashboard.vbs", "Open Dashboard.lnk"):
        p = desktop / stale
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass

    pyw = PYEXE.replace("python.exe", "pythonw.exe").replace("/", "\\")
    if not Path(pyw).exists():
        pyw = PYEXE.replace("/", "\\")
    launcher = str(LAUNCHER).replace("/", "\\")
    icon = str(ICON).replace("/", "\\")
    workdir = str(LAUNCHER.parent).replace("/", "\\")
    lnk = str(desktop / f"{SHORTCUT_NAME}.lnk").replace("/", "\\")

    # Build the .lnk via the Windows Script Host (no pip, no pywin32).
    vbs_make = (
        'Set sh = CreateObject("WScript.Shell")\n'
        f'Set lnk = sh.CreateShortcut("{lnk}")\n'
        f'lnk.TargetPath = "{pyw}"\n'
        f'lnk.Arguments = """{launcher}"""\n'
        f'lnk.WorkingDirectory = "{workdir}"\n'
        f'lnk.IconLocation = "{icon}"\n'
        'lnk.Description = "Open the AI Project Manager dashboard"\n'
        'lnk.Save\n'
    )
    import tempfile
    tmp = Path(tempfile.gettempdir()) / "_apm_mklnk.vbs"
    try:
        tmp.write_text(vbs_make, encoding="utf-8")
        import subprocess
        subprocess.run(["cscript", "//Nologo", str(tmp)],
                       check=True, capture_output=True, timeout=20)
        if Path(lnk).exists():
            return Path(lnk)
    except Exception:
        pass
    finally:
        try:
            tmp.unlink()
        except Exception:
            pass

    # Fallback: a plain hidden-launch .vbs (no custom icon).
    out = desktop / f"{SHORTCUT_NAME}.vbs"
    vbs = (
        'Set s = CreateObject("WScript.Shell")\n'
        f's.Run """{pyw}"" ""{launcher}""", 0, False\n'
    )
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
    desktop = _desktop()
    if desktop:
        for name in (f"{SHORTCUT_NAME}.lnk", f"{SHORTCUT_NAME}.vbs",
                     "Open Dashboard.vbs", "Open Dashboard.lnk"):
            p = desktop / name
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass
    print("Removed the capture hooks, the /plan + /work-board commands, "
          "and the desktop shortcut.")


if __name__ == "__main__":
    if "--uninstall" in sys.argv:
        uninstall()
    else:
        install()

#!/usr/bin/env python3
"""Guided Trello connection — fills in loop/secrets.env for you.

Trello keys/tokens are personal: you have to click "Allow" in your own
browser. This script opens the right page, takes the two values you paste,
writes them to secrets.env, verifies them, and (optionally) picks a workspace.
Nothing here is automatic magic — it just saves you editing files by hand.

    py loop/setup_trello.py
"""
import subprocess
import sys
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECRETS = HERE / "secrets.env"
ADMIN_URL = "https://trello.com/power-ups/admin"


def read_env():
    vals = {}
    if SECRETS.exists():
        for line in SECRETS.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                vals[k.strip()] = v.strip()
    return vals


def write_env(vals):
    lines = [
        "# Trello credentials for the AI Project Manager loop.",
        "# Written by setup_trello.py. NEVER commit this file.",
        "",
    ]
    known = ("TRELLO_KEY", "TRELLO_TOKEN", "TRELLO_WORKSPACE", "TRELLO_BOARD_ID")
    for k in known:
        if vals.get(k):
            lines.append(f"{k}={vals[k]}")
    # keep any other keys that were already in the file, untouched
    extra = [k for k in vals if k not in known and vals.get(k)]
    if extra:
        lines.append("")
        for k in extra:
            lines.append(f"{k}={vals[k]}")
    SECRETS.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ask(prompt, current=""):
    hint = f" [keep current: ...{current[-6:]}]" if current else ""
    v = input(f"{prompt}{hint}: ").strip()
    return v or current


def run_trello(*args):
    """Run `py trello.py <args>` so it re-reads the freshly written secrets."""
    try:
        out = subprocess.run([sys.executable, str(HERE / "trello.py"), *args],
                             capture_output=True, text=True, timeout=40)
        return out.returncode, (out.stdout + out.stderr).strip()
    except Exception as e:
        return 1, str(e)


def main():
    vals = read_env()
    print("\n=== Connect Trello ===\n")
    print("1. A browser is opening to the Trello Power-Up admin page.")
    print("   - Click New -> create any Power-Up (free, no admin needed).")
    print("   - Open it -> 'API key' tab -> copy the API Key.")
    print("   - On that page click the 'Token' link -> Allow -> copy the token.\n")
    try:
        webbrowser.open(ADMIN_URL)
    except Exception:
        print("   (couldn't open a browser — go to", ADMIN_URL, "yourself)\n")

    vals["TRELLO_KEY"] = ask("Paste your API Key", vals.get("TRELLO_KEY", ""))
    vals["TRELLO_TOKEN"] = ask("Paste your Token", vals.get("TRELLO_TOKEN", ""))
    if not vals.get("TRELLO_KEY") or not vals.get("TRELLO_TOKEN"):
        sys.exit("Need both a key and a token — nothing written.")
    write_env(vals)

    print("\nVerifying…")
    code, msg = run_trello("test")
    print("  " + (msg or "(no output)"))
    if code != 0:
        print("\nThat didn't authenticate. Re-run and re-check the two values.")
        return

    # optional: choose a workspace so teammates can see the boards
    print("\nList your workspaces so boards are created where your team can see "
          "them?")
    if input("  (y/N): ").strip().lower().startswith("y"):
        code, msg = run_trello("workspaces")
        print(msg or "(none found)")
        wid = input("Paste the workspace id to use (or blank to skip): ").strip()
        if wid:
            vals["TRELLO_WORKSPACE"] = wid
            write_env(vals)

    print(f"\nDone — saved to {SECRETS}")
    print("Next: in Claude Code, /plan \"<your goal>\", then "
          "py loop/push_plan.py   (pushes the latest plan)")


if __name__ == "__main__":
    main()

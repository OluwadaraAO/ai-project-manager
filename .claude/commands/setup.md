---
description: Set up AI Project Manager on this machine (hooks, commands, desktop icon, and the optional Trello/Teams add-ons) with guided verification.
---

You are installing **AI Project Manager** on the user's machine. Work through the
steps below in order, briefly explaining each as you go. Keep it friendly and
short — the user wants it working, not a lecture.

## Golden rule — secrets never enter this chat
Do **not** ask the user to paste their Trello token or Teams webhook URL to you.
Those are typed locally by helper scripts so they stay off this transcript. When a
credential is needed, you **hand off** to the local script and wait for the user to
run it themselves. If the user offers to paste a secret here, decline and point
them to the script instead.

## 0. Preconditions
- Confirm the current directory is this repo: `install.py`, `dashboard/`, and `loop/`
  must all exist. If not, tell the user to `cd` into their clone and stop.
- Pick the Python launcher: `py` on Windows, otherwise `python3`. Use it (shown as
  `<py>` below) for every command. Verify it's **3.9+** with `<py> --version`; if it's
  missing or older, stop and tell the user to install Python 3.9+ first.
- Check if it's already installed: look in `~/.claude/settings.json` for a hook whose
  command contains `dash_hook.py`. If present, say so and note that re-running is safe
  (idempotent) — continue only if the user wants to.

## 1. Core install
Run `<py> install.py`. Confirm the output shows: hooks registered, both commands
installed, and — on Windows — a desktop launcher. If it errors, read the message and
help the user fix it (usually a missing/old Python), then re-run.

## 2. Optional — Trello loop (credentials stay local)
Ask if they want the autonomous Trello loop now.
- If `loop/secrets.env` already exists, skip setup and just verify:
  run `<py> loop/trello.py test` — it should print their name.
- If not and they want it: tell them to run **`<py> loop/setup_trello.py`** themselves
  in a normal terminal (it opens Trello, takes their key + token locally, writes and
  verifies `secrets.env`). Wait for them to confirm it's done, then run
  `<py> loop/trello.py test` to double-check.
- If they don't want it, skip — the dashboard works without it.

## 3. Optional — Teams block-alerts (credentials stay local)
Ask if they want a private Teams DM when an agent is blocked.
- If `dashboard/teams_webhook.txt` already exists, skip.
- If they want it: tell them to run **`<py> dashboard/setup_teams.py`** themselves in a
  terminal (it opens Power Automate, walks the flow, saves the webhook URL). Wait for
  confirmation.
- If not, skip — alerts are simply off.

## 4. Verify capture works
- Start the server in the background: `<py> dashboard/server.py` (it serves at
  `http://127.0.0.1:8787`). Confirm `GET http://127.0.0.1:8787/api/state` returns JSON.
- Explain that capture begins on the user's **next** Claude Code session, because hooks
  load at session start — so this current session may not appear yet.

## 5. Finish
Summarize what's on and what's off (dashboard always; Trello/Teams only if set up).
Tell them how to open the dashboard next time: the **AI Project Manager** desktop icon
on Windows, or `<py> dashboard/server.py` elsewhere. Remind them to **start a new
Claude Code session** so the capture hooks take effect.

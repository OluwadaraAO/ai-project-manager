# AI Project Manager

A local-first kit for working with Claude Code agents. Three parts, all private to your
machine and built on Python's standard library (no pip installs):

- **Dashboard** — a live web view of what every agent is doing, grouped by chat and prompt,
  with the diff of each edit, blockers, and your own notes/to-dos.
- **Teams alert** — a private Microsoft Teams message when an agent gets blocked.
- **Trello loop** — turn a goal into an approved Trello board, then let an agent work the
  cards on its own, inside scope and behind safety gates.

## Install

```
py install.py
```

This registers the capture hook in your `~/.claude/settings.json` (merged, with a `.bak`;
your other settings are untouched) and installs the `/plan` and `/work-board` commands. Re-run
it any time — it's idempotent. Remove everything with `py install.py --uninstall`.

## Use

**Dashboard** — start it and open the page:
```
py dashboard/server.py        # then open http://127.0.0.1:8787
```
(On Windows, `install.py` also drops an "Open Dashboard" launcher on your Desktop.)
Use Claude Code as normal; activity appears within a couple of seconds. Nothing is uploaded.

**Teams alert** (optional) — put your incoming-webhook URL in `dashboard/teams_webhook.txt`.

**Trello loop** (optional):
1. `cp loop/secrets.env.example loop/secrets.env` and add your Trello key + token
   (the example file lists the two steps). Verify: `py loop/trello.py test`.
2. Draft a plan: type `/plan <your goal>` in Claude Code — it writes `loop/plan.json`
   for you to approve (shape: `loop/plan.example.json`).
3. Push it to a board: `py loop/push_plan.py loop/plan.json` (safe to re-run; it syncs).
4. Let an agent work it: type `/work-board` in Claude Code.

## Layout

```
dashboard/   server.py · dash_hook.py · static/   (+ your gitignored dashboard.db)
loop/        trello.py · work.py · push_plan.py · WORKER.md · plan.example.json
commands/    plan.md · work-board.md               (templates install.py fills in)
install.py   sets up hooks + commands for your machine
```

## Privacy

Everything runs on `127.0.0.1`. Your data (`dashboard.db`), your Trello token
(`loop/secrets.env`) and your Teams webhook (`dashboard/teams_webhook.txt`) are git-ignored
and never leave your machine.

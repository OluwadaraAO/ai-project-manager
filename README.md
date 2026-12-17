# AI Project Manager

A local-first kit for working with Claude Code agents. Three parts, all private to your
machine and built on Python's standard library (no pip installs):

- **Dashboard** — a live web view of what every agent is doing, grouped by chat and prompt,
  with the diff of each edit, blockers, and your own notes/to-dos.
- **Teams alert** — a private Microsoft Teams message when an agent gets blocked.
- **Trello loop** — turn a goal into an approved Trello board, then let an agent work the
  cards on its own, inside scope and behind safety gates.

Everything below is the full setup. The dashboard works on its own; Teams, Trello and the
plain-English "Explain" button are each optional add-ons you turn on only if you want them.

---

## What it looks like

**The dashboard** — each chat's actions, live, with the important ones colour-coded (blue =
file change, red = error, amber = it needs you). Click any action for its diff, command, or
question; notes and to-dos sit on the right.

![The AI Project Manager dashboard showing a chat's actions with colour-coded statuses and an open diff](docs/dashboard.png)

**The Trello board** — your approved plan. The agent pulls each card through To do → Doing →
Done, ticks its Breakdown checklist, and parks anything risky in Blocked.

![A Trello board with Suggestions, To do, Doing, Done and Blocked lists, cards carrying epic labels and Breakdown checklists](docs/trello-board.png)

**The Teams nudge** — a private DM from the Flow bot the moment an agent is blocked, naming
the chat, what it's waiting on, and a link back to the dashboard. Nothing while all is well.

![A Microsoft Teams message from the Workflows bot: an agent needs you, with the chat, what it is waiting on, and an Open dashboard button](docs/teams-alert.png)

> These are representative previews — swap in your own screenshots by replacing the files in
> [`docs/`](docs/).

---

## 1. Requirements
- **Python 3.9+** on your PATH (`py` on Windows, `python3` on macOS/Linux).
- **Claude Code** (the thing whose agents you want to watch).
- That's it — no `pip install`, no accounts, nothing leaves your machine.

## 2. Install (once)
Three steps: get the code, run setup, start the dashboard.

### Step 1 — Get the code
On GitHub, click **Fork** (top-right) to get your own copy. (Just want to run it, never
change it? Skip the fork and clone this repo directly.) Then clone it to wherever you want
it to live — a clone lands in whatever folder your terminal is in, so `cd` there first:
```
cd ~/Desktop                 # or wherever — this becomes the parent folder
git clone https://github.com/<your-username>/ai-project-manager.git
cd ai-project-manager
pwd                          # prints the full path, so you know where it went (Windows: cd)
```

### Step 2 — Run setup
Double-click the installer — **no typing needed**:
- **Windows:** `setup.bat`
- **macOS:** `setup.command`  (Linux: `./setup.command`)

It sets up the core, then *offers* to walk you through the optional Trello and Teams add-ons.
That's it — jump to Step 3.

*Prefer the command line?* `py install.py` does just the core (same thing, no prompts).
*Prefer to be guided by AI?* Open Claude Code in the folder and type `/setup`. Neither is
required, and in every case your Trello/Teams keys are typed into local scripts, never a chat.

### Step 3 — Start the dashboard
See [§3](#3-run-the-dashboard) — run `py dashboard/server.py` (or the desktop icon) and open
http://127.0.0.1:8787. Capture begins on your **next** Claude Code session (hooks load at
startup).

---

**What setup actually did** (`install.py`, for your machine only):
- registered the capture hook in `~/.claude/settings.json` (merged in — backs up a `.bak`,
  leaves your other settings alone),
- installed the `/plan` and `/work-board` commands into `~/.claude/commands/`,
- (Windows) put an **AI Project Manager** icon on your Desktop.

Re-run it any time — it's idempotent. Undo everything with `py install.py --uninstall`.

**Already set this up before (forked or re-cloned)?** Your keys live in git-ignored files
(`loop/secrets.env`, `dashboard/teams_webhook.txt`), so a fresh clone won't have them — but
you **don't redo the keys**. Drop your saved copies back in and test: see
[§5](#5-optional-trello-autonomous-loop) for Trello, [§4](#4-optional-teams-alerts-when-an-agent-is-blocked)
for Teams.

## 3. Run the dashboard
**Easiest (Windows):** double-click the **AI Project Manager** desktop icon. That's the whole
thing — it starts the server (if it isn't already running) **and** opens the page in your
browser for you. One click, nothing else to do.

**By command line:** this starts the server only — then open the page yourself:
```
py dashboard/server.py            # starts the server on http://127.0.0.1:8787
# now open http://127.0.0.1:8787 in your browser
```

Either way, now use Claude Code as normal — each agent's steps appear within a couple of
seconds. Nothing is uploaded.

- **"Important only"** (top-right) hides routine reads/searches so you see just changes,
  commands, blockers and questions.
- Click a step to see its diff / command; expand a grouped card to see each change summarized.
- Jot **notes / to-dos** per prompt. **Hide** or **delete** a chat; type `#notrack` in a chat
  to skip it entirely (`#track` resumes). Launch Claude with `AGENT_DASH_OFF=1` to pause all
  capture.
- **Delete just part of a chat** (open a chat to see these): the 🗑 on any prompt removes that
  one prompt and its actions; tick several and use **Delete selected**; or **Delete by time…**
  to clear everything in a chat between two times. Notes/to-dos are kept, and a one-deep
  `dashboard.db.bak` is saved before every delete.

---

## 4. (Optional) Teams alerts when an agent is blocked
You get a private Teams DM the moment an agent is stuck. Each person sets up their **own**
webhook — it is personal and git-ignored, so it is never shared.

**Quick path:** run `py dashboard/setup_teams.py` — it opens the page, walks you through the
flow, and saves the URL for you. Or do it by hand with the steps below.

**Create the webhook (once):**
1. Go to **make.powerautomate.com** → **Create** → **Instant cloud flow** (build it here, not
   in the Teams mini-designer — that one mangles the JSON).
2. Trigger: **"When a Teams webhook request is received"**. Open its settings and set
   **"Who can trigger the flow?" → Anyone** (tenant-only auth returns 401).
3. Add action **"Post card in a chat or channel"**:
   - Post as: **Flow bot**
   - Post in: **Chat with Flow bot**
   - Recipient: **your own email**
   - Adaptive Card: switch the box to expression and paste
     `triggerBody()?['attachments']?[0]?['content']`
4. **Save**, then copy the trigger's generated **HTTP POST URL**.

**Wire it in:**
```
# in the repo:
copy dashboard\teams_webhook.txt.example dashboard\teams_webhook.txt   # (cp on mac/linux)
```
Put the URL as the only real line in `dashboard/teams_webhook.txt`, then restart the server.
It prints `Teams alerts: on`. Alerts arrive from sender **"Workflows" / Flow bot**. Leave the
file out and alerts are simply **off** — everything else still works.

---

## 5. (Optional) Trello autonomous loop
Turn a goal into an approved board, then let an agent work the cards on its own.

**Already set up before (re-cloned or forked)?** `secrets.env` is git-ignored, so a fresh
clone won't have it — you don't redo the keys, just drop your saved file back in and test:
```
copy <your-saved-secrets.env> loop\secrets.env    # Windows  (cp on mac/linux)
py loop/trello.py test                            # prints your name = still works
```
If it prints your name, you're done — skip the rest of this section. If it errors, set up
fresh below.

**Quick path:** run `py loop/setup_trello.py` — it opens Trello, takes your key + token,
writes `secrets.env`, verifies it, and lets you pick a workspace. Or do it by hand below.

**Connect Trello (once):**
1. `cp loop/secrets.env.example loop/secrets.env`
2. Get a free **API key + token**: https://trello.com/power-ups/admin → New → create any
   Power-Up → **API key** tab (copy the key) → click the **Token** link → Allow (copy the
   token). Paste both into `loop/secrets.env`.
3. Verify: `py loop/trello.py test` → should print your name.
4. (Optional) `py loop/trello.py workspaces` to get a workspace id for `TRELLO_WORKSPACE`
   so teammates can see the board.

**Use it:**
1. In Claude Code, type `/plan <your goal>` — it drafts a **named plan** in `plans/<name>.json`
   (epics → stories, each with steps, acceptance criteria, scope and guardrails) and **stops for
   your approval**. Plans are kept, not overwritten: each carries a `meta` block with its name,
   author, created/last-modified dates, and status. `py plans.py list` shows them all.
2. Review it, then push the board — **by name**, or with no name for the most recent plan:
   `py loop/push_plan.py "<plan name>"`  (safe to re-run — it syncs in place and never
   duplicates cards). The board id is saved back into the plan's `meta`, and its status flips to
   `pushed`, so later pushes reuse the same board automatically — nothing to copy by hand.
3. Type `/work-board` — the agent pulls each card, works it **in scope**, ticks the steps,
   and moves it to Done. It **blocks and asks** (with a Teams ping if set up) on anything
   risky or unclear. Caveats go to a **Warnings** list and out-of-scope ideas to **Suggestions**,
   and neither is left there: the agent settles each one (fixes it, or asks you) before it moves
   on, and picks up its suggestions right after its card. To unblock, answer the
   card's comment on Trello and move it back to **To do** — the next run reads your answer.

The gates it obeys live in `loop/WORKER.md`.

---

## 6. (Optional) Plain-English "Explain" button
The dashboard's **🧠 Explain** turns any command or diff into plain English using a **local**
model — nothing leaves your machine. To enable it: install **Ollama** (ollama.com) and pull a
model: `ollama pull qwen2.5-coder:3b`. Without Ollama the button just reports it's unavailable;
the rest of the dashboard is unaffected.

---

## 7. Privacy
Everything runs on `127.0.0.1`. These stay on your machine and are **git-ignored**, so a
fork never carries your data or secrets:
`loop/secrets.env` · `dashboard/teams_webhook.txt` · `dashboard/dashboard.db` ·
`plans/*.json` (your plans) · `dashboard/untracked_sessions.txt`.

## 8. Layout — every file
```
setup.bat / setup.command     double-click installer (core + guided add-ons)
install.py                    wires hooks + commands + desktop icon (--uninstall reverses it)
plans.py                      named/dated plans: list them, stamp meta, find by name
README.md                     this guide + the previews above
.gitignore / .gitattributes   keep secrets/data out of git; LF endings for the shell launcher

dashboard/                    the "watch" tool
  dash_hook.py                capture hook — writes each agent action to the DB
  server.py                   stdlib web server — reads the DB, serves the page, Teams alerts
  open_dashboard.pyw          launcher behind the desktop icon (starts server, opens browser)
  setup_teams.py              guided Teams setup — writes teams_webhook.txt
  static/index.html           the dashboard page (HTML + JS)
  static/icon.ico             the desktop-shortcut icon
  teams_webhook.txt.example   copy -> teams_webhook.txt

loop/                         the "act" tool (Trello)
  trello.py                   minimal Trello REST client
  push_plan.py                a plan -> board (idempotent re-sync); finds plans by name
  work.py                     the gated worker CLI
  setup_trello.py             guided Trello setup — writes & verifies secrets.env
  WORKER.md                   the worker's playbook + safety gates
  plan.example.json           an example plan to copy
  secrets.env.example         copy -> secrets.env

plans/                        your named plans (plans/<name>.json); .gitkeep holds the folder

commands/plan.md · work-board.md    /plan + /work-board templates (install.py installs them)
.claude/commands/setup.md           the optional AI /setup command (works on a fresh clone)
docs/*.png · *.svg                  the preview images used above
```
Created on your machine and **git-ignored** (never committed): `dashboard/dashboard.db` ·
`dashboard/untracked_sessions.txt` · `plans/*.json` · `loop/secrets.env` ·
`dashboard/teams_webhook.txt`.

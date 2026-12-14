#!/usr/bin/env python3
"""Agent Dashboard - capture hook.

Claude Code runs this on each hook event (registered in ~/.claude/settings.json).
It reads the event JSON from stdin and writes one row into a local SQLite file.
It must NEVER block or crash the agent: everything is wrapped, and it always
exits 0. Pure standard library.

Events handled (hook_event_name):
  UserPromptSubmit   -> open/He-touch a session, record the prompt ("you asked")
  PreToolUse         -> insert an op as 'doing'
  PostToolUse        -> flip that op to 'done' (+ capture the diff of an edit)
  PostToolUseFailure -> flip it to 'blocked' (the error)
  Notification       -> a 'blocked' op meaning "agent needs you"
  Stop               -> mark the session idle
"""
import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# DB sits next to this hook (server.py resolves it the same way), so the hook and
# the server always share one file wherever the repo is cloned. Override with
# AGENT_DASH_DB if you want it elsewhere.
DB = Path(os.environ.get(
    "AGENT_DASH_DB",
    Path(__file__).resolve().parent / "dashboard.db",
))
ERRLOG = DB.parent / "hook_errors.log"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  session_id TEXT PRIMARY KEY, title TEXT, project TEXT, cwd TEXT,
  state TEXT, started_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS prompts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, ask TEXT, ts TEXT,
  understanding TEXT);
CREATE TABLE IF NOT EXISTS ops(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, prompt_id INTEGER,
  tool_use_id TEXT, ag TEXT, agn TEXT, ts TEXT, tool TEXT, tgt TEXT,
  status TEXT, why TEXT, diff TEXT, routine INTEGER DEFAULT 0, explanation TEXT,
  path TEXT);
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT, whentxt TEXT, tag TEXT);
CREATE INDEX IF NOT EXISTS ix_ops_sess ON ops(session_id);
CREATE INDEX IF NOT EXISTS ix_ops_tuid ON ops(tool_use_id);
CREATE INDEX IF NOT EXISTS ix_ops_tgt ON ops(tgt);
"""

# "routine" = low-signal steps that get dimmed and hidden under "Important only".
# Bash and Task are NOT here on purpose: running a command or launching a
# subagent is a real step the user wants to see.
READ_TOOLS = {"Read", "Grep", "Glob", "LS", "NotebookRead", "WebFetch",
              "WebSearch", "TodoWrite"}
CHANGE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
ASK_TOOLS = {"AskUserQuestion", "ExitPlanMode"}


def question_text(tool, ti):
    """The actual question the agent asked, pulled from the tool input."""
    if isinstance(ti, dict):
        qs = ti.get("questions")
        if isinstance(qs, list) and qs:
            parts = [str(q.get("question", "")) for q in qs
                     if isinstance(q, dict) and q.get("question")]
            if parts:
                s = " | ".join(parts)
                if len(qs) > 1:
                    s = "(%d questions) %s" % (len(qs), s)
                return clip(s, 220)
        if ti.get("plan"):
            return clip("approve the plan?", 60)
        if ti.get("description"):
            return clip(ti["description"], 180)
    return "asked you a question"


def now():
    return datetime.now().strftime("%y%m%d · %H:%M:%S")


def first(d, *keys, default=""):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return default


def clip(s, n=160):
    s = str(s).replace("\r", "")
    s1 = s.replace("\n", " ").strip()
    return s1 if len(s1) <= n else s1[: n - 1] + "…"


SYS_MARKERS = ("task-notification", "system-reminder", "ide_selection",
               "ide_opened", "local-command", "command-name",
               "command-message", "cross-session-message", "agent-message")


def is_system_prompt(p):
    """True for Claude Code's injected turns (task notifications, system
    reminders, IDE/command messages) that aren't something the user typed."""
    s = (p or "").lstrip()
    if s[:8].lower().startswith("[system"):
        return True
    low = s[:400].lower()
    return s.startswith("<") and any(m in low for m in SYS_MARKERS)


def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=5)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    c.executescript(SCHEMA)
    try:
        if "cwd" not in [r[1] for r in c.execute("PRAGMA table_info(sessions)")]:
            c.execute("ALTER TABLE sessions ADD COLUMN cwd TEXT")
    except Exception:
        pass
    try:
        if "path" not in [r[1] for r in c.execute("PRAGMA table_info(ops)")]:
            c.execute("ALTER TABLE ops ADD COLUMN path TEXT")
    except Exception:
        pass
    try:
        if "full" not in [r[1] for r in c.execute("PRAGMA table_info(ops)")]:
            c.execute("ALTER TABLE ops ADD COLUMN full TEXT")
    except Exception:
        pass
    return c


# --- per-chat opt-out -------------------------------------------------------
# Sessions the user asked NOT to track. Kept in a plain text file (one
# session_id per line) so a muted chat writes NOTHING to the database.
MUTED = DB.parent / "untracked_sessions.txt"


def _muted_set():
    try:
        return set(x.strip() for x in
                   MUTED.read_text(encoding="utf-8").splitlines() if x.strip())
    except Exception:
        return set()


def is_muted(sid):
    return sid in _muted_set()


def mute(sid):
    try:
        s = _muted_set()
        s.add(sid)
        MUTED.parent.mkdir(parents=True, exist_ok=True)
        MUTED.write_text("\n".join(sorted(s)) + "\n", encoding="utf-8")
    except Exception:
        pass


def unmute(sid):
    try:
        s = _muted_set()
        if sid in s:
            s.discard(sid)
            MUTED.write_text(("\n".join(sorted(s)) + "\n") if s else "",
                             encoding="utf-8")
    except Exception:
        pass


def purge_session(sid):
    """Remove anything already captured for a chat the user just muted."""
    try:
        with db() as c:
            c.execute("DELETE FROM ops WHERE session_id=?", (sid,))
            c.execute("DELETE FROM prompts WHERE session_id=?", (sid,))
            c.execute("DELETE FROM sessions WHERE session_id=?", (sid,))
            c.commit()
    except Exception:
        pass


def fullpath_of(ti):
    """The full file path from a file tool's input (forward-slashed), else ''."""
    if not isinstance(ti, dict):
        return ""
    for k in ("file_path", "notebook_path", "path"):
        if ti.get(k):
            return str(ti[k]).replace("\\", "/")
    return ""


def target_of(tool, ti):
    if not isinstance(ti, dict):
        return clip(ti, 120)
    # search tools: show WHAT was searched and WHERE (pattern alone isn't enough)
    if tool in ("Grep", "Glob"):
        pat = str(ti.get("pattern", "") or "")
        where = str(ti.get("path", "") or "").replace("\\", "/")
        extra = []
        if where:
            extra.append("in " + (where if len(where) <= 44
                                  else ".../" + where.rstrip("/").split("/")[-1]))
        if ti.get("glob"):
            extra.append(str(ti["glob"]))
        s = pat + (("  ·  " + " ".join(extra)) if extra else "")
        return clip(s or tool, 200)
    # subagent launches: show which agent + what it was asked
    if tool == "Task":
        kind = str(ti.get("subagent_type", "") or "")
        desc = str(ti.get("description", "") or "")
        s = (kind + ": " + desc) if (kind and desc) else (desc or kind or "subagent")
        return clip(s, 200)
    for k in ("file_path", "notebook_path", "path"):
        if ti.get(k):
            p = str(ti[k]).replace("\\", "/")
            return p.split("/")[-1] if "/" in p else p
    if ti.get("command"):
        return clip(ti["command"], 300)
    if ti.get("pattern"):
        return clip(ti["pattern"], 200)
    if ti.get("url"):
        return clip(ti["url"], 200)
    if ti.get("query"):
        return clip(ti["query"], 200)
    if ti.get("description"):
        return clip(ti["description"], 200)
    # MCP / unknown tools: show the first couple of real args, not just the name
    bits = []
    for k, v in ti.items():
        if isinstance(v, (str, int, float)) and str(v).strip():
            bits.append("%s=%s" % (k, clip(str(v), 60)))
        if len(bits) >= 2:
            break
    return clip(", ".join(bits), 200) if bits else tool


def diff_of(tool, ti):
    """A compact [[tag,text], ...] diff from the tool input, as JSON text."""
    if not isinstance(ti, dict):
        return ""
    cap = 1200

    def c(x):
        x = str(x)
        return x if len(x) <= cap else x[:cap] + "\n…(truncated)"
    rows = []
    if tool == "Edit" and ti.get("old_string") is not None:
        rows = [["del", c(ti.get("old_string", ""))],
                ["add", c(ti.get("new_string", ""))]]
    elif tool == "Write" and ti.get("content") is not None:
        rows = [["add", c(ti.get("content", ""))]]
    elif tool == "MultiEdit" and isinstance(ti.get("edits"), list):
        for e in ti["edits"][:6]:
            if isinstance(e, dict):
                rows += [["del", c(e.get("old_string", ""))],
                         ["add", c(e.get("new_string", ""))]]
    return json.dumps(rows) if rows else ""


# The Trello worker drives the board by running `py work.py <verb> ...` through
# the Bash tool. Left alone those land on the dashboard as raw Bash rows. We
# recognise them and show a readable "Board" action instead (still visible, not
# dimmed) so a card being taken / done / blocked reads as what it is.
_WORK_VERBS = {
    "next":    "▸ Took the next card",
    "step":    "✓ Ticked a step",
    "done":    "✓ Moved to Done",
    "block":   "⛔ Blocked",
    "warn":    "⚠ Filed a warning",
    "comment": "\U0001f4ac Commented",
    "suggest": "\U0001f4a1 Filed a suggestion",
    "status":  "Board status",
}


def board_action(cmd):
    """If a Bash command drives the Trello board (work.py <verb>), return
    ('Board', human text); else None. The first quoted argument — a block
    reason, a comment, a suggestion title — is shown when present."""
    if not cmd or "work.py" not in cmd:
        return None
    m = re.search(r"work\.py[\"']?\s+([a-z]+)(.*)$", cmd, re.S)
    if not m:
        return None
    verb = m.group(1).lower()
    head = _WORK_VERBS.get(verb)
    if not head:
        return None
    q = re.search(r"\"([^\"]*)\"|'([^']*)'", m.group(2))
    said = next((g for g in q.groups() if g is not None), "").strip() if q else ""
    tgt = head + ((" — " + said) if said else "")
    return ("Board", clip(tgt, 200))


def agent_of(event):
    at = first(event, "agent_type", "agentType", "subagent_type", default="")
    aid = first(event, "agent_id", "agentId", default="")
    if at or aid:
        return "sub", (at or "subagent")
    return "main", "Main agent"


def cur_prompt(c, sid):
    r = c.execute("SELECT id FROM prompts WHERE session_id=? ORDER BY id DESC "
                  "LIMIT 1", (sid,)).fetchone()
    if r:
        return r[0]
    cur = c.execute("INSERT INTO prompts(session_id,ask,ts) VALUES(?,?,?)",
                    (sid, "(session)", now()))
    return cur.lastrowid


def touch_session(c, sid, project, state, title=None):
    row = c.execute("SELECT session_id FROM sessions WHERE session_id=?",
                    (sid,)).fetchone()
    if row:
        if title:
            c.execute("UPDATE sessions SET state=?, updated_at=?, title=? "
                      "WHERE session_id=?", (state, now(), title, sid))
        else:
            c.execute("UPDATE sessions SET state=?, updated_at=? "
                      "WHERE session_id=?", (state, now(), sid))
    else:
        c.execute("INSERT INTO sessions(session_id,title,project,state,"
                  "started_at,updated_at) VALUES(?,?,?,?,?,?)",
                  (sid, title or project or "session", project, state,
                   now(), now()))


# When the Trello worker pulls a card it prints "[[APM-STORY]] <card name>".
# We read that from the Bash output so each card becomes its own dashboard
# section (grouped by story), instead of everything landing under the one
# /work-board prompt the user typed.
STORY_SENTINEL = "[[APM-STORY]]"


def story_from_response(event):
    """Return the card name a `work.py next` just pulled, or '' if none."""
    resp = first(event, "tool_response", "toolResponse", "output",
                 "stdout", default="")
    if isinstance(resp, dict):
        resp = " ".join(str(resp.get(k, "")) for k in
                        ("stdout", "stderr", "output", "content", "result"))
    resp = resp if isinstance(resp, str) else str(resp)
    i = resp.find(STORY_SENTINEL)
    if i < 0:
        return ""
    tail = resp[i + len(STORY_SENTINEL):].splitlines()
    return tail[0].strip() if tail else ""


def open_story_section(c, sid, event):
    """If a card was just pulled, start a new prompt row for it so the following
    ops group under that story. Deduped against the latest row."""
    name = story_from_response(event)
    if not name:
        return
    ask = "📋 " + clip(name, 200)
    last = c.execute("SELECT ask FROM prompts WHERE session_id=? "
                     "ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
    if last and last[0] == ask:
        return
    c.execute("INSERT INTO prompts(session_id,ask,ts) VALUES(?,?,?)",
              (sid, ask, now()))


def handle(event):
    name = first(event, "hook_event_name", "hook_event", default="")
    sid = first(event, "session_id", "sessionId", default="unknown")
    cwd = first(event, "cwd", "project_dir", default="")
    project = Path(cwd).name if cwd else ""

    # --- opt-out gates (run BEFORE anything is written) ---
    # 1) whole process off: launch with  AGENT_DASH_OFF=1 claude
    if os.environ.get("AGENT_DASH_OFF"):
        return
    # 2) per-chat: type "#notrack" in a message to stop tracking this chat
    #    (and wipe anything already captured for it); "#track" resumes.
    if name == "UserPromptSubmit":
        low = first(event, "prompt", "user_prompt", "message", default="").lower()
        if "#notrack" in low:
            mute(sid)
            purge_session(sid)
            return
        if "#track" in low:
            unmute(sid)
    if is_muted(sid):
        return

    with db() as c:
        if name == "UserPromptSubmit":
            prompt = first(event, "prompt", "user_prompt", "message", default="")
            if is_system_prompt(prompt):
                # injected system/task turn, not a real user prompt - skip it
                touch_session(c, sid, project, "running")
            else:
                stitle = first(event, "session_title", "sessionTitle", default="")
                row = c.execute("SELECT title FROM sessions WHERE session_id=?",
                                (sid,)).fetchone()
                if row is None:
                    # new chat: title = real custom title, else this first prompt
                    c.execute("INSERT INTO sessions(session_id,title,project,"
                              "state,started_at,updated_at) VALUES(?,?,?,?,?,?)",
                              (sid, stitle or clip(prompt, 60), project,
                               "running", now(), now()))
                else:
                    # keep the title STABLE; only upgrade to a real custom title,
                    # or replace a placeholder left by a tool that fired first.
                    cur_title = row[0]
                    new_title = None
                    if stitle and stitle != cur_title:
                        new_title = stitle
                    elif cur_title in ("", None, project, "session"):
                        new_title = clip(prompt, 60)
                    if new_title:
                        c.execute("UPDATE sessions SET title=?, state='running', "
                                  "updated_at=? WHERE session_id=?",
                                  (new_title, now(), sid))
                    else:
                        c.execute("UPDATE sessions SET state='running', "
                                  "updated_at=? WHERE session_id=?", (now(), sid))
                c.execute("INSERT INTO prompts(session_id,ask,ts) VALUES(?,?,?)",
                          (sid, clip(prompt, 300), now()))

        elif name in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
            tool = first(event, "tool_name", "toolName", "tool", default="?")
            ti = first(event, "tool_input", "toolInput", "input", default={})
            tuid = first(event, "tool_use_id", "toolUseId", default="")
            ag, agn = agent_of(event)
            ask = tool in ASK_TOOLS
            if ask:
                disp_tool = "◆ asked you"
                tgt = question_text(tool, ti)
                routine = 0
            else:
                disp_tool = tool
                tgt = target_of(tool, ti)
                routine = 1 if tool in READ_TOOLS else 0
                if tool == "Bash":
                    ba = board_action(ti.get("command")
                                      if isinstance(ti, dict) else "")
                    if ba:
                        disp_tool, tgt = ba   # readable "Board" action, kept visible
            touch_session(c, sid, project, "running")
            pid = cur_prompt(c, sid)
            # the agent is active again -> any earlier "needs you" is resolved
            c.execute("UPDATE ops SET status='done' WHERE session_id=? AND "
                      "status='blocked' AND tool='◆ needs you'", (sid,))

            if name == "PreToolUse":
                # Insert once (dedup by tool_use_id). An 'ask' goes straight to
                # 'blocked' = "needs your answer"; everything else is 'doing'.
                exists = True
                if tuid:
                    exists = c.execute(
                        "SELECT 1 FROM ops WHERE tool_use_id=? AND session_id=? "
                        "LIMIT 1", (tuid, sid)).fetchone() is not None
                if tuid and not exists:
                    c.execute(
                        "INSERT INTO ops(session_id,prompt_id,tool_use_id,ag,"
                        "agn,ts,tool,tgt,status,why,diff,routine) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (sid, pid, tuid, ag, agn, now(), disp_tool, tgt,
                         "blocked" if ask else "doing",
                         ("waiting for your answer" if ask else
                          clip(first(ti, "description", default=""), 200)),
                         "", routine))
            elif ask:
                # the question was answered (Post) or cancelled (Failure)
                ans = "done" if name == "PostToolUse" else "blocked"
                updated = 0
                if tuid:
                    updated = c.execute(
                        "UPDATE ops SET status=? WHERE tool_use_id=? AND "
                        "session_id=?", (ans, tuid, sid)).rowcount
                if not updated:
                    c.execute(
                        "INSERT INTO ops(session_id,prompt_id,tool_use_id,ag,"
                        "agn,ts,tool,tgt,status,why,diff,routine) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (sid, pid, tuid, ag, agn, now(), disp_tool, tgt, ans,
                         "asked you a question", "", 0))
            else:
                status = "done" if name == "PostToolUse" else "blocked"
                diff = diff_of(tool, ti) if name == "PostToolUse" else ""
                why = clip(first(ti, "description", default=""), 200)
                if name == "PostToolUseFailure":
                    err = clip(first(event, "error", "message",
                                     "tool_response", default="failed"), 200)
                    why = err
                    tgt = (tgt + "  —  " + err) if tgt else err
                # try to flip the matching 'doing' op from PreToolUse
                updated = 0
                if tuid:
                    cur = c.execute(
                        "UPDATE ops SET status=?, diff=COALESCE(NULLIF(?,''),"
                        "diff), tgt=?, why=COALESCE(NULLIF(?,''),why) "
                        "WHERE tool_use_id=? AND session_id=? AND status='doing'",
                        (status, diff, tgt, why, tuid, sid))
                    updated = cur.rowcount
                if not updated:
                    c.execute(
                        "INSERT INTO ops(session_id,prompt_id,tool_use_id,ag,"
                        "agn,ts,tool,tgt,status,why,diff,routine) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (sid, pid, tuid, ag, agn, now(), tool, tgt, status,
                         why, diff, routine))

                # The to-do list -> the Do/Doing/Done plan cards. On each
                # TodoWrite we rebuild this prompt's plan snapshot.
                if name == "PostToolUse" and tool == "TodoWrite" \
                        and isinstance(ti, dict) and isinstance(ti.get("todos"), list):
                    c.execute("DELETE FROM ops WHERE prompt_id=? AND "
                              "tool_use_id='plan'", (pid,))
                    smap = {"pending": "do", "in_progress": "doing",
                            "completed": "done"}
                    for td in ti["todos"]:
                        if not isinstance(td, dict):
                            continue
                        st = smap.get(td.get("status", "pending"), "do")
                        txt = td.get("content") or td.get("activeForm") or ""
                        c.execute(
                            "INSERT INTO ops(session_id,prompt_id,tool_use_id,"
                            "ag,agn,ts,tool,tgt,status,why,diff,routine) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (sid, pid, "plan", "main", "Main agent", now(),
                             "◻ task", clip(txt, 160), st, "", "", 0))

            # remember the file's FULL path (not just its basename) so the
            # dashboard can open it / reveal it in Explorer later
            fp = fullpath_of(ti)
            if fp and tuid:
                c.execute("UPDATE ops SET path=? WHERE tool_use_id=? AND "
                          "session_id=? AND (path IS NULL OR path='')",
                          (fp, tuid, sid))

            # keep the FULL command (newlines intact) for Bash, so the detail
            # view/copy can show it even though the row label (tgt) is clipped.
            fullcmd = ti.get("command") if isinstance(ti, dict) else ""
            if fullcmd and tuid:
                c.execute("UPDATE ops SET full=? WHERE tool_use_id=? AND "
                          "session_id=? AND (full IS NULL OR full='')",
                          (fullcmd, tuid, sid))

            # Trello worker just pulled a card -> open its own dashboard section
            # so the following work groups by story, not by the /work-board
            # prompt. (The `next` op itself stays in the prior section.)
            if name == "PostToolUse" and tool == "Bash":
                open_story_section(c, sid, event)

        elif name == "Notification":
            msg = first(event, "message", "notification", "body",
                        default="(needs you)")
            touch_session(c, sid, project, "running")
            pid = cur_prompt(c, sid)
            c.execute(
                "INSERT INTO ops(session_id,prompt_id,tool_use_id,ag,agn,ts,"
                "tool,tgt,status,why,diff,routine) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, pid, "", "main", "Main agent", now(),
                 "◆ needs you", clip(msg, 160), "blocked", clip(msg, 200),
                 "", 0))

        elif name == "Stop":
            touch_session(c, sid, project, "idle")
            # close any real op left hanging in 'doing' (a missed PostToolUse);
            # leave plan items (tool_use_id='plan') as the to-do list set them.
            c.execute("UPDATE ops SET status='done' WHERE session_id=? AND "
                      "status='doing' AND tool_use_id!='plan'", (sid,))
            # a 'needs you' notification is resolved once the turn ends
            c.execute("UPDATE ops SET status='done' WHERE session_id=? AND "
                      "status='blocked' AND tool='◆ needs you'", (sid,))

        # record the full working directory once (for the folder tooltip)
        if cwd:
            c.execute("UPDATE sessions SET cwd=? WHERE session_id=? AND "
                      "(cwd IS NULL OR cwd='')", (cwd, sid))
        c.commit()


def main():
    try:
        raw = sys.stdin.read()
        handle(json.loads(raw) if raw.strip() else {})
    except Exception as e:
        try:
            ERRLOG.parent.mkdir(parents=True, exist_ok=True)
            with open(ERRLOG, "a", encoding="utf-8") as f:
                f.write(f"{now()}  {type(e).__name__}: {e}\n")
        except Exception:
            pass
    sys.exit(0)


if __name__ == "__main__":
    main()

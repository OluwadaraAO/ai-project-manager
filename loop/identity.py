#!/usr/bin/env python3
"""Who is acting on a Trello card — the Claude Code chat behind a worker command.

Every Bash command a chat runs carries CLAUDE_CODE_SESSION_ID in its
environment, and the dashboard already stores a friendly title per chat in
dashboard.db. We read BOTH at runtime (nothing hard-coded) so a card can say
which chat made it and which chat last worked it, and hand you the exact
command to reopen that chat and continue.

Nothing here touches the network; it only reads an env var and the local
dashboard database (read-only). Safe to import from any worker command.
"""
import os
import sqlite3
from pathlib import Path

# dashboard.db lives in the sibling dashboard/ folder — the same file the hook
# and the server share. Honour AGENT_DASH_DB, the same override the hook uses.
_DB = Path(os.environ.get(
    "AGENT_DASH_DB",
    Path(__file__).resolve().parent.parent / "dashboard" / "dashboard.db"))

# Claude Code exposes the chat's id to every Bash command it runs. Newer builds
# use CLAUDE_CODE_SESSION_ID; keep the older name as a fallback.
_SID_ENV = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID")

# First token of the card's chat block, so we can find/replace it in a
# description without disturbing the plan text above it.
CHAT_MARK = "\U0001f916 Chat ·"   # "🤖 Chat ·"


def session_id():
    """The acting chat's id, or '' when run outside Claude Code."""
    for k in _SID_ENV:
        v = os.environ.get(k)
        if v:
            return v
    return ""


def _title(sid):
    """The dashboard's friendly name for a chat, or '' if it hasn't seen it."""
    if not sid or not _DB.exists():
        return ""
    try:
        con = sqlite3.connect("file:%s?mode=ro" % _DB.as_posix(),
                              uri=True, timeout=2)
        try:
            r = con.execute(
                "SELECT title FROM sessions WHERE session_id=?",
                (sid,)).fetchone()
        finally:
            con.close()
        return (r[0] or "").strip() if r else ""
    except Exception:
        return ""


def label(sid=None):
    """Human handle for a chat: '<title> · <6-char id>'. Degrades cleanly when
    run from a plain terminal, or before the dashboard has recorded the chat."""
    sid = session_id() if sid is None else sid
    if not sid:
        return "a terminal (no chat)"
    return "%s · %s" % (_title(sid) or "untitled chat", sid[:6])


def resume_cmd(sid=None):
    """The command that reopens a chat to continue it, or '' if unknown."""
    sid = session_id() if sid is None else sid
    return ("claude --resume " + sid) if sid else ""


# --- the card's chat block --------------------------------------------------
def render_block(maker, worker, sid):
    lines = [CHAT_MARK + " who's on this card",
             "• made by: " + (maker or "(not recorded)"),
             "• last worked by: " + (worker or "(not yet)")]
    rc = resume_cmd(sid)
    if rc:
        lines.append("• continue in that chat: `%s`" % rc)
    return "\n".join(lines)


def _field(desc, key):
    for ln in (desc or "").splitlines():
        s = ln.strip()
        if s.startswith("• " + key + ":"):
            return s.split(":", 1)[1].strip()
    return ""


def made_by(desc):
    """Read the 'made by' handle off a card's existing block, or ''."""
    return _field(desc, "made by")


def block_of(desc):
    """The chat block already on a description, or '' if there is none."""
    i = (desc or "").find(CHAT_MARK)
    return desc[i:].strip() if i >= 0 else ""


def strip_block(desc):
    """A description with any chat block removed."""
    i = (desc or "").find(CHAT_MARK)
    return (desc[:i].rstrip() if i >= 0 else (desc or "").rstrip())


def with_block(desc, maker, worker, sid):
    base = strip_block(desc)
    block = render_block(maker, worker, sid)
    return (base + ("\n\n" if base else "") + block).strip()


def stamp_made(desc=""):
    """Record the current chat as this card's maker (and first worker)."""
    me = label()
    return with_block(desc, me, me, session_id())


def stamp_worked(desc):
    """Record the current chat as the last to work the card; keep the maker."""
    return with_block(desc, made_by(desc) or "(not recorded)",
                      label(), session_id())


if __name__ == "__main__":
    print("session id :", session_id() or "(none — not inside a chat)")
    print("chat label :", label())
    print("reopen with:", resume_cmd() or "(n/a)")

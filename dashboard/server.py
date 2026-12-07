#!/usr/bin/env python3
"""Agent Dashboard - local server (pure standard library, no pip installs).

Serves the dashboard page and a small JSON API backed by the same SQLite file
the hook writes to. Read-only over the agent data; owns notes.

Run:  python server.py        ->  http://127.0.0.1:8787
"""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = Path(os.environ.get("AGENT_DASH_DB", HERE / "dashboard.db"))
# Sessions never to track again (shared with dash_hook.py: one id per line).
# A dashboard "delete" adds the chat here so a still-open Claude Code session
# can't silently re-create it. `#track` in that chat removes it again.
MUTED = DB.parent / "untracked_sessions.txt"


def mute_session(sid):
    try:
        s = set(x.strip() for x in
                MUTED.read_text(encoding="utf-8").splitlines() if x.strip()) \
            if MUTED.exists() else set()
        s.add(sid)
        MUTED.parent.mkdir(parents=True, exist_ok=True)
        MUTED.write_text("\n".join(sorted(s)) + "\n", encoding="utf-8")
    except Exception:
        pass
PORT = int(os.environ.get("AGENT_DASH_PORT", "8787"))

CHANGE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
OLLAMA = os.environ.get("AGENT_DASH_OLLAMA", "http://127.0.0.1:11434")
MODEL = os.environ.get("AGENT_DASH_MODEL", "qwen2.5-coder:3b")
# Rolling retention: OFF by default — chats are kept forever and nothing is
# auto-deleted. Opt in by setting AGENT_DASH_RETENTION_DAYS to a positive number
# of days (e.g. 14) if you ever want old, inactive chats dropped automatically.
try:
    RETENTION_DAYS = int(os.environ.get("AGENT_DASH_RETENTION_DAYS", "0"))
except ValueError:
    RETENTION_DAYS = 0


# ---- project size on disk (per-chat) ----------------------------------------
# Walks a project's working directory and totals every file, plus a subtotal of
# database files. No exclusions — node_modules, .git and caches are all counted,
# so the number matches real disk usage. The walk can be slow on a big tree, so
# results are cached in memory for a short while and keyed by folder.
_SIZE_CACHE = {}          # cwd -> (computed_at_monotonic, result_dict)
_SIZE_TTL = 60.0          # seconds a measurement stays fresh
_DB_EXTS = (".db", ".sqlite", ".sqlite3", ".db3", ".sqlitedb")


def dir_size(cwd):
    """Return {ok,total,db,files,dbfiles,partial} for a project folder.

    total/db are bytes; files/dbfiles are counts. `partial` is True if the walk
    hit folders it couldn't read (permissions, files vanishing mid-walk)."""
    import time as _time
    cwd = (cwd or "").strip()
    if not cwd or not os.path.isdir(cwd):
        return {"ok": False}
    now = _time.monotonic()
    hit = _SIZE_CACHE.get(cwd)
    if hit and (now - hit[0]) < _SIZE_TTL:
        return hit[1]
    total = dbtotal = files = dbfiles = 0
    partial = False
    for root, dirs, names in os.walk(cwd, onerror=lambda e: None):
        for nm in names:
            fp = os.path.join(root, nm)
            try:
                sz = os.stat(fp, follow_symlinks=False).st_size
            except OSError:
                partial = True
                continue
            total += sz
            files += 1
            if nm.lower().endswith(_DB_EXTS):
                dbtotal += sz
                dbfiles += 1
    res = {"ok": True, "total": total, "db": dbtotal,
           "files": files, "dbfiles": dbfiles, "partial": partial}
    _SIZE_CACHE[cwd] = (now, res)
    return res


def reveal(path, cwd=""):
    """Open the file's folder in the OS file manager and select it.

    Local-only convenience. Uses a process arg list (no shell) so the path is
    never interpreted. Falls back to the parent folder if the file is gone.
    """
    p = path or ""
    if not os.path.isabs(p) and cwd:
        p = os.path.join(cwd, p)
    p = os.path.normpath(p)
    try:
        if os.name == "nt":
            if os.path.isdir(p):
                subprocess.Popen(["explorer", p])
                return True, p
            if os.path.exists(p):
                subprocess.Popen(["explorer", "/select,", p])
                return True, p
            d = os.path.dirname(p)
            if d and os.path.isdir(d):
                subprocess.Popen(["explorer", d])
                return True, d
            return False, p
        # mac / linux: open the containing folder
        tgt = p if os.path.isdir(p) else os.path.dirname(p)
        if not os.path.isdir(tgt):
            return False, p
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, tgt])
        return True, tgt
    except Exception:
        return False, p


def find_editor():
    """Locate a code editor without relying only on PATH.

    $AGENT_DASH_EDITOR wins; then code / codium / subl on PATH; then, on Windows,
    the usual VS Code / VSCodium install locations (so it works even when the
    'code' command was never added to PATH). Returns '' if none found."""
    ed = os.environ.get("AGENT_DASH_EDITOR", "").strip()
    if ed:
        return ed
    for name in ("code", "codium", "subl"):
        w = shutil.which(name)
        if w:
            return w
    if os.name == "nt":
        bases = [os.environ.get("LOCALAPPDATA", ""),
                 os.environ.get("ProgramFiles", ""),
                 os.environ.get("ProgramFiles(x86)", "")]
        # prefer the GUI .exe (launches cleanly, no console) over the .cmd shim,
        # which can fail silently when spawned from the detached window-less server
        rel = [("Microsoft VS Code", "Code.exe"),
               ("Programs", "Microsoft VS Code", "Code.exe"),
               ("Programs", "VSCodium", "VSCodium.exe"),
               ("Programs", "Microsoft VS Code", "bin", "code.cmd"),
               ("Microsoft VS Code", "bin", "code.cmd"),
               ("Programs", "VSCodium", "bin", "codium.cmd")]
        for base in bases:
            if not base:
                continue
            for parts in rel:
                c = os.path.join(base, *parts)
                if os.path.exists(c):
                    return c
    return ""


# Extensions that would RUN (with side effects) instead of opening if handed to
# the OS default handler. These go to an editor so you VIEW them, never execute.
RUN_EXT = {".py", ".pyw", ".bat", ".cmd", ".ps1", ".psm1", ".sh", ".exe",
           ".com", ".scr", ".msi", ".vbs", ".vbe", ".js", ".jse", ".wsf",
           ".wsh", ".reg", ".jar", ".app"}


def open_in_editor(p):
    """Launch a configured/known editor on p. Returns True if one was found."""
    exe = find_editor()
    if not exe:
        return False
    if exe.lower().endswith(".exe"):
        subprocess.Popen([exe, p], close_fds=True)      # GUI binary, no shell
    else:
        subprocess.Popen('"%s" "%s"' % (exe, p), shell=True)  # .cmd/.bat shim
    return True


def open_file(path, cwd=""):
    """Open the file in whatever app the computer uses for that type.

    Hands the file to the OS default handler (os.startfile on Windows, open /
    xdg-open elsewhere) so a .csv opens in Excel, a .json/.md in your default
    viewer, and so on. Code/script files (see RUN_EXT) would *execute* instead of
    open, so those go to an editor to be viewed; if no editor is found they're
    revealed in Explorer rather than run."""
    p = path or ""
    if not os.path.isabs(p) and cwd:
        p = os.path.join(cwd, p)
    p = os.path.normpath(p)
    if not os.path.exists(p):
        return False, p
    ext = os.path.splitext(p)[1].lower()
    try:
        # scripts/binaries: view in an editor, never run them
        if ext in RUN_EXT:
            if open_in_editor(p):
                return True, p
            if os.name == "nt":
                return reveal(p, cwd)   # no editor -> reveal, don't execute

        # everything else: the OS default app for that file type
        if os.name == "nt":
            os.startfile(p)             # noqa: S606 - default handler, not a shell
            return True, p
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, p])
        return True, p
    except Exception:
        return False, p


def ollama(prompt):
    body = json.dumps({"model": MODEL, "prompt": prompt, "stream": False,
                       "options": {"temperature": 0.2, "num_predict": 220}}
                      ).encode()
    req = urllib.request.Request(OLLAMA + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    out = json.loads(urllib.request.urlopen(req, timeout=120).read().decode())
    return (out.get("response") or "").strip()


def explain_prompt(tool, tgt, diff):
    p = ["You explain one action an AI coding agent took, for a non-expert "
         "teammate. In 2-4 short plain-English sentences, say what it does and "
         "why it matters. No preamble, no code fences, no bullet lists.",
         "", "Tool: %s" % tool, "Target: %s" % tgt]
    if diff:
        lines = []
        for d in diff[:40]:
            pre = {"add": "+ ", "del": "- ", "ctx": "  "}.get(d[0], "  ")
            lines.append(pre + str(d[1]))
        p.append("Change:\n" + ("\n".join(lines))[:2500])
    p.append("\nExplanation:")
    return "\n".join(p)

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
  status TEXT, why TEXT, diff TEXT, routine INTEGER DEFAULT 0, explanation TEXT);
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT, whentxt TEXT, tag TEXT, ref TEXT);
CREATE TABLE IF NOT EXISTS todos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT, done INTEGER DEFAULT 0,
  created_at TEXT, done_at TEXT, ref TEXT);
"""
_lock = threading.Lock()


def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=5)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    c.executescript(SCHEMA)
    # migrate older DBs that predate the 'ref' column
    for tbl, col in (("notes", "ref"), ("todos", "ref"),
                     ("sessions", "cwd"), ("sessions", "hidden"),
                     ("ops", "explanation"), ("ops", "path"), ("ops", "full"),
                     ("prompts", "understanding")):
        try:
            if col not in [r[1] for r in c.execute(
                    "PRAGMA table_info(%s)" % tbl)]:
                c.execute("ALTER TABLE %s ADD COLUMN %s TEXT" % (tbl, col))
        except Exception:
            pass
    # 'ord' = manual drag-to-reorder position (lower = higher in the list).
    # On first add, backfill from the current newest-first display order.
    for tbl in ("notes", "todos"):
        try:
            if "ord" not in [r[1] for r in c.execute(
                    "PRAGMA table_info(%s)" % tbl)]:
                c.execute("ALTER TABLE %s ADD COLUMN ord REAL" % tbl)
                c.execute("UPDATE {t} SET ord=(SELECT COUNT(*) FROM {t} b "
                          "WHERE b.id > {t}.id)".format(t=tbl))
        except Exception:
            pass
    # 'notified' tracks which blocks have already pinged Teams. New rows default
    # to 0 (unseen); on first add, backfill existing rows to 1 so we never alert
    # on history.
    try:
        if "notified" not in [r[1] for r in c.execute(
                "PRAGMA table_info(ops)")]:
            c.execute("ALTER TABLE ops ADD COLUMN notified INTEGER DEFAULT 0")
            c.execute("UPDATE ops SET notified=1")
    except Exception:
        pass
    return c


def snapshot_db(c):
    """One-deep safety backup before a destructive delete. Checkpoints the WAL
    first so the copied file is complete. Best-effort — never blocks the delete."""
    try:
        c.execute("PRAGMA wal_checkpoint(FULL)")
        shutil.copy2(DB, DB.with_name(DB.name + ".bak"))
    except Exception:
        pass


def decorate(tool, status):
    if tool.startswith(("◆", "✕", "⟳", "✎")):
        return tool
    if status == "blocked":
        return "✕ " + tool          # ✕
    if tool in CHANGE_TOOLS:
        return "✎ " + tool          # ✎
    return tool


def looks_system(a):
    """Defensive: hide any injected system/task turns captured as prompts."""
    s = (a or "").lstrip()
    if s[:8].lower().startswith("[system"):
        return True
    low = s[:400].lower()
    return s.startswith("<") and any(m in low for m in (
        "task-notification", "system-reminder", "ide_selection", "ide_opened",
        "local-command", "command-name", "command-message",
        "cross-session-message", "agent-message"))


def build_state():
    with db() as c:
        sess = c.execute(
            "SELECT * FROM sessions ORDER BY updated_at DESC LIMIT 60"
        ).fetchall()
        out = []
        hidden_out = []
        for s in sess:
            if (s["hidden"] if "hidden" in s.keys() else "") == "1":
                pc = c.execute("SELECT COUNT(*) FROM prompts WHERE "
                               "session_id=?", (s["session_id"],)).fetchone()[0]
                hidden_out.append({"id": s["session_id"],
                                   "title": s["title"] or "session",
                                   "prompts": pc})
                continue
            sess_running = (s["state"] == "running")
            prompts = c.execute(
                "SELECT * FROM prompts WHERE session_id=? ORDER BY id",
                (s["session_id"],)).fetchall()
            p_out = []
            for p in prompts:
                if looks_system(p["ask"]):
                    continue
                ops = c.execute(
                    "SELECT * FROM ops WHERE prompt_id=? ORDER BY id",
                    (p["id"],)).fetchall()
                o_out = []
                for o in ops:
                    try:
                        diff = json.loads(o["diff"]) if o["diff"] else None
                    except Exception:
                        diff = None
                    raw = o["status"]
                    is_ask = (o["tool"] or "").startswith("◆")
                    # A tool failure isn't "blocked" (nothing is waiting) — it's
                    # done-with-an-error. Keep its ✕ but move it out of the
                    # blocked lane. A "needs you"/"asked you" is a live block
                    # only while the chat runs; on a finished chat it's resolved.
                    err = (raw == "blocked" and not is_ask)
                    st = raw
                    if err:
                        st = "done"
                    elif is_ask and raw == "blocked" and not sess_running:
                        st = "done"
                    o_out.append({
                        "id": o["id"], "ag": o["ag"], "agn": o["agn"],
                        "t": o["ts"], "tool": decorate(o["tool"], raw),
                        "tgt": o["tgt"], "status": st, "err": err,
                        "path": (o["path"] if "path" in o.keys() else "") or "",
                        "full": (o["full"] if "full" in o.keys() else "") or "",
                        "why": o["why"] or "", "diff": diff,
                        "routine": bool(o["routine"]),
                        "explanation": (o["explanation"]
                                        if "explanation" in o.keys() else "")
                        or "",
                    })
                if o_out:
                    _ask = p["ask"] or ""
                    # "How the agent understood it" = the agent's OWN words: the
                    # first real reason it gave while working this prompt (the
                    # `why`/description it passed to a tool). No local-model guess.
                    und = ""
                    for o in o_out:
                        w = (o["why"] or "").strip()
                        if w and not o["tool"].startswith(("◆", "✕")):
                            und = w
                            break
                    p_out.append({"id": p["id"],
                                  "ask": ("(before first prompt)"
                                          if _ask == "(session)" else _ask),
                                  "t": p["ts"], "ops": o_out,
                                  "understanding": und})
            state = "running" if s["state"] == "running" else "done"
            out.append({
                "id": s["session_id"], "project": s["project"] or "",
                "cwd": (s["cwd"] if "cwd" in s.keys() else "") or "",
                "title": s["title"] or "session", "state": state,
                "prompts": p_out,
            })
        notes = [dict(id=n["id"], body=n["body"], when=n["whentxt"],
                      tag=n["tag"] or "", ref=(n["ref"] or ""))
                 for n in c.execute(
                     "SELECT * FROM notes ORDER BY ord ASC, id DESC")]
        todos = [dict(id=t["id"], body=t["body"], done=bool(t["done"]),
                      ref=(t["ref"] or ""))
                 for t in c.execute(
                     "SELECT * FROM todos ORDER BY ord ASC, id DESC")]
    # drop sessions that have no visible ops yet
    out = [s for s in out if s["prompts"]]
    return {"sessions": out, "hidden": hidden_out, "notes": notes,
            "todos": todos, "ts": datetime.now().strftime("%H:%M:%S")}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/index"):
            f = HERE / "static" / "index.html"
            if f.exists():
                self._send(200, f.read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(404, "index.html missing", "text/plain")
        elif self.path == "/api/state":
            self._send(200, json.dumps(build_state()))
        elif self.path.startswith("/api/projectsize"):
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            cwd = (q.get("cwd", [""])[0] or "").strip()
            self._send(200, json.dumps(dir_size(cwd)))
        else:
            self._send(404, "{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) if n else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except Exception:
            data = {}
        if self.path == "/api/notes":
            body = (data.get("body") or "").strip()
            if not body:
                return self._send(400, '{"error":"empty"}')
            when = (data.get("when") or "").strip() or \
                datetime.now().strftime("%y%m%d · %H:%M")
            tag = (data.get("tag") or "").strip()
            ref = (data.get("ref") or "").strip()
            with _lock, db() as c:
                cur = c.execute(
                    "INSERT INTO notes(body,whentxt,tag,ref) VALUES(?,?,?,?)",
                    (body, when, tag, ref))
                nid = cur.lastrowid
                c.execute("UPDATE notes SET ord=(SELECT COALESCE(MIN(ord),0)-1 "
                          "FROM notes WHERE id<>?) WHERE id=?", (nid, nid))
                c.commit()
            return self._send(200, json.dumps({"id": nid}))
        if self.path == "/api/todos":
            body = (data.get("body") or "").strip()
            if not body:
                return self._send(400, '{"error":"empty"}')
            ref = (data.get("ref") or "").strip()
            with _lock, db() as c:
                cur = c.execute(
                    "INSERT INTO todos(body,done,created_at,ref) VALUES(?,0,?,?)",
                    (body, datetime.now().strftime("%y%m%d · %H:%M"), ref))
                tid = cur.lastrowid
                c.execute("UPDATE todos SET ord=(SELECT COALESCE(MIN(ord),0)-1 "
                          "FROM todos WHERE id<>?) WHERE id=?", (tid, tid))
                c.commit()
            return self._send(200, json.dumps({"id": tid}))
        if self.path in ("/api/notes/reorder", "/api/todos/reorder"):
            tbl = "notes" if "notes" in self.path else "todos"
            ids = data.get("ids") or []
            try:
                ids = [int(x) for x in ids]
            except Exception:
                return self._send(400, '{"error":"bad ids"}')
            with _lock, db() as c:
                for i, rid in enumerate(ids):
                    c.execute("UPDATE %s SET ord=? WHERE id=?" % tbl, (i, rid))
                c.commit()
            return self._send(200, json.dumps({"ok": True, "n": len(ids)}))
        if self.path == "/api/reveal":
            ok, used = reveal((data.get("path") or "").strip(),
                              (data.get("cwd") or "").strip())
            return self._send(200, json.dumps({"ok": ok, "path": used}))
        if self.path == "/api/openfile":
            ok, used = open_file((data.get("path") or "").strip(),
                                 (data.get("cwd") or "").strip())
            return self._send(200, json.dumps({"ok": ok, "path": used}))
        if self.path in ("/api/session/hide", "/api/session/show"):
            sid = (data.get("id") or "").strip()
            if not sid:
                return self._send(400, '{"error":"no id"}')
            val = "1" if self.path.endswith("hide") else ""
            with _lock, db() as c:
                c.execute("UPDATE sessions SET hidden=? WHERE session_id=?",
                          (val, sid))
                c.commit()
            return self._send(200, '{"ok":true}')
        if self.path == "/api/session/delete":
            sid = (data.get("id") or "").strip()
            if not sid:
                return self._send(400, '{"error":"no id"}')
            with _lock, db() as c:
                c.execute("DELETE FROM ops WHERE session_id=?", (sid,))
                c.execute("DELETE FROM prompts WHERE session_id=?", (sid,))
                c.execute("DELETE FROM sessions WHERE session_id=?", (sid,))
                c.commit()
            mute_session(sid)   # don't let a still-open chat re-create it
            return self._send(200, '{"ok":true}')
        if self.path == "/api/prompts/delete":
            # Partial delete: remove specific prompts (and their actions) while
            # leaving the rest of the chat. Powers per-prompt, multi-select and
            # time-range deletes — the UI sends whichever prompt ids it chose.
            ids = data.get("ids") or []
            try:
                ids = [int(x) for x in ids]
            except Exception:
                return self._send(400, '{"error":"bad ids"}')
            if not ids:
                return self._send(400, '{"error":"no ids"}')
            qs = ",".join("?" * len(ids))
            with _lock, db() as c:
                snapshot_db(c)   # backup before any destructive op
                c.execute("DELETE FROM ops WHERE prompt_id IN (%s)" % qs, ids)
                c.execute("DELETE FROM prompts WHERE id IN (%s)" % qs, ids)
                # tidy up any chat left with nothing in it (don't mute — the
                # session may still be live and should re-appear if it acts)
                c.execute(
                    "DELETE FROM sessions WHERE session_id NOT IN "
                    "(SELECT DISTINCT session_id FROM prompts) AND session_id "
                    "NOT IN (SELECT DISTINCT session_id FROM ops)")
                c.commit()
            return self._send(200, json.dumps({"ok": True, "deleted": len(ids)}))
        if self.path == "/api/explain":
            try:
                oid = int(data.get("id"))
            except Exception:
                return self._send(400, '{"error":"bad id"}')
            with _lock, db() as c:
                row = c.execute("SELECT * FROM ops WHERE id=?",
                                (oid,)).fetchone()
            if not row:
                return self._send(404, '{"error":"no op"}')
            cached = (row["explanation"]
                      if "explanation" in row.keys() else "") or ""
            if cached:
                return self._send(200, json.dumps(
                    {"explanation": cached, "cached": True}))
            try:
                diff = json.loads(row["diff"]) if row["diff"] else None
            except Exception:
                diff = None
            try:
                text = ollama(explain_prompt(row["tool"], row["tgt"], diff))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"explanation": "", "error": "Local model not reachable "
                     "(%s). Is Ollama running?" % type(e).__name__}))
            if text:
                with _lock, db() as c:
                    c.execute("UPDATE ops SET explanation=? WHERE id=?",
                              (text, oid))
                    c.commit()
            return self._send(200, json.dumps({"explanation": text}))
        self._send(404, "{}")

    def do_PATCH(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) if n else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except Exception:
            data = {}
        if self.path.startswith("/api/notes/"):
            try:
                nid = int(self.path.rsplit("/", 1)[1])
            except Exception:
                return self._send(400, "{}")
            if "body" not in data:
                return self._send(400, '{"error":"nothing to edit"}')
            body = (data.get("body") or "").strip()
            if not body:
                return self._send(400, '{"error":"empty"}')
            with _lock, db() as c:
                c.execute("UPDATE notes SET body=? WHERE id=?", (body, nid))
                c.commit()
            return self._send(200, "{}")
        if self.path.startswith("/api/todos/"):
            try:
                tid = int(self.path.rsplit("/", 1)[1])
            except Exception:
                return self._send(400, "{}")
            # Edit the text: PATCH {"body": "..."}
            if "body" in data:
                body = (data.get("body") or "").strip()
                if not body:
                    return self._send(400, '{"error":"empty"}')
                with _lock, db() as c:
                    c.execute("UPDATE todos SET body=? WHERE id=?", (body, tid))
                    c.commit()
                return self._send(200, "{}")
            # Toggle done: PATCH {"done": true/false}
            done = 1 if data.get("done") else 0
            done_at = datetime.now().strftime("%y%m%d · %H:%M") if done else None
            with _lock, db() as c:
                c.execute("UPDATE todos SET done=?, done_at=? WHERE id=?",
                          (done, done_at, tid))
                c.commit()
            return self._send(200, "{}")
        self._send(404, "{}")

    def do_DELETE(self):
        if self.path.startswith("/api/notes/"):
            try:
                nid = int(self.path.rsplit("/", 1)[1])
            except Exception:
                return self._send(400, "{}")
            with _lock, db() as c:
                c.execute("DELETE FROM notes WHERE id=?", (nid,))
                c.commit()
            return self._send(200, "{}")
        if self.path.startswith("/api/todos/"):
            try:
                tid = int(self.path.rsplit("/", 1)[1])
            except Exception:
                return self._send(400, "{}")
            with _lock, db() as c:
                c.execute("DELETE FROM todos WHERE id=?", (tid,))
                c.commit()
            return self._send(200, "{}")
        self._send(404, "{}")


def prune_old():
    """Rolling retention: delete whole chats with no activity in the last
    RETENTION_DAYS days. Notes and to-dos are NEVER touched. A one-deep safety
    backup (dashboard.db.bak) is written before anything is deleted, and only
    when there is actually something to delete."""
    if RETENTION_DAYS <= 0:
        return
    # updated_at is stored as "%y%m%d · %H:%M:%S"; that format sorts
    # chronologically as plain text, so a string compare is enough.
    cutoff = (datetime.now() - timedelta(days=RETENTION_DAYS)).strftime(
        "%y%m%d · %H:%M:%S")
    with _lock, db() as c:
        stale = [r[0] for r in c.execute(
            "SELECT session_id FROM sessions WHERE updated_at IS NOT NULL "
            "AND updated_at <> '' AND updated_at < ?", (cutoff,)).fetchall()]
        if not stale:
            return
        snapshot_db(c)   # one-deep safety backup before deleting
        qs = ",".join("?" * len(stale))
        c.execute("DELETE FROM ops WHERE session_id IN (%s)" % qs, stale)
        c.execute("DELETE FROM prompts WHERE session_id IN (%s)" % qs, stale)
        c.execute("DELETE FROM sessions WHERE session_id IN (%s)" % qs, stale)
        c.commit()
        print("retention: pruned %d chat(s) with no activity in %d days"
              % (len(stale), RETENTION_DAYS))


def _prune_loop():
    ev = threading.Event()
    while not ev.wait(6 * 3600):   # re-check every 6 hours
        try:
            prune_old()
        except Exception:
            pass


TRANSCRIPTS = Path.home() / ".claude" / "projects"


def latest_ai_title(sid):
    """Claude Code's own chat title for a session, read from its transcript.

    Claude Code writes `{"type":"ai-title","aiTitle":"…"}` records into the
    session's .jsonl as it (re)generates the title; the LAST one is current.
    We read only the file's tail to keep this cheap on big transcripts."""
    try:
        matches = list(TRANSCRIPTS.glob("*/" + sid + ".jsonl"))
        if not matches:
            return None
        fp = max(matches, key=lambda p: p.stat().st_mtime)
        size = fp.stat().st_size
        with open(fp, "rb") as f:
            if size > 1_000_000:          # only the last ~1 MB
                f.seek(size - 1_000_000)
                f.readline()              # drop the partial first line
            data = f.read()
        best = None
        for line in data.decode("utf-8", "ignore").splitlines():
            if '"ai-title"' in line and '"aiTitle"' in line:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") == "ai-title" and d.get("aiTitle"):
                    best = d["aiTitle"]
        return best
    except Exception:
        return None


def refresh_titles():
    """Point each session's title at Claude Code's real chat title."""
    with _lock, db() as c:
        sids = [r[0] for r in c.execute(
            "SELECT session_id FROM sessions").fetchall()]
    for sid in sids:
        t = latest_ai_title(sid)
        if not t:
            continue
        t = t if len(t) <= 100 else t[:99] + "…"
        with _lock, db() as c:
            c.execute("UPDATE sessions SET title=? WHERE session_id=? AND "
                      "COALESCE(title,'')<>?", (t, sid, t))
            c.commit()


def _title_loop():
    ev = threading.Event()
    while not ev.wait(45):                # re-check every 45 s
        try:
            refresh_titles()
        except Exception:
            pass


# --- Teams alert on block ---------------------------------------------------
def teams_webhook():
    """The Teams Incoming/Workflow webhook URL: env var, else teams_webhook.txt
    next to the server. Read fresh each time so you can drop the file in without
    restarting. Empty = notifications off."""
    u = os.environ.get("AGENT_DASH_TEAMS_WEBHOOK", "").strip()
    if u:
        return u
    try:
        for ln in (HERE / "teams_webhook.txt").read_text(
                encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                return ln          # first real URL line; ignore blanks/comments
    except Exception:
        pass
    return ""


def _teams_payload(text):
    # Teams Workflows webhooks expect an Adaptive Card inside a message envelope,
    # not {"text": ...}. One TextBlock per line; first line bold.
    lines = [ln for ln in str(text).split("\n") if ln.strip()]
    # branded header so it reads as "AI Project Manager" even though the Teams
    # sender chip is always the fixed "Workflows" / Flow bot
    body = [{"type": "TextBlock", "text": "🔔 AI Project Manager",
             "weight": "Bolder", "size": "Medium", "color": "Accent"}]
    body += [{"type": "TextBlock", "text": ln, "wrap": True} for ln in lines]
    return {"type": "message", "text": str(text), "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive",
        "content": {"type": "AdaptiveCard",
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "version": "1.4", "body": body}}]}


def notify_teams(text, url=None):
    url = url or teams_webhook()
    if not url:
        return False
    body = json.dumps(_teams_payload(text)).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=15)
        return True
    except Exception:
        return False


def notify_blocked():
    """Ping Teams once for each new 'needs you' block in a running chat."""
    url = teams_webhook()
    if not url:
        return
    with _lock, db() as c:
        rows = c.execute(
            "SELECT o.id AS id, o.tgt AS tgt, s.title AS title FROM ops o "
            "JOIN sessions s ON o.session_id=s.session_id "
            "WHERE o.tool='◆ needs you' AND o.status='blocked' "
            "AND COALESCE(o.notified,0)=0 AND s.state='running'").fetchall()
    for r in rows:
        msg = ("⚠ Agent blocked — %s\n%s\nDashboard: http://127.0.0.1:%d"
               % (r["title"] or "a chat", r["tgt"] or "needs you", PORT))
        if notify_teams(msg, url):
            with _lock, db() as c:
                c.execute("UPDATE ops SET notified=1 WHERE id=?", (r["id"],))
                c.commit()


def _notify_loop():
    ev = threading.Event()
    while not ev.wait(20):                # check for new blocks every 20 s
        try:
            notify_blocked()
        except Exception:
            pass


def main():
    db().close()
    # If a dashboard is already listening, just exit — so it's safe to "start" it
    # every time you open the page. (On Windows a second bind can quietly succeed,
    # so we probe for a live listener rather than rely on a bind error.)
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.settimeout(0.5)
    try:
        probe.connect(("127.0.0.1", PORT))
        print(f"Agent Dashboard already running on :{PORT} — nothing to start.")
        return
    except OSError:
        pass
    finally:
        probe.close()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    try:
        prune_old()                # catch up on startup
        refresh_titles()           # real chat titles on startup
    except Exception:
        pass
    if RETENTION_DAYS > 0:
        threading.Thread(target=_prune_loop, daemon=True).start()
    threading.Thread(target=_title_loop, daemon=True).start()
    threading.Thread(target=_notify_loop, daemon=True).start()
    print(f"Agent Dashboard -> http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    print(f"DB: {DB}  ·  retention: "
          + (f"{RETENTION_DAYS} days" if RETENTION_DAYS > 0 else "off")
          + "  ·  Teams alerts: "
          + ("on" if teams_webhook() else "off (add teams_webhook.txt)"))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()

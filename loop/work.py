#!/usr/bin/env python3
"""Worker CLI - the commands the agent uses to work the Trello board.

This does NOT do the work itself; the agent does the work with its own tools,
in scope, and uses these commands to drive the board and obey the gates.

    py work.py next                     # an open warning/suggestion first, else the top To-do card -> Doing
    py work.py step <card> <item>       # tick a Breakdown step complete
    py work.py comment <card> "<text>"  # add a note to the card
    py work.py done <card> ["<note>"]   # all criteria met -> Done (refused while the card has an open warning)
    py work.py block <card> "<reason>"  # stop at a gate -> Blocked + Teams ping
    py work.py block <card> "<reason>" --until 2026-12-22   # blocked on a date: due date + "Blocked until"
    py work.py warn <card> "<caveat>"   # a caveat -> Warnings lane; settle it before `done`
    py work.py suggest "<title>" ["why"]# an out-of-scope idea -> Suggestions; picked up right after the card
    py work.py resolve <card> "<what>"  # a warning/suggestion acted on (fixed, or the user's answer) -> Done
    py work.py status                   # board summary

Warnings and suggestions are acted on, never parked (owner, 2026-12-17): before moving on, fix it or ask the
user. `next` hands out any an agent filed (they carry a "made by" stamp) before a new card, this chat's own first.

Board = TRELLO_BOARD_ID from secrets.env, or the board the latest plan was
pushed to (push_plan.py stamps board_id into the plan's meta) - so a plan you
just pushed is worked without copying its id anywhere.
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

import trello
import identity

# Card names and comments carry emoji; a Windows console's cp1252 can't print them, and `next` crashed after
# moving the card to Doing, so a rerun pulled a second card. Print UTF-8, replacing what the console can't show.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# plans.py (named/dated plans) lives at the repo root, one level up from loop/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    import plans
except Exception:
    plans = None


def _board_id():
    """Which board to work. An explicit TRELLO_BOARD_ID wins; otherwise use the
    board the latest plan was pushed to, read from that plan's meta.board_id.
    That keeps `push_plan` -> `work` on the same board automatically."""
    bid = os.environ.get("TRELLO_BOARD_ID", "")
    if bid:
        return bid
    if plans:
        try:
            p = plans.latest()
            if p:
                meta = json.loads(Path(p).read_text(encoding="utf-8")).get("meta")
                if isinstance(meta, dict) and meta.get("board_id"):
                    return meta["board_id"]
        except Exception:
            pass
    return ""


BID = _board_id()
# teams_webhook.txt lives in the sibling dashboard/ folder of this repo.
WEBHOOK_FILE = Path(__file__).resolve().parent.parent / "dashboard" / "teams_webhook.txt"
# Prefix on everything the worker writes to Trello. It names the chat behind
# the command (dashboard title + short id), so a comment says WHICH chat acted.
TAG = "\U0001f916 [%s] " % identity.label()
_L = {}


def lists():
    global _L
    if not _L:
        if not BID:
            sys.exit("No board to work: set TRELLO_BOARD_ID in secrets.env, or "
                     "push a plan first (py push_plan.py) so its board is known.")
        _L = {x["name"]: x["id"] for x in trello.board_lists(BID)}
    return _L


def ensure_list(name, pos="bottom"):
    """The id of a board list by name, creating the list if it isn't there yet
    (so `warn` works even on a board that predates the Warnings lane)."""
    L = lists()
    if name in L:
        return L[name]
    lst = trello.create_list(BID, name, pos)
    _L[name] = lst["id"]
    return lst["id"]


def notify_teams(text):
    url = ""
    try:
        for ln in WEBHOOK_FILE.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                url = ln           # first real URL line; ignore blanks/comments
                break
    except Exception:
        url = ""
    if not url:
        return
    card = {"type": "AdaptiveCard",
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "version": "1.4",
            "body": [{"type": "TextBlock", "text": "\U0001f514 AI Project Manager",
                      "weight": "Bolder", "size": "Medium", "color": "Attent"
                      "ion"}]
            + [{"type": "TextBlock", "text": ln, "wrap": True}
               for ln in text.split("\n") if ln.strip()]}
    payload = {"type": "message", "text": text, "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive",
         "content": card}]}
    try:
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=15)
    except Exception:
        pass


FLAG_LANES = ("Warnings", "Suggestions")


def _created(card):
    """When a card was made: a Trello id starts with its creation time, 8 hex digits of Unix seconds."""
    try:
        return int(card["id"][:8], 16)
    except (KeyError, ValueError):
        return 0


def _is_mine(card):
    sid = identity.session_id()
    return bool(sid) and identity.made_by(card.get("desc") or "").endswith(sid[:6])


def open_flags():
    """The warnings and suggestions an agent filed (they carry a "made by" stamp) that nobody has acted on yet:
    this chat's own first, then the oldest. A suggestion a person typed in has no stamp and stays theirs."""
    L = lists()
    found = []
    for lane in FLAG_LANES:
        if lane in L:
            found += [dict(c, lane=lane) for c in trello.cards_in_list(L[lane])
                      if identity.made_by(c.get("desc") or "")]
    return sorted(found, key=lambda c: (not _is_mine(c), _created(c)))


def open_warnings_on(card):
    """The Warnings-lane cards filed about this card: by its id, or by its name for one filed before ids were."""
    wl = lists().get("Warnings")
    if not wl:
        return []
    by_id = "Card id: " + card["id"]
    by_name = "On card: " + (card.get("name") or "") + "\n"
    return [w for w in trello.cards_in_list(wl)
            if by_id in (w.get("desc") or "") or (w.get("desc") or "").startswith(by_name)]


def _print_comments(card_id):
    comments = trello.card_comments(card_id, 8)
    if comments:
        print("\nComments (newest first) — READ THESE; one may answer a prior "
              "block or change what's wanted:")
        for a in comments:
            who = (a.get("memberCreator") or {}).get("fullName") or "someone"
            txt = ((a.get("data") or {}).get("text") or "").replace("\n", " ")
            when = (a.get("date") or "")[:16].replace("T", " ")
            print("  • [%s] %s: %s" % (when, who, txt))


def _hand_out_flag(c, total):
    """A warning or suggestion is acted on before any new card (owner, 2026-12-17: "they are meant to be acted on
    before moving on, e.g. asking the user a question or fixing things")."""
    trello.move_card(c["id"], lists()["Doing"])
    newdesc = identity.stamp_worked(c.get("desc") or "")
    if newdesc != (c.get("desc") or ""):
        trello.update_card(c["id"], desc=newdesc)
    trello.comment_card(c["id"], TAG + "picked this up to act on it.")
    kind = "warning" if c["lane"] == "Warnings" else "suggestion"
    print("[[APM-STORY]] " + c["name"])
    print("=== ACT ON THIS FIRST: an agent filed this %s and nobody has acted on it (%d open) ===" % (kind, total))
    print("card:", c["id"])
    print("title:", c["name"])
    if c.get("desc"):
        print("\n" + c["desc"])
    _print_comments(c["id"])
    print("\nMoved to Doing. Act on it now, before any new card:\n"
          "  - fix it, if that is safe and inside what you may touch; or\n"
          "  - ask the user (one AskUserQuestion: the evidence, then the choice) and do what they answer.\n"
          "Then close it: `py work.py resolve %s \"<what you did, or why it is left>\"`.\n"
          "The user wants it kept for later, or nobody is there to ask (an unattended run)? "
          "Block it with the answer or the question: `py work.py block %s \"...\"`." % (c["id"], c["id"]))


def cmd_next():
    flags = open_flags()
    if flags:
        _hand_out_flag(flags[0], len(flags))
        return
    todo = trello.cards_in_list(lists()["To do"])
    if not todo:
        print("To-do is empty. Nothing to pull.")
        return
    c = todo[0]
    trello.move_card(c["id"], lists()["Doing"])
    # Stamp this chat onto the card: a 'last worked by' line in the description
    # (updated in place, maker preserved) and a start comment that says which
    # chat picked it up and how to reopen it.
    newdesc = identity.stamp_worked(c.get("desc") or "")
    if newdesc != (c.get("desc") or ""):
        trello.update_card(c["id"], desc=newdesc)
    rc = identity.resume_cmd()
    trello.comment_card(c["id"], TAG + "started this card." +
                        (" Continue here: " + rc if rc else ""))
    # Dashboard divider: the capture hook reads this exact line and opens a new
    # section for this card, so the dashboard groups the work by story instead
    # of lumping it all under the one /work-board prompt. Harmless plain text if
    # the dashboard isn't running.
    print("[[APM-STORY]] " + c["name"])
    print("=== NOW WORKING ===")
    print("card:", c["id"])
    print("title:", c["name"])
    if c.get("desc"):
        print("\n" + c["desc"])
    print("\nBreakdown:")
    for cl in trello.card_checklists(c["id"]):
        for it in cl.get("checkItems", []):
            box = "x" if it["state"] == "complete" else " "
            print("  [%s] %s   <item %s>" % (box, it["name"], it["id"]))
    _print_comments(c["id"])
    print("\nMoved to Doing. Do it IN SCOPE. Settle any warning you file before `done`. Tick each step with "
          "`py work.py step %s <item>`." % c["id"])


def parse_until(text):
    """--until value -> (Trello due ISO string, shown date). A day alone means 09:00 UTC that day; a time may follow
    (2026-12-21T11:16 or "2026-12-21 11:16"), read as UTC."""
    from datetime import datetime, timezone
    t = text.strip().replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            d = datetime.strptime(t, fmt)
            break
        except ValueError:
            d = None
    if d is None:
        raise SystemExit("--until needs a date like 2026-12-22 or 2026-12-21T11:16 (UTC), got %r" % text)
    if fmt == "%Y-%m-%d":
        d = d.replace(hour=9)
        shown = d.strftime("%d %b %Y")
    else:
        shown = d.strftime("%d %b %Y, %H:%M UTC")
    return d.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:00.000Z"), shown


def blocked_until_note(due):
    """For status: what a Blocked card's due date says -- still waiting, or the date has come (resume it)."""
    from datetime import datetime, timezone
    if not due:
        return ""
    when = datetime.strptime(due[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
    if when <= datetime.now(timezone.utc):
        return "  (date reached %s: resume it)" % when.strftime("%d %b %Y")
    return "  (waiting until %s)" % when.strftime("%d %b %Y")


def cmd_status():
    L = lists()
    for name in ("Suggestions", "To do", "Doing", "Done", "Blocked",
                 "Warnings"):
        lid = L.get(name)
        if not lid:          # lane not on this board yet — skip it
            continue
        cs = trello.cards_in_list(lid)
        print("%-11s %d" % (name + ":", len(cs)))
        for c in cs:
            note = blocked_until_note(c.get("due")) if name == "Blocked" else ""
            print("   -", c["name"] + note)


def main():
    a = sys.argv[1:]
    cmd = a[0] if a else "status"
    if cmd == "next":
        cmd_next()
    elif cmd == "step" and len(a) >= 3:
        trello.set_checkitem(a[1], a[2], True)
        print("step ticked.")
    elif cmd == "comment" and len(a) >= 3:
        trello.comment_card(a[1], TAG + a[2])
        print("comment added.")
    elif cmd == "done" and len(a) >= 2:
        cur = trello.get_card(a[1])
        waiting = open_warnings_on(cur)
        if waiting:
            print("Not done: this card has %d open warning(s). Act on each first (fix it, or ask the user and do "
                  "what they answer), then close it with `py work.py resolve <warning> \"<what you did>\"`:"
                  % len(waiting))
            for w in waiting:
                print("  -", w["id"], w["name"])
            sys.exit(1)
        trello.update_card(a[1], desc=identity.stamp_worked(cur.get("desc") or ""))
        note = (" " + a[2]) if len(a) >= 3 else ""
        trello.comment_card(a[1], TAG + "marked this Done." + note)
        trello.move_card(a[1], lists()["Done"])
        print("card -> Done.")
    elif cmd == "block" and len(a) >= 3:
        # --until <date>: the card waits for a date, not a decision (a safety period, N days of data). The date
        # becomes the card's due date, shown on its front; the title and description stay as they are (the title
        # is the plan-sync key and push_plan rewrites descriptions).
        until = None
        if "--until" in a:
            i = a.index("--until")
            if i + 1 >= len(a):
                raise SystemExit("--until needs a date")
            until = parse_until(a[i + 1])
            a = a[:i] + a[i + 2:]
        cur = trello.get_card(a[1])
        trello.update_card(a[1], desc=identity.stamp_worked(cur.get("desc") or ""))
        if until:
            trello.update_card(a[1], due=until[0])
            reason = "Blocked until %s: %s" % (until[1], a[2])
        else:
            reason = a[2]
        trello.comment_card(a[1], TAG + ("BLOCKED until %s: %s" % (until[1], a[2]) if until else "BLOCKED: " + reason))
        trello.move_card(a[1], lists()["Blocked"])
        rc = identity.resume_cmd()
        notify_teams("Chat %s is blocked on a card\n%s%s" %
                     (identity.label(), reason,
                      ("\nContinue: " + rc) if rc else ""))
        print("card -> Blocked + Teams alerted." + (" Due date set: %s." % until[1] if until else ""))
    elif cmd == "warn" and len(a) >= 3:
        # A non-blocking heads-up: a trade-off, assumption or risk worth seeing.
        # It becomes its own card in the Warnings lane (tagged with the work
        # card it came from and the chat that flagged it), and leaves a short
        # note on the work card. Work does NOT stop.
        src = trello.get_card(a[1])
        srcname = src.get("name") or a[1]
        wl = ensure_list("Warnings")
        # The card's id goes in too, so `done` finds the warnings still open on it.
        desc = identity.stamp_made("On card: " + srcname + "\nCard id: " + src["id"] + "\n\n" + a[2])
        w = trello.create_card(wl, "⚠ [%s] %s" % (srcname, a[2]), desc)
        trello.comment_card(a[1], TAG + "⚠️ filed a warning: " + a[2])
        print("warning %s filed in the Warnings lane. Settle it before `done`: fix it, or ask the user and do what "
              "they answer; then `py work.py resolve %s \"<what you did>\"`." % (w["id"], w["id"]))
    elif cmd == "suggest" and len(a) >= 2:
        why = a[2] if len(a) >= 3 else ""
        # stamp the current chat as maker so you know who to ask about the idea, and so `next` hands it out
        s = trello.create_card(lists()["Suggestions"], "\U0001f916 " + a[1],
                               identity.stamp_made(why))
        print("suggestion %s filed. Pick it up right after this card: `next` hands it to you first." % s["id"])
    elif cmd == "resolve" and len(a) >= 3:
        # A warning or suggestion acted on: fixed, or settled by the user's answer. A plan card has criteria to
        # meet, so it is closed with `done`.
        if any(cl.get("name") == "Breakdown" for cl in trello.card_checklists(a[1])):
            sys.exit("That is a plan card: close it with `done` once its criteria are met.")
        cur = trello.get_card(a[1])
        trello.update_card(a[1], desc=identity.stamp_worked(cur.get("desc") or ""))
        trello.comment_card(a[1], TAG + "resolved: " + a[2])
        trello.move_card(a[1], lists()["Done"])
        print("resolved -> Done.")
    elif cmd == "status":
        cmd_status()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

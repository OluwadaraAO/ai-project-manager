#!/usr/bin/env python3
"""Worker CLI - the commands the agent uses to work the Trello board.

This does NOT do the work itself; the agent does the work with its own tools,
in scope, and uses these commands to drive the board and obey the gates.

    py work.py next                     # take top To-do card -> Doing, show it
    py work.py step <card> <item>       # tick a Breakdown step complete
    py work.py comment <card> "<text>"  # add a note to the card
    py work.py done <card> ["<note>"]   # all criteria met -> Done
    py work.py block <card> "<reason>"  # stop at a gate -> Blocked + Teams ping
    py work.py warn <card> "<caveat>"   # non-blocking heads-up -> Warnings lane
    py work.py suggest "<title>" ["why"]# file an out-of-scope idea -> Suggestions
    py work.py status                   # board summary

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


def cmd_next():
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
    comments = trello.card_comments(c["id"], 8)
    if comments:
        print("\nComments (newest first) — READ THESE; one may answer a prior "
              "block or change what's wanted:")
        for a in comments:
            who = (a.get("memberCreator") or {}).get("fullName") or "someone"
            txt = ((a.get("data") or {}).get("text") or "").replace("\n", " ")
            when = (a.get("date") or "")[:16].replace("T", " ")
            print("  • [%s] %s: %s" % (when, who, txt))
    print("\nMoved to Doing. Do it IN SCOPE. Tick each step with "
          "`py work.py step %s <item>`." % c["id"])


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
            print("   -", c["name"])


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
        trello.update_card(a[1], desc=identity.stamp_worked(cur.get("desc") or ""))
        note = (" " + a[2]) if len(a) >= 3 else ""
        trello.comment_card(a[1], TAG + "marked this Done." + note)
        trello.move_card(a[1], lists()["Done"])
        print("card -> Done.")
    elif cmd == "block" and len(a) >= 3:
        cur = trello.get_card(a[1])
        trello.update_card(a[1], desc=identity.stamp_worked(cur.get("desc") or ""))
        trello.comment_card(a[1], TAG + "BLOCKED: " + a[2])
        trello.move_card(a[1], lists()["Blocked"])
        rc = identity.resume_cmd()
        notify_teams("Chat %s is blocked on a card\n%s%s" %
                     (identity.label(), a[2],
                      ("\nContinue: " + rc) if rc else ""))
        print("card -> Blocked + Teams alerted.")
    elif cmd == "warn" and len(a) >= 3:
        # A non-blocking heads-up: a trade-off, assumption or risk worth seeing.
        # It becomes its own card in the Warnings lane (tagged with the work
        # card it came from and the chat that flagged it), and leaves a short
        # note on the work card. Work does NOT stop.
        src = trello.get_card(a[1])
        srcname = src.get("name") or a[1]
        wl = ensure_list("Warnings")
        desc = identity.stamp_made("On card: " + srcname + "\n\n" + a[2])
        trello.create_card(wl, "⚠ [%s] %s" % (srcname, a[2]), desc)
        trello.comment_card(a[1], TAG + "⚠️ filed a warning: " + a[2])
        print("warning filed in the Warnings lane.")
    elif cmd == "suggest" and len(a) >= 2:
        why = a[2] if len(a) >= 3 else ""
        # stamp the current chat as maker so you know who to ask about the idea
        trello.create_card(lists()["Suggestions"], "\U0001f916 " + a[1],
                           identity.stamp_made(why))
        print("suggestion filed.")
    elif cmd == "status":
        cmd_status()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Minimal Trello REST client - standard library only, no pip installs.

Credentials come from env vars TRELLO_KEY / TRELLO_TOKEN, or a `secrets.env`
file sitting next to this script (KEY=VALUE lines). NEVER commit secrets.env.

    py trello.py test     # verify the credentials work
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = "https://api.trello.com/1"


def _load_secrets():
    f = HERE / "secrets.env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


_load_secrets()
KEY = os.environ.get("TRELLO_KEY", "")
TOKEN = os.environ.get("TRELLO_TOKEN", "")


def _auth():
    if not KEY or not TOKEN:
        sys.exit("Missing TRELLO_KEY / TRELLO_TOKEN - set them in "
                 + str(HERE / "secrets.env"))
    return {"key": KEY, "token": TOKEN}


def call(method, path, **params):
    p = dict(_auth())
    p.update({k: v for k, v in params.items() if v is not None})
    url = API + path + "?" + urllib.parse.urlencode(p, doseq=True)
    req = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "ignore")[:300]
        for secret in (TOKEN, KEY):          # never print credentials
            if secret:
                msg = msg.replace(secret, "***")
        sys.exit("Trello %s %s -> HTTP %s: %s" % (method, path, e.code, msg))
    except urllib.error.URLError as e:
        sys.exit("Could not reach Trello (%s). Network blocked, or offline?"
                 % e.reason)
    return json.loads(body) if body.strip() else {}


# --- high-level helpers -----------------------------------------------------
def me():
    return call("GET", "/members/me")


def create_board(name, org=None):
    # org = workspace (organization) id/shortName; None -> personal boards
    return call("POST", "/boards", name=name, defaultLists="false",
                idOrganization=org)


def organizations():
    return call("GET", "/members/me/organizations",
                fields="id,name,displayName")


def board_lists(bid):
    return call("GET", "/boards/%s/lists" % bid)


def create_list(bid, name, pos):
    return call("POST", "/lists", name=name, idBoard=bid, pos=pos)


def board_labels(bid):
    return call("GET", "/boards/%s/labels" % bid, limit=1000)


def create_label(bid, name, color):
    return call("POST", "/labels", name=name, color=color, idBoard=bid)


def create_card(idList, name, desc, idLabels=None, pos="bottom"):
    return call("POST", "/cards", idList=idList, name=name, desc=desc,
                idLabels=",".join(idLabels) if idLabels else None, pos=pos)


def create_checklist(idCard, name):
    return call("POST", "/checklists", idCard=idCard, name=name)


def add_checkitem(idChecklist, name):
    return call("POST", "/checklists/%s/checkItems" % idChecklist,
                name=name, checked="false")


def list_cards(bid):
    return call("GET", "/boards/%s/cards" % bid, fields="id,name")


def delete_card(cid):
    return call("DELETE", "/cards/%s" % cid)


# --- worker operations ------------------------------------------------------
def cards_in_list(list_id):
    return call("GET", "/lists/%s/cards" % list_id,
                fields="id,name,desc,idLabels,due")


def get_card(card_id, fields="id,name,desc,idLabels"):
    return call("GET", "/cards/%s" % card_id, fields=fields)


def card_checklists(card_id):
    return call("GET", "/cards/%s/checklists" % card_id)


def move_card(card_id, list_id):
    return call("PUT", "/cards/%s" % card_id, idList=list_id)


def update_card(card_id, **fields):
    # patch card fields, e.g. desc="...". Never moves the card unless idList given.
    return call("PUT", "/cards/%s" % card_id, **fields)


def add_label(card_id, label_id):
    return call("POST", "/cards/%s/idLabels" % card_id, value=label_id)


def set_checkitem(card_id, item_id, complete=True):
    return call("PUT", "/cards/%s/checkItem/%s" % (card_id, item_id),
                state="complete" if complete else "incomplete")


def comment_card(card_id, text):
    return call("POST", "/cards/%s/actions/comments" % card_id, text=text)


def card_comments(card_id, limit=10):
    # newest first
    return call("GET", "/cards/%s/actions" % card_id,
                filter="commentCard", limit=limit)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        m = me()
        print("OK - authenticated as:",
              m.get("fullName") or m.get("username") or "(unknown)")
    elif len(sys.argv) > 1 and sys.argv[1] == "workspaces":
        for o in organizations():
            print(o.get("id"), "|", o.get("displayName") or o.get("name"))
    else:
        print("usage: py trello.py test | workspaces")

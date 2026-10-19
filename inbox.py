# -*- coding: utf-8 -*-
"""The inbox: what the mail scan found (inbox.json), how a new scan merges into it, and views over it.

Public: load_inbox, save_inbox, merge_inbox, resolve_windows, inbox_visible, inbox_counts, inbox_summary,
assessment_deadlines, KIND_LABEL (and INBOX_FILE). Items are keyed by message key; a rescan keeps each item's id
and status.
"""

import datetime as dt
import os

from store import APP_DIR, load_json, save_json
from textutil import plural
from timeutil import fmt_when, now, to_date
from tracker import same_company

__all__ = ["INBOX_FILE", "KIND_LABEL", "load_inbox", "save_inbox", "merge_inbox", "resolve_windows",
           "inbox_visible", "inbox_counts", "inbox_summary", "assessment_deadlines", "event_deadlines"]


INBOX_FILE = os.path.join(APP_DIR, "inbox.json")


KIND_LABEL = {"offer": "OFFER", "interview": "INTVW", "oa": "OA", "oa_done": "OA ✓", "oa_expired": "EXPIRED",
              "important": "NOTE", "rejection": "REJ", "applied": "APPLD", "event": "EVENT"}


def load_inbox():
    d = load_json(INBOX_FILE, {}) or {}
    d.setdefault("items", [])
    d.setdefault("updated", "")
    d.setdefault("accounts", [])
    d.setdefault("errors", {})
    return d


def save_inbox(d):
    save_json(INBOX_FILE, d)


def _inbox_group(i):
    k, st = i.get("kind"), i.get("status")
    if k == "offer":
        return 0
    if k == "interview":
        return 1
    if k == "event":
        return 2
    if k == "oa":
        return 5 if st == "done" else (3 if i.get("due") else 4)
    if k == "important":
        return 6
    if k == "rejection":
        return 7
    return 8


def inbox_visible(inbox, days=30, include_hidden=False):
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    items = [i for i in inbox["items"]
             if i.get("date", "") >= cutoff and i.get("kind") != "applied"
             and (include_hidden or i.get("status") != "hidden")]
    items.sort(key=lambda i: i.get("date", ""), reverse=True)
    items.sort(key=lambda i: (_inbox_group(i), i.get("due") or "9999-99-99" if _inbox_group(i) == 2 else ""))
    return items


def inbox_counts(inbox, days=30):
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    c = {"offer": 0, "interview": 0, "oa_open": 0, "oa_done": 0, "important": 0, "rejection": 0, "applied": 0,
         "event": 0}
    for i in inbox["items"]:
        if i.get("date", "") < cutoff or i.get("status") == "hidden":
            continue
        k = i.get("kind")
        if k == "oa":
            c["oa_done" if i.get("status") == "done" else "oa_open"] += 1
        elif k in c:
            c[k] += 1
    return c


def inbox_summary(inbox):
    c = inbox_counts(inbox)
    parts = []
    if c["offer"]:
        parts.append(plural(c["offer"], "offer"))
    parts.append("%d OA open" % c["oa_open"])
    parts.append(plural(c["interview"], "interview"))
    if c["event"]:
        parts.append("%d event%s" % (c["event"], "" if c["event"] == 1 else "s"))
    parts.append(plural(c["rejection"], "rejection"))
    if c["important"]:
        parts.append("%d flagged" % c["important"])
    if c["applied"]:
        parts.append("%d applied" % c["applied"])
    return " · ".join(parts) + " (30d)"


def _when(i):
    """When a mail was sent: its full send time when the scan kept it, else its day."""
    return i.get("sent") or i.get("date", "")


def _sent_dt(i):
    try:
        d = dt.datetime.fromisoformat((i.get("sent") or "").replace("Z", "+00:00"))
        return d if d.tzinfo else d.astimezone()
    except ValueError:
        try:
            return dt.datetime.combine(to_date(i.get("date", "")), dt.time(12, 0)).astimezone()
        except (TypeError, ValueError):
            return None


def _window_end(start, n, unit):
    unit = (unit or "day").lower()
    if unit.startswith(("business", "working")):
        d = start
        while n > 0:
            d += dt.timedelta(days=1)
            if d.weekday() < 5:
                n -= 1
        return d
    if unit.startswith(("hour", "hr")):
        return start + dt.timedelta(hours=n)
    if unit.startswith("week"):
        return start + dt.timedelta(days=7 * n)
    return start + dt.timedelta(days=n)


def resolve_windows(items):
    """Recount the deadlines a mail gave as a window from the application ("complete it within 7 days from the
    time of application"): from the first mail from that company in the month before it, which is the
    application's confirmation or the invite that came with it. A reminder that repeats the rule then lands
    on the same deadline as the invite instead of a later one. Changes the items in place."""
    for i in items:
        window = i.get("due_window")
        if i.get("due_from") != "application" or not window:
            continue
        mine = _sent_dt(i)
        if mine is None:
            continue
        earlier = [j for j in items if j is not i and same_company(j.get("company") or "", i.get("company") or "")
                   and _sent_dt(j) is not None and dt.timedelta(0) <= mine - _sent_dt(j) <= dt.timedelta(days=30)]
        if not earlier:
            continue
        start = min(_sent_dt(j) for j in earlier)
        due = _window_end(start, int(window[0]), window[1]).astimezone().strftime("%Y-%m-%d %H:%M")
        if due != i.get("due"):
            i["due"] = due
            kept = [p for p in (i.get("detail") or "").split(" · ") if p and not p.startswith("closes ")]
            i["detail"] = " · ".join(kept + ["closes " + fmt_when(due)])


def _same_assessment(a, b):
    """Are these two open assessments at one company the same one, seen twice?

    A different platform is a different assessment (a firm may send a dataset test on one platform and then
    a reasoning test on another). Otherwise they are one when the later mail is a reminder (a reminder points
    at the assessment it reminds of, whatever date it states; it can only be one sent before it, so a reminder
    never swallows an assessment that arrives after it or one sent the same moment), when both name the same
    closing day, or, with no day to go on, when the mails arrive within a few days of each other (the invite
    and the platform's own mail).
    """
    pa, pb = a.get("platform") or "", b.get("platform") or ""
    if pa and pb and pa != pb:
        return False
    later = a if _when(a) > _when(b) else b if _when(b) > _when(a) else None
    if later is not None and "reminder" in (later.get("title") or "").lower():
        return abs((to_date(a["date"]) - to_date(b["date"])).days) <= 14
    da, db = (a.get("due") or "")[:10], (b.get("due") or "")[:10]
    if da and db:
        return da == db
    return abs((to_date(a["date"]) - to_date(b["date"])).days) <= 3


def merge_inbox(inbox, found, accounts, errors, scanned_ok=()):
    # items seeded by hand for an account are superseded by the first successful scan of that account
    old = [i for i in inbox["items"]
           if not (i.get("source") == "seed" and i.get("account") in scanned_ok)]
    by_key = {i["key"]: i for i in old if i.get("key")}
    for f in found:
        old = by_key.get(f["key"])
        if old:
            f["id"] = old["id"]
            # A message read again keeps what was done to its row (marked done, hidden), unless it now reads
            # as another kind of event, an "interview" that was a confirmation: then only hidden carries over.
            if old.get("kind") == f["kind"] or old.get("status") == "hidden":
                f["status"] = old.get("status", f["status"])
        by_key[f["key"]] = f
    items = list(by_key.values())
    resolve_windows(items)
    # An OA is done once the platform confirmed a submission for that company, after the invite. The invite
    # and the confirmation seldom spell the company the same way ("Initechcapital" / "Initech Capital",
    # "Globex Trading" / "Globex"), so this asks the tracker's matcher rather than comparing strings, which left
    # finished assessments open forever. An invite sent after the confirmation is a new assessment and stays
    # open.
    for kind, status, note in (("oa_done", "done", ""), ("oa_expired", "done", "expired")):
        closers = [i for i in items if i.get("kind") == kind and i.get("company")]
        for i in items:
            if i.get("kind") != "oa" or i.get("status") != "open":
                continue
            mine = i.get("company") or ""
            if mine and any(same_company(mine, c["company"]) and _when(i) <= _when(c) for c in closers):
                i["status"] = status
                if note and note not in (i.get("detail") or ""):
                    i["detail"] = " · ".join(p for p in (i.get("detail"), note) if p)
    for i in items:
        if i.get("kind") == "oa_expired" and i.get("status") == "open":
            i["status"] = "hidden"            # it has done its job: the assessment it ended now says so
    # Collapse duplicate open OAs for one company: the invite and the platform mail arrive within a few
    # days of each other, and a reminder about the same assessment arrives whenever the platform feels like
    # it. One row stays, the latest mail's, with its deadline (newer information about the same assessment),
    # or an earlier mail's when the latest states none.
    items.sort(key=lambda i: (_when(i), 1 if i.get("due") else 0, 1 if i.get("platform") else 0))
    keep = []
    open_oas = []
    for i in reversed(items):
        if i.get("kind") == "oa" and i.get("status") != "hidden":
            prev = next((p for p in open_oas if same_company(p.get("company") or "", i.get("company") or "")
                         and _same_assessment(p, i)), None)
            if prev is not None:
                if not prev.get("due") and i.get("due"):
                    prev["due"], prev["detail"], prev["mins"] = i["due"], i["detail"], i.get("mins")
                if not prev.get("platform") and i.get("platform"):
                    prev["platform"] = i["platform"]
                if i.get("status") == "done":
                    prev["status"] = "done"
                continue
            open_oas.append(i)
        keep.append(i)
    cutoff = (dt.date.today() - dt.timedelta(days=90)).isoformat()
    keep = [i for i in keep if i.get("date", "") >= cutoff]
    keep.sort(key=lambda i: i.get("date", ""), reverse=True)
    inbox["items"] = keep
    inbox["updated"] = now().strftime("%Y-%m-%d %H:%M")
    inbox["accounts"] = list(accounts)
    inbox["errors"] = dict(errors)


def event_deadlines(inbox):
    """Invitations that have not happened yet, as deadline rows, so the deadlines slice never needs to know
    the inbox layout. Same shape as assessment_deadlines."""
    out = []
    today = dt.date.today().isoformat()
    for i in inbox["items"]:
        if i.get("kind") != "event" or i.get("status") == "hidden":
            continue
        at = i.get("due", "")
        if not at or at[:10] < today:
            continue
        out.append({"id": i["id"], "name": i.get("title") or "Event", "at": at, "note": i.get("detail", ""),
                    "done": i.get("status") == "done", "source": "inbox", "date": i.get("date", "")})
    return out


def assessment_deadlines(inbox):
    """Open assessments (and ones finished in the last week) as deadline rows, so the deadlines slice never needs
    to know the inbox layout: [{"id", "name", "at", "note", "done", "source": "inbox", "date"}]."""
    out = []
    recent = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    for i in inbox["items"]:
        if i.get("kind") != "oa" or i.get("status") == "hidden":
            continue
        done = i.get("status") == "done"
        if done and i.get("date", "") < recent:
            continue
        name = "%s %s" % (i.get("company") or "?", i.get("platform") or "OA")
        out.append({"id": i["id"], "name": name, "at": i.get("due", ""), "note": i.get("detail", ""),
                    "done": done, "source": "inbox", "date": i.get("date", "")})
    return out

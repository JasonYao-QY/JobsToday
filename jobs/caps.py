# -*- coding: utf-8 -*-
"""Application caps: how many applications a company accepts from one candidate, and until when.

Two kinds, both kept in the exclusion seed file (personal data, in the data folder):

  periodic    {"companies": ["ByteDance", "TikTok"], "limit": 2, "period_start": "2026-01-01",
               "period_end": "2026-12-31", "note": "...", "assumed": false}
              Companies listed together share one pool. Instead of a fixed period a cap can be a rolling
              window ("rolling_days": 30: no more than `limit` in any 30 days). "known_used" (with
              "known_as_of") is a floor for when the company says the cap is reached but the tracker holds
              fewer records, e.g. an application refused at the form never sent a confirmation.
              "assumed": true marks a window nobody published; the tab says so.
  permanent   {"company": "...", "why": "..."}: a company-wide rule he can never meet, mostly a US-citizenship
              requirement at government, military or defense-related firms. Treated as red.

Pure. A cap, the applications (company, date applied) and today's date in; a small dict out. Today is a
parameter everywhere, so a test can ask what the tab will say on 2027-01-01.

Public: parse, periodic_state, states, permanent_for
"""

import datetime

__all__ = ["parse", "periodic_state", "states", "permanent_for"]


def _date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def parse(data):
    """The seed file's "caps" and "permanent" lists -> (periodic, permanent), malformed entries dropped."""
    data = data if isinstance(data, dict) else {}
    periodic, permanent = [], []
    for c in data.get("caps") or []:
        if not isinstance(c, dict):
            continue
        companies = [x.strip() for x in c.get("companies") or [] if isinstance(x, str) and x.strip()]
        try:
            limit = int(c.get("limit"))
        except (TypeError, ValueError):
            continue
        rolling = c.get("rolling_days")
        start, end = _date(c.get("period_start")), _date(c.get("period_end"))
        if not companies or limit < 1 or not (rolling or (start and end)):
            continue
        periodic.append({
            "companies": companies, "limit": limit, "period_start": start, "period_end": end,
            "rolling_days": int(rolling) if rolling else None, "note": str(c.get("note") or ""),
            "assumed": bool(c.get("assumed")), "known_used": int(c.get("known_used") or 0),
            "known_as_of": _date(c.get("known_as_of"))})
    for p in data.get("permanent") or []:
        if isinstance(p, dict) and isinstance(p.get("company"), str) and p["company"].strip():
            permanent.append({"company": p["company"].strip(), "why": str(p.get("why") or "")})
    return periodic, permanent


def _name(cap):
    return " + ".join(cap["companies"])


def periodic_state(cap, applications, today, same_company):
    """What one periodic cap says today.

    applications  [(company, "YYYY-MM-DD" applied)] from the tracker, every status: a rejected application
                  still used its slot
    same_company  the tracker's tolerant matcher ("TikTok" is one of the pool's names however it is spelled)
    -> {"name", "companies", "used", "limit", "hidden", "until", "reopens", "text", "assumed", "note",
        "active"}
       hidden   at the limit inside the period: no posting from the pool is offered
       until    the last day it is still full (the period's end, or the day before the oldest counted
                application ages out of a rolling window), "YYYY-MM-DD"; None when not at the limit
       reopens  the day after `until`, when postings from the pool come back
       active   the period covers today (a fixed period that has ended, or not begun, counts nothing)
    """
    mine = []
    for company, day in applications:
        d = _date(day)
        if d and any(same_company(company, c) for c in cap["companies"]):
            mine.append(d)
    if cap["rolling_days"]:
        start = today - datetime.timedelta(days=cap["rolling_days"] - 1)
        counted = sorted(d for d in mine if start <= d <= today)
        active = True
        used = len(counted)
        reopens = None
        if used >= cap["limit"]:
            # The pool opens again when the oldest application that keeps it full ages out of the window.
            oldest = counted[used - cap["limit"]]
            reopens = oldest + datetime.timedelta(days=cap["rolling_days"])
        window = "in any %d days" % cap["rolling_days"]
    else:
        start, end = cap["period_start"], cap["period_end"]
        active = start <= today <= end
        used = len([d for d in mine if start <= d <= end]) if active else 0
        if active and cap["known_used"] and (cap["known_as_of"] is None or cap["known_as_of"] <= today):
            used = max(used, cap["known_used"])
        reopens = end + datetime.timedelta(days=1) if active and used >= cap["limit"] else None
        window = "%s to %s" % (start.isoformat(), end.isoformat())
    until = reopens - datetime.timedelta(days=1) if reopens else None
    hidden = active and used >= cap["limit"]
    if hidden:
        text = "cap %d/%d until %s" % (used, cap["limit"], until.isoformat())
    elif active:
        text = "%d of %d used (%s)" % (used, cap["limit"], window)
    else:
        text = "no cap in force today (%s)" % window
    if cap["assumed"]:
        text += ", window assumed"
    return {"name": _name(cap), "companies": list(cap["companies"]), "used": used, "limit": cap["limit"],
            "hidden": hidden, "until": until.isoformat() if until else None,
            "reopens": reopens.isoformat() if reopens else None, "text": text,
            "assumed": cap["assumed"], "note": cap["note"], "active": active}


def states(periodic, applications, today, same_company):
    """periodic_state for every cap, in file order."""
    return [periodic_state(c, applications, today, same_company) for c in periodic]


def permanent_for(company, permanent, same_company):
    """The permanent entry that covers `company`, or None."""
    return next((p for p in permanent if same_company(p["company"], company)), None)

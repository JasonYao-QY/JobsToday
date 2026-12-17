#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Today — a one-day scheduler as a native macOS window.

This is the frontend: pywebview / WKWebView around web/, with the Api class below as the only bridge
between the page and the backend. The page is loaded from memory, so there is no web server and no
localhost port.

The backend is the feature modules — plans, daily, deadlines, inbox, mail, tracker, report, jobs — over
leaves (store, timeutil, textutil, env). Nothing in here reaches past their public functions, and
they know nothing about the window.

  ~/.config/today/venv/bin/python ~/.config/today/today_gui.py      (or open ~/Applications/Today.app)

TODAY_HOME=/some/dir points it at another data folder; the tests use it. TODAY_DEBUG=1 enables the
web inspector (right-click → Inspect Element).
"""

import contextlib
import datetime as dt
import fcntl
import functools
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from store import APP_DIR, new_id  # noqa: E402
from timeutil import (  # noqa: E402
    add_minutes,
    fmt_minutes,
    fmt_time,
    fmt_when,
    human_date,
    parse_time,
    parse_when,
    short_date,
    split_time_prefix,
    to_date,
    today_str,
    until,
)
from plans import add_item, carry_candidates, carry_over, load_plan, PLANS_DIR, save_plan, sorted_items  # noqa: E402
from daily import DAILY_FILE, daily_set, daily_state, guess_target, load_daily, save_daily  # noqa: E402
from deadlines import all_deadlines, deadline_when, DEADLINES_FILE, load_deadlines, save_deadlines  # noqa: E402
from inbox import inbox_counts, INBOX_FILE, inbox_summary, inbox_visible, KIND_LABEL, load_inbox, save_inbox  # noqa: E402
from mail import (  # noqa: E402
    add_account,
    CONFIG_FILE,
    has_password,
    load_config,
    LoginFailed,
    remove_account,
    save_config,
    scan_all,
)
from background import BackgroundTask  # noqa: E402
from env import account_hints, browser as browser_setting  # noqa: E402
from report import report_applied  # noqa: E402
import tracker as TR  # noqa: E402  (application tracker: applications.json)
import confirm  # noqa: E402  (which email backs each application, and finding it for the ones none does)
from jobs import batch as JOBS  # noqa: E402  (the Jobs tab; the only door into jobs/)

LOG_DIR = os.path.join(APP_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "gui.log")
WEB_DIR = os.path.join(HERE, "web")
ICON_FILE = os.path.join(HERE, "icon.png")
LOCK_FILE = os.path.join(APP_DIR, ".gui.lock")
RAISE_FILE = os.path.join(APP_DIR, ".gui.raise")

DUR_RE = re.compile(r"^(?:(\d+(?:\.\d+)?)h)?(?:(\d+)m(?:in)?)?$", re.I)


# ----------------------------------------------------------------------------
# log: ~/.config/today/logs/gui.log (and the terminal, when started from one). Never logs passwords.
# ----------------------------------------------------------------------------

_log_lock = threading.Lock()


def log(msg):
    line = "%s  %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    with _log_lock:
        try:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()
        except Exception:
            pass
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def rotate_log():
    try:
        if os.path.getsize(LOG_FILE) > 1000000:
            os.replace(LOG_FILE, LOG_FILE + ".1")
    except OSError:
        pass


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------

def safe(fn):
    """Every API call returns JSON; a Python error comes back as {"error": "..."} instead of a dead promise."""
    @functools.wraps(fn)
    def wrap(*a, **k):
        try:
            out = fn(*a, **k)
            return {"ok": True} if out is None else out
        except UserError as e:
            if fn.__name__ not in ("version",):
                log("%s: %s" % (fn.__name__, e))
            return {"error": str(e)}
        except Exception as e:  # keep the window alive; log for debugging (never the arguments: may hold a password)
            log("ERROR in %s: %s\n%s" % (fn.__name__, e, traceback.format_exc()))
            return {"error": "%s: %s" % (e.__class__.__name__, e)}
    return wrap


class UserError(Exception):
    pass


def _work_auth(ask, otherwise):
    """ask(), or `otherwise` when it fails. Who is on the do-not-apply list is worked out in jobs/ and
    needs its database. The Applications tab and a mail scan only add that answer to what they show, so
    neither stops working because it could not be had; the Jobs tab is where the failure is reported."""
    try:
        return ask()
    except Exception as e:
        log("ERROR in %s: %s\n%s" % (getattr(ask, "__name__", "the do-not-apply list"), e, traceback.format_exc()))
        return otherwise


def parse_duration(tok):
    """'75m', '90min', '1h', '1.5h', '1h30m' -> minutes, else None."""
    m = DUR_RE.match(tok or "")
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(round(float(m.group(1) or 0) * 60)) + int(m.group(2) or 0) or None


def to_mins(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return int(v) if v > 0 else None
    s = str(v).strip().replace(" ", "")
    if s.isdigit():
        return int(s) or None
    m = parse_duration(s)
    if m is None:
        raise UserError("duration not understood: %r (try 45, 45m, 1h, 1h30m)" % v)
    return m


def check_date(date_str):
    try:
        to_date(date_str)
    except (TypeError, ValueError):
        raise UserError("bad date %r" % date_str)
    return date_str


def load_page():
    """web/index.html with web/app.css and web/app.js inlined, as one string for pywebview to load from memory
    (so there is no web server and no port). The separate files are for editing, and for opening index.html
    straight from disk while developing."""
    def read(name):
        with open(os.path.join(WEB_DIR, name), "r", encoding="utf-8") as f:
            return f.read()
    html, css, js = read("index.html"), read("app.css"), read("app.js")
    if "</script" in js.lower() or "</style" in css.lower():
        raise ValueError("app.js / app.css must not contain a closing </script> or </style> tag")
    link, script = '<link rel="stylesheet" href="app.css">', '<script src="app.js"></script>'
    if html.count(link) != 1 or html.count(script) != 1:
        raise ValueError("web/index.html must reference app.css and app.js exactly once")
    return html.replace(link, "<style>\n" + css + "</style>").replace(script, "<script>\n" + js + "</script>")


def rel_label(date_str):
    d = to_date(date_str)
    off = (d - dt.date.today()).days
    return {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(off, "")


def dark_mode():
    try:
        r = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True, timeout=3)
        return "dark" in r.stdout.lower()
    except (OSError, subprocess.TimeoutExpired):
        return False


def open_cmd(url, browser="", platform=sys.platform):
    """The argv that opens `url`. Naming a browser only works on macOS, where `open -a` takes an
    application name; elsewhere xdg-open has no equivalent and the setting is ignored rather than
    turned into a broken command."""
    if platform != "darwin":
        return ["xdg-open", url]
    browser = (browser or "").strip()
    return ["open", "-a", browser, url] if browser else ["open", url]


# ----------------------------------------------------------------------------
# the API the page calls (window.pywebview.api.<name>)
# ----------------------------------------------------------------------------

class Api(object):
    def __init__(self):
        self._window = None          # underscore: pywebview must not expose or serialize it
        self._scan = BackgroundTask("scan", self._push, "onScan",
                                    on_error=lambda e, tb: log("scan: CRASHED: %s\n%s" % (e, tb)))
        # One task for the Jobs tab: preparing a batch (fetches the feed) and verifying one row (fetches a
        # page) never run at the same time.
        self._jobs = BackgroundTask("jobs", self._push, "onJobs",
                                    on_error=lambda e, tb: log("jobs: CRASHED: %s\n%s" % (e, tb)))
        # One write to the Jobs tab at a time (see _jobs_call).
        self._jobs_write = threading.Lock()
        # True while the jobs task is a Prepare: the tab marks rows the verifier has not answered for yet as
        # still being read, instead of "unclear".
        self._jobs_preparing = False

    def _push(self, fn, payload):
        if fn == "onScan":
            log("scan: %s" % (payload.get("progress") or json.dumps(payload)))
        elif fn == "onJobs":
            log("jobs: %s" % (payload.get("progress") or json.dumps(
                {k: v for k, v in payload.items() if k not in ("verdict", "letter")})))
        w = self._window
        if w is not None:
            try:
                w.evaluate_js("window.%s && window.%s(%s)" % (fn, fn, json.dumps(payload)))
            except Exception:
                pass

    # ---- reading ----------------------------------------------------------

    @safe
    def version(self):
        """Cheap change signature: the page polls this and reloads when anything edits a file."""
        parts = [today_str()]
        for p in (DAILY_FILE, DEADLINES_FILE, INBOX_FILE, CONFIG_FILE, TR.path(APP_DIR)) + JOBS.WATCH_PATHS:
            try:
                parts.append("%.3f" % os.stat(p).st_mtime)
            except OSError:
                parts.append("-")
        try:
            for n in sorted(os.listdir(PLANS_DIR)):
                if n.endswith(".json"):
                    parts.append("%s:%.3f" % (n, os.stat(os.path.join(PLANS_DIR, n)).st_mtime))
        except OSError:
            pass
        return {"v": "|".join(parts), "scanning": self._scan.running, "jobs_running": self._jobs.running}

    @safe
    def state(self, date=None, show_hidden=False):
        today = today_str()
        date = check_date(date or today)

        plan = load_plan(date)
        items = []
        for i in sorted_items(plan["items"]):
            mins = i.get("mins")
            items.append({
                "id": i["id"], "title": i.get("title", ""), "time": i.get("time") or "",
                "time_fmt": fmt_time(i.get("time") or ""),
                "end_fmt": fmt_time(add_minutes(i["time"], mins)) if i.get("time") and mins else "",
                "mins": mins, "mins_fmt": fmt_minutes(mins) if mins else "",
                "note": i.get("note") or "", "urgent": bool(i.get("urgent")), "done": bool(i.get("done")),
            })

        carry = {"n": 0}
        if date >= today:
            cand, src = carry_candidates(date)
            have = {i["title"].strip().lower() for i in plan["items"]}
            n = len([c for c in cand if c["title"].strip().lower() not in have])
            if n and src:
                carry = {"n": n, "from": src, "from_fmt": short_date(src)}

        d = load_daily()
        daily = []
        for it in d["items"]:
            dn, cnt = daily_state(d, it, date)
            daily.append({"id": it["id"], "title": it["title"], "target": it.get("target"), "count": cnt, "done": dn})

        inbox = load_inbox()
        deadlines = []
        for x in all_deadlines(load_deadlines(), inbox):
            x = dict(x)
            x["when_fmt"] = deadline_when(x)
            deadlines.append(x)

        rows = []
        for i in inbox_visible(inbox, days=30, include_hidden=bool(show_hidden)):
            kind, st = i.get("kind"), i.get("status")
            due_open = bool(i.get("due")) and st == "open"
            txt, sev = until(i["due"]) if due_open else ("", "none")
            rows.append({
                "id": i["id"], "kind": kind, "status": st, "company": i.get("company") or "",
                "title": i.get("title") or "", "detail": i.get("detail") or "", "platform": i.get("platform") or "",
                "label": "OA ✓" if kind == "oa" and st == "done" else KIND_LABEL.get(kind, "?"),
                "date_fmt": short_date(i.get("date", "")), "account": i.get("account", ""),
                "due_fmt": fmt_when(i["due"]) if due_open else "", "until": txt, "sev": sev,
                "link": i.get("link") or "",
            })

        cfg = load_config()
        tr = self._tracker()
        return {
            "apps_totals": TR.totals(tr), "apps_history": bool(tr["history"]),
            "date": date, "today": today, "is_today": date == today, "is_past": date < today,
            "human": human_date(date), "rel": rel_label(date),
            "items": items, "carry": carry, "daily": daily, "deadlines": deadlines,
            "inbox": rows, "counts": inbox_counts(inbox), "summary": inbox_summary(inbox),
            "inbox_updated": inbox.get("updated", ""), "inbox_errors": inbox.get("errors") or {},
            "accounts": cfg.get("accounts") or [], "scanning": self._scan.running,
            "jobs_unreported": JOBS.unreported_count(),
            "version": self.version()["v"],
        }

    # ---- plan -------------------------------------------------------------

    def _plan_item(self, plan, item_id):
        for i in plan["items"]:
            if i["id"] == item_id:
                return i
        raise UserError("that item no longer exists (edited elsewhere?)")

    @safe
    def plan_add(self, date, text, note="", urgent=False):
        """Quick add: '6:10pm Norvia OA 75m' -> time 18:10, title 'Norvia OA', 75 min."""
        tokens = (text or "").split()
        hhmm, rest = split_time_prefix(tokens)
        mins = None
        if len(rest) > 1:
            m = parse_duration(rest[-1])
            if m:
                mins, rest = m, rest[:-1]
        title = " ".join(rest).strip()
        if not title:
            raise UserError("type a title, optionally starting with a time: 6:10pm Norvia OA 75m")
        plan = load_plan(check_date(date))
        it = add_item(plan, title, hhmm, note, mins, urgent)
        save_plan(plan)
        return {"id": it["id"]}

    @safe
    def plan_update(self, date, item_id, fields):
        plan = load_plan(check_date(date))
        it = self._plan_item(plan, item_id)
        f = fields or {}
        if "title" in f:
            t = (f["title"] or "").strip()
            if not t:
                raise UserError("title can't be empty")
            it["title"] = t
        if "time" in f:
            s = (f["time"] or "").strip()
            if s:
                hhmm = parse_time(s)
                if not hhmm:
                    raise UserError("time not understood: %r (try 6:10pm, 18:10, 6pm)" % s)
                it["time"] = hhmm
            else:
                it["time"] = ""
        if "mins" in f:
            it["mins"] = to_mins(f["mins"])
        if "note" in f:
            it["note"] = (f["note"] or "").strip()
        if "urgent" in f:
            it["urgent"] = bool(f["urgent"])
        if "done" in f:
            it["done"] = bool(f["done"])
        save_plan(plan)

    @safe
    def plan_shift(self, date, item_id, delta):
        plan = load_plan(check_date(date))
        it = self._plan_item(plan, item_id)
        if not it.get("time"):
            raise UserError("give it a time first")
        it["time"] = add_minutes(it["time"], int(delta))
        save_plan(plan)

    @safe
    def plan_remove(self, date, item_id):
        plan = load_plan(check_date(date))
        plan["items"] = [i for i in plan["items"] if i["id"] != item_id]
        save_plan(plan)

    @safe
    def plan_move(self, date, item_id, target):
        """Move an item to another day (e.g. 'tomorrow')."""
        check_date(target)
        if target == date:
            return
        src = load_plan(check_date(date))
        it = self._plan_item(src, item_id)
        dst = load_plan(target)
        n = add_item(dst, it["title"], it.get("time", ""), it.get("note", ""), it.get("mins"), it.get("urgent"))
        save_plan(dst)
        src["items"] = [i for i in src["items"] if i["id"] != item_id]
        save_plan(src)
        return {"id": n["id"]}

    @safe
    def plan_carry(self, date):
        plan = load_plan(check_date(date))
        n, src = carry_over(plan)
        save_plan(plan)
        return {"n": n, "from": src or ""}

    # ---- daily ------------------------------------------------------------

    def _daily_item(self, d, item_id):
        for it in d["items"]:
            if it["id"] == item_id:
                return it
        raise UserError("that daily task no longer exists")

    @safe
    def daily_add(self, title, target=None):
        title = (title or "").strip()
        if not title:
            raise UserError("type a daily task")
        d = load_daily()
        tgt = int(target) if target not in (None, "") else guess_target(title)
        d["items"].append({"id": new_id(), "title": title, "target": tgt})
        save_daily(d)

    @safe
    def daily_toggle(self, item_id, date):
        d = load_daily()
        it = self._daily_item(d, item_id)
        dn, _ = daily_state(d, it, check_date(date))
        daily_set(d, it, date, done=not dn)
        save_daily(d)

    @safe
    def daily_inc(self, item_id, date, k=1):
        d = load_daily()
        it = self._daily_item(d, item_id)
        _, cnt = daily_state(d, it, check_date(date))
        daily_set(d, it, date, count=cnt + int(k))
        save_daily(d)

    @safe
    def daily_edit(self, item_id, title, target=None):
        d = load_daily()
        it = self._daily_item(d, item_id)
        t = (title or "").strip()
        if t:
            it["title"] = t
        # target: a number >= 2 makes it a counter (0/20); empty means a plain checkbox
        it["target"] = int(target) if target not in (None, "", 0, "0") and int(target) >= 2 else None
        save_daily(d)

    @safe
    def daily_remove(self, item_id):
        d = load_daily()
        d["items"] = [i for i in d["items"] if i["id"] != item_id]
        save_daily(d)

    # ---- deadlines --------------------------------------------------------

    @safe
    def deadline_add(self, name, when="", note=""):
        name = (name or "").strip()
        if not name:
            raise UserError("give the deadline a name")
        at = ""
        if (when or "").strip():
            at = parse_when(when)
            if not at:
                raise UserError("time not understood: %r (try Oct 16, Oct 1 11:27am, tomorrow 9pm)" % when)
        d = load_deadlines()
        d["items"].append({"id": new_id(), "name": name, "at": at, "note": (note or "").strip(), "done": False})
        save_deadlines(d)

    @safe
    def deadline_act(self, item_id, source, action):
        if action not in ("done", "undo", "remove"):
            raise UserError("unknown action")
        if source == "inbox":
            inbox = load_inbox()
            for i in inbox["items"]:
                if i["id"] == item_id:
                    i["status"] = {"done": "done", "undo": "open", "remove": "hidden"}[action]
            save_inbox(inbox)
            return
        d = load_deadlines()
        if action == "remove":
            d["items"] = [i for i in d["items"] if i["id"] != item_id]
        else:
            for i in d["items"]:
                if i["id"] == item_id:
                    i["done"] = action == "done"
        save_deadlines(d)

    # ---- inbox ------------------------------------------------------------

    @safe
    def inbox_act(self, item_id, action):
        inbox = load_inbox()
        for i in inbox["items"]:
            if i["id"] != item_id:
                continue
            if action == "toggle_done":
                if i.get("kind") != "oa":
                    raise UserError("only assessments can be marked done")
                i["status"] = "open" if i.get("status") == "done" else "done"
            elif action == "hide":
                i["status"] = "hidden"
            elif action == "unhide":
                i["status"] = "open"
            else:
                raise UserError("unknown action")
        save_inbox(inbox)

    @safe
    def log_js(self, msg):
        log("page error: %s" % str(msg)[:2000])

    @safe
    def open_url(self, url):
        if not re.match(r"^https://[\w.-]+(/|$)", url or ""):
            raise UserError("not an https link")
        named = browser_setting()
        cmd = open_cmd(url, named, sys.platform)
        if not named:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        # `open -a` fails when the app is not installed, and a link that silently does nothing is worse
        # than one that opens in the wrong browser. `open` returns as soon as it has handed the URL over.
        try:
            if subprocess.call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15) == 0:
                return
            log("open_url: %r could not open the link; using the system default" % named)
        except (OSError, subprocess.SubprocessError) as e:
            log("open_url: %r failed (%s); using the system default" % (named, e))
        subprocess.Popen(open_cmd(url, "", sys.platform),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ---- application tracker ----------------------------------------------------

    def _tracker(self):
        with TR.LOCK:
            tr = TR.load(APP_DIR)
            if not tr["apps"] and not tr["seen"]:
                # first look: start from what the inbox already knows; Check mail fills in the full history
                if TR.ingest_items(tr, load_inbox()["items"]):
                    TR.save(APP_DIR, tr)
        return tr

    @safe
    def apps(self):
        tr = self._tracker()
        # Whether a rejection was over a visa is the tracker's rule, but one of its inputs (what the
        # posting said) is known only to jobs/, so the answer is asked for there.
        blocks = _work_auth(JOBS.work_auth_blocks, {})
        stances = _work_auth(JOBS.app_stances, {})          # one eligibility color per application
        try:
            offers = confirm.suggestions(tr)                 # possible matches for the ones no email backs
        except Exception as e:                               # a hint, never worth losing the tab over
            log("apps: suggestions failed: %r" % (e,))
            offers = {}
        rows = []
        for a in tr["apps"]:
            r = TR.derive(a)
            r["ckey"] = TR.company_key(r["company"])
            r["block"] = blocks.get(a["id"])
            r["stance"] = stances.get(a["id"])
            for e in r["events"]:
                e["date_fmt"] = short_date(e["date"])
            for k in ("applied", "last", "stage_date", "ended"):
                r[k + "_fmt"] = short_date(r[k]) if r[k] else ""
            ev = r["evidence"]
            for st in ev["steps"].values():
                st["date_fmt"] = short_date(st["date"])
            if ev["event"]:
                ev["event"]["date_fmt"] = short_date(ev["event"]["date"])
            lk = r["lookup"]
            if lk:
                for k in ("on", "since", "until"):
                    lk[k + "_fmt"] = short_date(lk[k]) if lk.get(k) else ""
            r["suggest"] = offers.get(a["id"], [])
            for s in r["suggest"]:
                s["date_fmt"] = short_date(s["date"]) if s.get("date") else ""
            rows.append(r)
        cfg = load_config()
        return {"apps": rows, "totals": TR.totals(tr), "weekly": TR.weekly(tr, 12),
                "history": tr["history"], "history_since": cfg.get("history_since") or TR.DEFAULT_HISTORY_SINCE,
                "history_since_fmt": short_date(cfg.get("history_since") or TR.DEFAULT_HISTORY_SINCE),
                "accounts": cfg.get("accounts") or [], "updated": tr.get("updated", ""),
                "lookup_days": confirm.LOOKUP_DAYS,
                "stages": [[k, TR.STAGE_LABEL[k]] for k in TR.STAGES],
                "statuses": [[k, TR.STATUS_LABEL[k]] for k in TR.STATUSES]}

    def _tr_edit(self, fn):
        with TR.LOCK:
            tr = TR.load(APP_DIR)
            try:
                out = fn(tr)
            except KeyError:
                raise UserError("that application no longer exists (changed elsewhere?)")
            except ValueError as e:
                raise UserError(str(e))
            TR.save(APP_DIR, tr)
        return out

    @safe
    def app_update(self, app_id, fields):
        self._tr_edit(lambda tr: TR.update(tr, app_id, fields or {}))

    @safe
    def app_delete(self, app_id):
        self._tr_edit(lambda tr: TR.delete(tr, app_id))

    @safe
    def app_move_event(self, key, target):
        dst = self._tr_edit(lambda tr: TR.move_event(tr, key, target))
        return {"id": dst["id"]}

    @safe
    def app_merge(self, src_id, dst_id):
        dst = self._tr_edit(lambda tr: TR.merge(tr, src_id, dst_id))
        return {"id": dst["id"]}

    @safe
    def apps_match(self):
        """File the mail already on file under the applications you reported and no email backs
        (confirm.reconcile). No network: Check mail does the same, and also looks in Gmail."""
        with TR.LOCK:
            tr = TR.load(APP_DIR)
            out = confirm.reconcile(tr)
            n = len(out["merged"]) + len(out["moved"]) + len(out["duplicates"])
            if n:
                TR.save(APP_DIR, tr)
            left = TR.totals(tr)["unconfirmed"]
        log("apps: matched %d (merged %d, moved %d, duplicates %d), %d still with no email"
            % (n, len(out["merged"]), len(out["moved"]), len(out["duplicates"]), left))
        return {"matched": n, "apps": len({m["app"] for k in out for m in out[k]}), "unconfirmed": left}

    @safe
    def app_confirm(self, app_id, value="yes"):
        """You know it went through though no email says so ("yes"), or take that back ("")."""
        self._tr_edit(lambda tr: TR.update(tr, app_id, {"confirm": value or ""}))

    @safe
    def app_not_same(self, app_id, ref):
        """A possible match the panel offered is not this application's: stop offering it."""
        self._tr_edit(lambda tr: confirm.dismiss(tr, app_id, ref))

    @safe
    def report_applied(self, company, role="", date=None):
        try:
            return report_applied(company, role, date=date)
        except ValueError as e:
            raise UserError(str(e))

    @safe
    def set_history_since(self, date):
        try:
            d = dt.date.fromisoformat((date or "").strip())
        except ValueError:
            raise UserError("use a date like 2026-06-01")
        cfg = load_config()
        cfg["history_since"] = d.isoformat()
        save_config(cfg)

    # ---- jobs: the Simplify top-N tab ---------------------------------------
    # Wiring only. Every decision (what is eligible, the order, what carries over, what counts) is in jobs/.
    # Each call opens its own connection: the BackgroundTask runs in another thread, and a SQLite connection
    # must not cross threads.

    def _jobs_call(self, fn, *args, **kw):
        # A report, skip or close resolves positions against the open batch. While a prepare is running
        # that batch may be being replaced underneath it, so writes wait. The page disables its buttons
        # for the same reason, but the page is not the only possible caller.
        if kw.get("writes") and self._jobs.running:
            raise UserError("still working on the last request; try again in a moment")
        # Every call from the page runs on a thread of its own, so a second Report pressed while the first is
        # still saving would run beside it (2026-10-31: the two left applications.json half-written). Writes
        # run one at a time; one asked for meanwhile is refused, as during a prepare.
        lock = self._jobs_write if kw.get("writes") else None
        if lock is not None and not lock.acquire(False):
            raise UserError("still working on the last request; try again in a moment")
        try:
            with contextlib.closing(JOBS.connect()) as conn:
                try:
                    return fn(conn, *args)
                except ValueError as e:
                    raise UserError(str(e))
        finally:
            if lock is not None:
                lock.release()

    @safe
    def jobs_state(self):
        """The tab's payload. Reads what is on disk; never fetches, never verifies, creates nothing."""
        out = JOBS.status()
        out["running"] = self._jobs.running
        out["preparing"] = self._jobs.running and self._jobs_preparing
        return out

    @safe
    def jobs_prepare(self, n=20, leftover="carry"):
        """`leftover`: what happens to the open batch's unreported rows, one of JOBS.LEFTOVER (carry them
        over, release them to the pool, or discard them)."""
        try:
            n = int(n)
        except (TypeError, ValueError):
            raise UserError("how many? give a number")
        if not 1 <= n <= 100:
            raise UserError("ask for between 1 and 100 postings")
        if leftover not in JOBS.LEFTOVER:
            raise UserError("carry the unreported rows over, return them to the pool, or discard them?")
        if not self._jobs.start(self._jobs_prepare_work, n, leftover):
            return {"started": False, "running": True}
        return {"started": True}

    def _jobs_prepare_work(self, progress, n, leftover="carry"):
        self._jobs_preparing = True
        try:
            progress("Fetching the feed…")
            with contextlib.closing(JOBS.connect()) as conn:
                out = JOBS.prepare(conn, n=n, leftover=leftover)
                # Every row shows pay, and a Workday or Oracle row the skills to enter. Reading them opens
                # each posting once; no key and no model are involved. It also asks whether each posting is
                # still open.
                progress("Reading the postings…")
                pages = {}
                JOBS.read_postings(conn, pages=pages, progress=lambda done, total: progress(
                    "Reading the postings: %d of %d…" % (done, total)))
                # Every row's eligibility before he starts on the list (his call, 2026-11-06): the verifier
                # reads each open row it has not answered for yet, from the pages just fetched. Opening a
                # row no longer does. With no key this reads nothing.
                chk = JOBS.check_postings(conn, pages=pages, progress=lambda done, total: progress(
                    "Checking eligibility: %d of %d…" % (done, total)))
                pages.clear()
                if chk["error"]:
                    log("jobs: check_postings: %s" % chk["error"])
                # A rejection is held against what its posting said. Applications reported before that was
                # read have theirs read now, once each; after the first time there is usually nothing to do.
                JOBS.read_applied(conn, progress=lambda done, total: progress(
                    "Reading the postings you applied to: %d of %d…" % (done, total)))
        finally:
            self._jobs_preparing = False
        return {"kind": "prepare", "batch_id": out["batch_id"], "created": out["created"],
                "rows": len(out["rows"]), "requested": out["requested"], "found": out["found"],
                "added": out["added"], "carried": out["carried"], "short": out["short"],
                "swept": out["swept"], "released": out["released"], "back": out["back"],
                "red_released": out["red_released"], "red_back": out["red_back"],
                "discarded": out["discarded"], "feed_error": out["feed"]["error"],
                "checked": chk["checked"], "check_failed": chk["failed"], "stances": chk["stances"]}

    @safe
    def jobs_sweep(self, floor):
        """Turn the backlog sweep on (a score floor) or off (empty). Takes effect at the next Prepare."""
        return self._jobs_call(JOBS.set_sweep, floor, writes=True)

    @safe
    def jobs_verify(self, position):
        """Have one row read again, when he presses Verify (Prepare reads every row; opening one reads
        nothing). A page fetch and possibly an LLM call, so off the UI thread."""
        try:
            position = int(position)
        except (TypeError, ValueError):
            raise UserError("which row?")
        if not self._jobs.start(self._jobs_verify_work, position):
            return {"started": False, "running": True}
        return {"started": True}

    def _jobs_verify_work(self, progress, position):
        progress("Reading posting %d…" % position)
        with contextlib.closing(JOBS.connect()) as conn:
            v = JOBS.verify_row(conn, position)
        return {"kind": "verify", "position": position, "verdict": v}

    @safe
    def jobs_skills(self, position):
        """Read one Workday or Oracle row's posting for the skills to enter. A page fetch, so off the UI thread."""
        try:
            position = int(position)
        except (TypeError, ValueError):
            raise UserError("which row?")
        if not self._jobs.start(self._jobs_skills_work, position):
            return {"started": False, "running": True}
        return {"started": True}

    def _jobs_skills_work(self, progress, position):
        progress("Reading posting %d for its skills…" % position)
        with contextlib.closing(JOBS.connect()) as conn:
            got = JOBS.skills_row(conn, position)
        return {"kind": "skills", "position": position, "matched": got["matched"], "read": got["read"]}

    @safe
    def jobs_check(self, position):
        """Ask again whether one row's posting is open, when he opens the row. A network call, so off the
        UI thread; when something else is running it is simply not asked this time."""
        try:
            position = int(position)
        except (TypeError, ValueError):
            raise UserError("which row?")
        return {"started": bool(self._jobs.start(self._jobs_check_work, position))}

    def _jobs_check_work(self, progress, position):
        progress("Checking whether posting %d is still open…" % position)
        with contextlib.closing(JOBS.connect()) as conn:
            got = JOBS.check_row(conn, position)
        return {"kind": "check", "position": position, "closed": got["closed"], "changed": got["changed"]}

    @safe
    def jobs_letter(self, position):
        """Draft a cover letter for one row. A page fetch and a long model call, so off the UI thread.

        The two preconditions are checked here rather than in the task: a missing key or a missing
        resume.json is something to tell him, not something to find in the log."""
        try:
            position = int(position)
        except (TypeError, ValueError):
            raise UserError("which row?")
        has_key, has_profile = JOBS.letter_ready()
        if not has_key:
            raise UserError("cover letters need %s in ~/.config/today/.env" % JOBS.KEY_NAME)
        if not has_profile:
            raise UserError("add jobs-data/%s first: a letter has to be grounded in the resume you are "
                            "actually sending" % JOBS.letter.PROFILE_NAME)
        if not self._jobs.start(self._jobs_letter_work, position):
            return {"started": False, "running": True}
        return {"started": True}

    def _jobs_letter_work(self, progress, position):
        progress("Reading the posting…")
        with contextlib.closing(JOBS.connect()) as conn:
            out = JOBS.write_letter(conn, position)
        return {"kind": "letter", "position": position, "letter": out}

    @safe
    def jobs_letter_save(self, position):
        """Write the drafted letter into the document. No network, so it runs here rather than on the
        task; it is a file write and he should see the result immediately."""
        try:
            position = int(position)
        except (TypeError, ValueError):
            raise UserError("which row?")
        return self._jobs_call(JOBS.save_letter, position)

    @safe
    def copy_text(self, text):
        """Put text on the clipboard. The page is loaded from memory, so its origin is null and
        navigator.clipboard is refused; pbcopy is the way out."""
        text = text if isinstance(text, str) else ""
        if not text.strip():
            raise UserError("nothing to copy")
        if sys.platform != "darwin":
            raise UserError("copying is only wired up on macOS")
        p = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE)
        p.communicate(text.encode("utf-8"), timeout=10)
        if p.returncode != 0:
            raise UserError("could not reach the clipboard")
        return {"copied": len(text)}

    @safe
    def jobs_keep(self, position, keep=True):
        """Keep a red row in the batch anyway (or undo that). The chip stays red with its evidence."""
        try:
            position = int(position)
        except (TypeError, ValueError):
            raise UserError("which row?")
        return self._jobs_call(JOBS.keep_row, position, bool(keep), writes=True)

    @safe
    def jobs_report_through(self, position):
        try:
            position = int(position)
        except (TypeError, ValueError):
            raise UserError("applied through which number?")
        return self._jobs_call(JOBS.report_through, position, writes=True)

    @safe
    def jobs_skip(self, positions):
        try:
            positions = [int(p) for p in (positions or [])]
        except (TypeError, ValueError):
            raise UserError("which rows?")
        return self._jobs_call(JOBS.skip, positions, writes=True)

    @safe
    def jobs_close_batch(self):
        return self._jobs_call(JOBS.close_batch, writes=True)

    @safe
    def jobs_why(self, company):
        if not (company or "").strip():
            raise UserError("type a company name")
        return {"company": company.strip(), "answers": self._jobs_call(JOBS.why_dropped, company)}

    # ---- mail accounts + scan -----------------------------------------------

    @safe
    def accounts(self):
        cfg = load_config()
        known = set(cfg["accounts"])
        return {"accounts": [{"email": a, "has_password": has_password(a)} for a in cfg["accounts"]],
                "hints": [a for a in account_hints() if a not in known],
                "scan_days": cfg.get("scan_days", 30)}

    @safe
    def mail_add(self, email, app_password):
        acct = (email or "").strip().lower()
        log("mail_add: testing IMAP login for %s" % acct)
        try:
            where = add_account(email, app_password)
        except ValueError as e:
            raise UserError(str(e))
        except LoginFailed as e:
            log("mail_add: login FAILED for %s: %s" % (acct, e))
            raise UserError("login failed: %s. Is IMAP on, and is this an app password (not your normal one)? "
                            "School accounts may block app passwords; forwarding that mail to Gmail works too."
                            % str(e)[:140])
        log("mail_add: %s ok, password stored in %s" % (acct, where))
        return {"saved": where}

    @safe
    def mail_remove(self, email):
        remove_account(email)

    @safe
    def scan(self, history=False):
        cfg = load_config()
        if not cfg["accounts"]:
            raise UserError("add a mail account first (Mail accounts in the sidebar)")
        if not self._scan.start(self._scan_work, cfg, bool(history)):
            return {"started": False, "running": True}
        return {"started": True}

    def _scan_work(self, progress, cfg, history):
        log("scan: START (history=%s) accounts=%s history_since=%s" % (history, cfg["accounts"], cfg.get("history_since")))
        t0 = time.time()
        before = _work_auth(JOBS.closed_by_rejection, None)
        res = scan_all(cfg, progress=progress, history=history)
        # A rejection that turns out to be over a visa puts its company on the do-not-apply list. Nothing
        # is written for that (the list is worked out from the records), so "what did this scan add" is
        # the difference between asking before and asking after.
        after = _work_auth(JOBS.closed_by_rejection, None)
        closed = [c for c in after if c not in before] if before is not None and after is not None else []
        # A confirmation for a role still open in the Jobs tab closes that row (2026-11-13).
        matched = _work_auth(JOBS.reconcile_applied, [])
        if matched:
            log("scan: Jobs rows reported from mail: %s" % matched)
        log("scan: FINISHED in %.0fs, %d relevant messages, per account %s, errors %s, tracker %s, closed %s, "
            "matched %s, looked up %s" % (time.time() - t0, res["found"], res["counts"], res["errors"] or "none",
                                          res.get("tracker"), closed or "none", res.get("matched"), res.get("looked_up")))
        return {"found": res["found"], "errors": res["errors"], "tracker": res.get("tracker"), "closed": closed,
                "matched": res.get("matched", 0), "looked_up": res.get("looked_up", 0)}


# ----------------------------------------------------------------------------
# macOS niceties: one instance, app name and icon, bring to front
# ----------------------------------------------------------------------------

def single_instance():
    """Returns the held lock file, or None if another window is already open (it gets asked to come forward)."""
    os.makedirs(APP_DIR, exist_ok=True)
    f = open(LOCK_FILE, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        with open(RAISE_FILE, "w") as r:
            r.write("%f\n" % time.time())
        f.close()
        return None
    f.write(str(os.getpid()))
    f.flush()
    return f


def mac_prelude():
    """Show 'Today' (not 'Python') in the menu bar, and our icon in the Dock. Must run before the app starts."""
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSBundle
        b = NSBundle.mainBundle()
        info = b.localizedInfoDictionary() or b.infoDictionary()
        if info is not None:
            info["CFBundleName"] = "Today"
    except Exception:
        pass
    try:
        from AppKit import NSApplication, NSImage
        if os.path.exists(ICON_FILE):
            img = NSImage.alloc().initWithContentsOfFile_(ICON_FILE)
            if img is not None:
                NSApplication.sharedApplication().setApplicationIconImage_(img)
    except Exception:
        pass


def bring_forward(win):
    try:
        win.restore()
        win.show()
    except Exception:
        pass
    if sys.platform == "darwin":
        try:
            from AppKit import NSApplication
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: NSApplication.sharedApplication().activateIgnoringOtherApps_(True))
        except Exception:
            pass


def watch_raise(win):
    """A second launch (Dock, Spotlight, login item) touches RAISE_FILE; bring this window forward."""
    def mtime():
        try:
            return os.stat(RAISE_FILE).st_mtime
        except OSError:
            return 0
    last = mtime()
    while True:
        time.sleep(0.5)
        m = mtime()
        if m != last:
            last = m
            bring_forward(win)


def main():
    lock = single_instance()
    if lock is None:
        return 0
    rotate_log()
    try:
        import webview
    except ImportError:
        sys.stderr.write("pywebview is not installed. Run: sh ~/.config/today/install-gui.sh\n")
        return 1
    mac_prelude()
    log("start: pid %d, python %s, pywebview %s, data %s" % (os.getpid(), sys.version.split()[0],
                                                              getattr(webview, "__version__", "?"), APP_DIR))
    html = load_page()
    api = Api()
    win = webview.create_window(
        "Today", html=html, js_api=api,
        width=1180, height=780, min_size=(760, 540),
        background_color="#1E1E1E" if dark_mode() else "#F5F5F7",
        text_select=True,
    )
    api._window = win

    def started():
        threading.Thread(target=watch_raise, args=(win,), daemon=True).start()
        bring_forward(win)

    webview.start(started, debug=bool(os.environ.get("TODAY_DEBUG")))
    log("quit")
    lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

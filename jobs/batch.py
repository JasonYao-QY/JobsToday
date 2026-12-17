# -*- coding: utf-8 -*-
"""Assemble a batch, record what was shown, and turn "applied through 13" into tracker records.

The only module in jobs/ that talks to the rest of the app (tracker, report, env, store), and the only one
the Api calls. Everything it composes is a leaf with its own tests; nothing here ranks, filters or parses.
Synchronous: prepare() fetches, so the caller (the Api, step 7) runs it in a BackgroundTask.

Rules this module exists to keep:

  What happens to an open batch's unreported rows is his call, made at Prepare. He works down the list in
  order and reports "applied through 13". Rows 14-20 are unfinished, not rejected, but they are already
  "shown", so a naive next batch would drop them. Prepare takes one of LEFTOVER:

    carry    the next batch starts with them, in their original order, neither re-ranked nor re-filtered
    release  they go back to the pool and compete with everything else, re-filtered and re-ranked, so a
             row comes back only if it still ranks. A row he kept against a red chip stays kept
    discard  they are skipped, which retires them for good

  Rows the app already knows he cannot apply to follow the same rules whatever he picks. A red row (not
  kept) does not count and stays in its place until he skips it or the next Prepare, which returns it to the
  pool whatever he picks for the rest, a discard included (his call, 2026-11-23; from 2026-11-06 it was
  carried along at the bottom of every batch until he skipped it). Back in the pool it is a candidate like
  any other: if it still ranks it comes back, its posting is read again, and it shows red again unless the
  posting changed. One at a full cap and one closed for CLOSED_RETIRE_DAYS are retired with the reason kept,
  and one closed more recently stays with the batch in case it reopens, red or not. A discard takes all of
  those. Otherwise a row is retired only when he says so (skip, close_batch, discard).

  A row he applied to outside the tab closes itself (2026-11-13). When the tracker holds an application at
  the row's company for the same role (by mail or the Applications tab), the row is reported for him, on
  the day the application was made, so it counts once and is never carried over again. This runs at every
  Prepare, before anything is carried, and after every mail scan. It covers red rows too: applying to one
  is his answer to the chip. A confirmation that did not name the role cannot be told apart from other
  roles there, so it closes nothing; he reports that row himself.

  The watermark never moves. It is the one-time backlog cutoff, set on first run.

  The backlog comes back only through a sweep. The cutoff hid several hundred postings he had never
  looked at, most of the trading-firm and big-tech reqs among them, because those post in July to
  September. A sweep is a score floor he sets: while it is on, a posting from before the cutoff that
  ranks at or above the floor is offered beside the new ones, in the same order and marked as backlog.
  Below the floor the backlog stays shut. A swept row is retired by being shown, so the sweep runs out
  by itself and needs no end date.

  Every row carries a pay figure. It is our estimate until the posting has been read and the posting's
  own figure after, unless that figure does not hold up (pay.py says what that means). read_postings()
  does the reading: it fetches each open row's page once, with no key and no model. When a row is
  verified, the verifier's reading of the pay replaces a figure found by pattern, because it read the
  whole posting.

  A page is read once, for everything. The same fetch that gives the pay gives the sentence, if there is
  one, that closes the role to someone who needs a visa (workauth.py), and for a Workday or Oracle application
  the skills to type into its form (skills.py). Both are kept on the row. read_applied() does the first
  of those for rows he applied to before that sentence was looked for.

  A company that turned him down over a visa stays out. Rejections do not say why, so the test is in
  tracker.work_auth_block: the email gives the reason, or he was rejected with nothing in between and
  the posting he applied to would not sponsor. What the posting said is known here and nowhere else (the
  row he reported the application from), so this module passes it in. Such a company is treated as
  banned from then on. Nothing is stored for it: the list is worked out from applications.json and the
  rows every time, so lifting one on the Applications tab is all it takes to bring a company back.

  Never pad. Supply is thinner than his 20-a-day target, so a short batch is the normal case; prepare()
  returns the number asked for and the number found and leaves the wording to the tab.

  Every row's eligibility is known before he starts on the list (his call, 2026-11-06; until then a row was
  verified when he opened it). After read_postings, Prepare has the verifier read each open row that has no
  answer yet (check_postings), from the pages read_postings just fetched, so every row shows where it stands
  without a click. Opening a row verifies nothing; Verify on a row reads it again (verify_row).

  The LLM key (TODAY_LLM_KEY in .env) is read here, handed to verify.LLMVerifier, and never stored, logged
  or returned. With no key the batch still works and says it is unverified.

Public: LEFTOVER, connect, bootstrap, status, unreported_count, prepare, set_sweep, read_postings (read_pay is
its older name), check_postings, read_applied, open_batch, report_through, skip, close_batch, keep_row,
verify_row, skills_row, row_stance, app_stances, bans, yellow_marks, work_auth_blocks, closed_by_rejection,
why_dropped
"""

import concurrent.futures
import contextlib
import datetime
import functools
import os
import re
import subprocess
import sys
import time
import urllib.error

import env
import report
import tracker
import workauth
from store import APP_DIR

from jobs import caps, closed, docxout, filters, letter, listings, pay, rank, skills, state, verify

__all__ = [
    "LEFTOVER",
    "DATA_DIR",
    "connect",
    "bootstrap",
    "status",
    "unreported_count",
    "prepare",
    "set_sweep",
    "read_postings",
    "read_pay",
    "check_postings",
    "read_applied",
    "open_batch",
    "report_through",
    "reconcile_applied",
    "skip",
    "close_batch",
    "keep_row",
    "cap_states",
    "row_stance",
    "app_stances",
    "yellow_marks",
    "verify_row",
    "skills_row",
    "bans",
    "work_auth_blocks",
    "closed_by_rejection",
    "write_letter",
    "save_letter",
    "letter_doc_path",
    "letter_file",
    "letter_ready",
    "why_dropped",
]

# Data, not source: the install keeps source and data in one folder, so the slice's data gets its own
# directory rather than living next to these modules.
DATA_DIR = os.path.join(APP_DIR, "jobs-data")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
DB_PATH = os.path.join(DATA_DIR, "jobs.db")
SEED_PATH = os.path.join(DATA_DIR, "exclusions.seed.json")
# What a cover letter may claim: the contents of each resume variant. Personal, like the seed, so it
# lives in the data folder and never in the repository.
PROFILE_PATH = os.path.join(DATA_DIR, letter.PROFILE_NAME)
# Where "Save to document" writes. His own file, outside the app's folder on purpose: it keeps the
# formatting he already uses, and it is where he goes looking for a letter. One file, overwritten on each
# save (his decision); he moved it into ~/Documents/applications/ in October 2026. TODAY_LETTER_DOC in .env
# overrides it.
DEFAULT_LETTER_DOC = "~/Documents/applications/Cover Letter.docx"
# Every saved letter is also written here, one file per letter. macOS does not guard the app's own folder,
# so a draft is never lost to a missing permission on Documents.
LETTERS_DIR = os.path.join(APP_DIR, "letters")

# He closed out his earlier screening batches through this date (owner decision, 2026-10-01).
DEFAULT_CUTOFF = "2026-09-24"

KEY_NAME = "TODAY_LLM_KEY"

# The seed is a point-in-time copy of a list kept outside the app. Past this age the tab says so.
SEED_STALE_DAYS = 21

# What Api.version() stats to notice a change. In WAL mode a write lands in the -wal file first and reaches
# the main file only at a checkpoint, so the main file's mtime alone can miss it.
WATCH_PATHS = (DB_PATH, DB_PATH + "-wal")

# Reading pay opens every open row's posting, so it is kept short: a page that has not answered in this
# many seconds is treated as unreadable and tried again at the next Prepare.
# A posting seen closed this many days running leaves the batch at the next Prepare (marked skipped, with
# the reason kept for the search box). Before that it stays at the bottom, dimmed, in case it reopens.
CLOSED_RETIRE_DAYS = 14

# What Prepare does with the open batch's unreported rows. He picks each time; see the module docstring.
LEFTOVER = ("carry", "release", "discard")

PAY_FETCH_TIMEOUT = 15
PAY_WORKERS = 6

# How many rows the verifier reads at once at Prepare (check_postings). Each is one model call that waits on
# the network, so a few at a time keeps a batch of twenty to well under a minute without crowding the API.
CHECK_WORKERS = 4

# tracker.role_sim is a 0..1 similarity, not a yes/no. This is the threshold tracker.match itself uses to
# call two "applied" events the same role, so a listing is excluded exactly when a confirmation email for
# it would have joined the existing application.
SAME_ROLE = 0.75


# ----------------------------------------------------------------------------
# the tracker's matchers, adapted to what filters and listings expect
# ----------------------------------------------------------------------------

def _company_key(name):
    """tracker.company_key, except that a name made only of dropped words ("The Company") must not collapse
    to the empty key and merge with every other such name."""
    return tracker.company_key(name) or " ".join((name or "").casefold().split())


# Role words an application record abbreviates where a posting spells them out: "ML Engineering Internship
# (11207)" is the "Machine Learning Engineering Internship: Summer 2027" Speedyapply lists, and without this it
# was offered to him again (2026-11-06). Spelled out for the Jobs tab's matching only; the mail scan's
# (tracker.role_sim) is unchanged.
_SPELLED = ((re.compile(r"\bml\b", re.I), "machine learning"),
            (re.compile(r"\bai\b", re.I), "artificial intelligence"))


def _spelled(s):
    for pattern, words in _SPELLED:
        s = pattern.sub(words, s or "")
    return s


def _same_role(a, b):
    return tracker.role_sim(_spelled(a), _spelled(b)) >= SAME_ROLE


def _applications():
    """applications.json as exclusion input. A record with no role closes the whole company: the mail did
    not say which role, so no listing there can be told apart from it."""
    out = []
    for a in tracker.load(APP_DIR)["apps"]:
        company = tracker.app_company(a)
        if not company or company == "?":
            continue
        role = tracker.app_role(a) or None
        status = tracker.derive(a)["status"]
        notes = []
        if role is None:
            notes.append("the confirmation did not name the role, so every posting at this company is "
                         "hidden; set the role on the Applications tab to narrow it")
        if status != "active":
            notes.append(status)
        out.append({"company": company, "role": role, "status": "; ".join(notes) or None})
        # One record can hold mail about two postings (an employer's confirmations for two roles, filed together
        # while neither had a role read): every role its mail names counts as applied to.
        if role is not None:
            named = [role]
            for e in a.get("events") or []:
                r = (e.get("role") or "").strip()
                if len(tracker.role_tokens(r)) >= 2 and not any(_same_role(r, x) for x in named):
                    named.append(r)
                    out.append({"company": company, "role": r, "status": "; ".join(notes) or None})
    return out


# ----------------------------------------------------------------------------
# setup
# ----------------------------------------------------------------------------

def connect():
    return state.open_db(DB_PATH)


def _cutoff_epoch(date):
    """The last second of `date`, UTC. The feed's post dates are UTC midnights, so the comparison is made in
    UTC: a posting dated the day after the cutoff is new wherever this runs."""
    d = datetime.date.fromisoformat(date)
    end = datetime.datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=datetime.timezone.utc)
    return int(end.timestamp())


def bootstrap(conn, cutoff=None, force=False):
    """Set the backlog cutoff and import the exclusion seed.

    The cutoff is set once: when none is set yet, or when force is True (he changed his mind about the
    date). Without it watermark() is 0, which means no protection, and the first batch would offer the
    whole backlog.

    The seed is re-read on every call, and prepare() calls this every time. The file is the list: its
    entries replace the ones from the previous import, so replacing exclusions.seed.json and pressing
    Prepare is all it takes to add, change or drop a seed entry.

    -> {"cutoff": epoch, "cutoff_set": bool, "seed_entries": n}
    """
    was = state.watermark(conn)
    set_now = force or was == 0
    if set_now:
        state.set_watermark(conn, _cutoff_epoch(cutoff or DEFAULT_CUTOFF))
    n = state.import_exclusions(conn, SEED_PATH)
    return {"cutoff": state.watermark(conn), "cutoff_set": set_now, "seed_entries": n}


def _seed_problem(have_file, imported, unreadable, age):
    """The one thing wrong with the seed, worst first, or None. Decided here, not in the page.

    missing     no file and nothing ever imported: his applied, banned and capped companies from outside
                the app are not excluded at all. The deploy mistake is jobs/ copied without the seed, and
                its symptom, a batch full of places he has applied to, reads like a filtering bug.
    unreadable  the last prepare found the file and could not parse it. Whatever an earlier good copy
                brought in still excludes; the edit he just made does not.
    gone        imported once, file deleted since: the entries still exclude but cannot be changed.
    stale       read fine, but the copy is old.

    A file that is there and has simply not been read yet is not a problem: before the first Prepare
    that is the normal state, and calling it unreadable would send him to fix JSON that is fine.
    """
    if have_file and unreadable:
        return "unreadable"
    if not have_file:
        return "gone" if imported else "missing"
    if not imported:
        return None
    if age and age["days"] > SEED_STALE_DAYS:
        return "stale"
    return None


def _seed_status(conn, now):
    """(seed_age, seed_imported, seed_file, seed_problem).

    `seed_imported` separates "no seed has ever been read" from "the seed is current", which `seed_age`
    alone cannot: both leave it None. `seed_file` says whether the file is there now. `seed_problem` is
    what the tab shows, see _seed_problem.
    """
    info = state.seed_info(conn)
    age, imported, have = _seed_age(conn, now), bool(info.get("imported")), os.path.exists(SEED_PATH)
    return age, imported, have, _seed_problem(have, imported, info.get("unreadable"), age)


def _seed_age(conn, now):
    taken = state.seed_info(conn).get("taken")
    if not taken:
        return None
    try:
        d = datetime.date.fromisoformat(taken)
    except ValueError:
        return None
    today = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date()
    return {"taken": taken, "days": max(0, (today - d).days)}


# ----------------------------------------------------------------------------
# eligibility colors (one stance per row and per application) and the do-not-apply list
# ----------------------------------------------------------------------------
#
# Owner decision, 2026-10-19: every posting row and every application gets one of four stances, shown as a
# colored chip with the quoted evidence. green sponsors, yellow will not sponsor (CPT still possible), red
# not eligible, gray unclear. workauth.py reads the words; this section gathers what has been read about a
# row or an application from everywhere it is known, and lets the most severe finding decide. Only red
# keeps anything out: a red row does not count and a report passes over it, though it stays in the list
# until he skips it or the next Prepare returns it to the pool (2026-11-23), and he can count it anyway; and
# only a red rejection puts a company on the do-not-apply list. A rejection over sponsorship alone marks the
# company yellow instead.

# The verifier's hard gates and the words the window uses for them.
_GATES = (("term", "term or season"), ("degree", "degree level"), ("graduation", "graduation window"),
          ("class_standing", "class standing"), ("location", "location"))


def _finding(stance, kind, text, source, label=None):
    return {"stance": stance, "kind": kind or "", "text": text or "", "source": source,
            "label": label or workauth.KIND_LABEL.get(kind or "", "")}


def _page_findings(detail):
    """What the posting page said when read_postings read it by pattern. A record from before the stances
    kept one sentence and its old kind; that sentence is read again under the new rules."""
    w = (detail or {}).get("workauth") or {}
    if "stance" in w:
        return [_finding(e["stance"], e["kind"], e["text"], "posting") for e in w.get("evidence") or []]
    if w.get("text"):
        return [_finding(e["stance"], e["kind"], e["text"], "posting")
                for e in workauth.stance(w["text"])["evidence"]]
    return []


def _verdict_findings(detail):
    """What a verifier said, when he had the row verified: a failed hard gate is red in its own right; its
    work-authorization stance counts as far as verify.py let it (its own quote has to bear it out). An old
    verdict has no stance; a failed check of it counts only when the quoted words themselves say so,
    because the old verifier failed "must be authorized to work in the US" too, and CPT is that
    authorization."""
    v = (detail or {}).get("verdict") or {}
    checks = v.get("checks") or {}
    out = []
    for name, words in _GATES:
        c = checks.get(name) or {}
        # A failed graduation or term gate stands only as far as its own quote bears it out (2026-11-07).
        if c.get("ok") is False and not verify.gate_overruled(name, c.get("evidence") or ""):
            out.append(_finding("red", "gate", c.get("evidence") or "", "verifier", "not eligible: " + words))
    st = v.get("stance")
    if isinstance(st, dict):
        if st.get("stance") in ("red", "yellow", "green") and st.get("evidence"):
            kind = workauth.stance(st["evidence"])["kind"] or ""
            out.append(_finding(st["stance"], kind, st["evidence"], "verifier"))
        return out
    for name in ("sponsorship", "citizenship", "clearance"):
        c = checks.get(name) or {}
        if c.get("ok") is False:
            found = workauth.restriction(c.get("evidence") or "")
            if found:
                out.append(_finding(workauth.stance_of(found["kind"]), found["kind"], found["text"], "verifier"))
    return out


def _row_stance(detail):
    """The posting behind a row, as far as work authorization goes -> {"kind", "text"} for a red or yellow
    finding, or None. What tracker.work_auth_block holds against a later rejection."""
    for f in sorted(_page_findings(detail) + _verdict_findings(detail),
                    key=lambda f: workauth.STANCES.index(f["stance"])):
        if f["stance"] in ("red", "yellow") and f["kind"] != "gate" and f["text"]:
            return {"kind": f["kind"], "text": f["text"]}
    return None


def _decide(findings, read=None, kept=None):
    """Findings -> the stance a chip shows: {"stance", "label", "why", "text", "evidence", "blocked",
    "kept", "read"}. The most severe finding decides; the rest stay as evidence, most severe first."""
    order = sorted(findings, key=lambda f: workauth.STANCES.index(f["stance"]))
    seen, evidence = set(), []
    for f in order:
        key = (f["stance"], f["text"], f["label"])
        if key not in seen:
            seen.add(key)
            evidence.append(f)
    top = evidence[0] if evidence else None
    st = top["stance"] if top else "gray"
    if top:
        why = top["label"] or workauth.STANCE_LABEL[st]
    elif read == "unreadable":
        why = "the posting could not be read"
    elif read == "page":
        why = "the posting says nothing about sponsorship or citizenship"
    else:
        why = "not read yet"
    return {"stance": st, "label": workauth.STANCE_LABEL[st], "why": why, "text": top["text"] if top else "",
            "evidence": evidence[:5], "blocked": st == "red" and not kept, "kept": bool(kept), "read": read}


def _posting_for(a, restricted):
    """The stance of the posting application `a` went to, when it was reported from the Jobs tab.

    restricted  [(row, stance)] for the reported rows whose posting restricts work authorization
    The row is the one that carries the application's id. A confirmation email sometimes words the role
    so differently that the tracker files it as a second record; for that record the row is found the
    way mail is matched, same company and same role, or the company's only such row when the record
    names no role."""
    mine = [st for row, st in restricted if row["app_id"] == a["id"]]
    if mine:
        return mine[0]
    company, role = tracker.app_company(a), tracker.app_role(a)
    same = [(row, st) for row, st in restricted if tracker.same_company(row["company"], company)]
    if role:
        same = [(row, st) for row, st in same if _same_role(row["title"], role)]
    elif len(same) != 1:
        same = []
    return same[0][1] if same else None


def _all_blocks(conn):
    """[(application, block)]: every application whose rejection was over work authorization, red or
    yellow. `block` is tracker.work_auth_block's answer, with its "stance". conn None means there is no
    jobs database yet, so no row is known and only what the mail itself says can count."""
    rows = state.applied_rows(conn) if conn is not None else []
    restricted = [(r, st) for r, st in ((r, _row_stance(r["detail"])) for r in rows) if st]
    out = []
    for a in tracker.load(APP_DIR)["apps"]:
        company = tracker.app_company(a)
        if not company or company == "?":
            continue
        block = tracker.work_auth_block(a, posting=_posting_for(a, restricted) if restricted else None)
        if block:
            out.append((a, block))
    return out


def _blocks(conn):
    """The red ones: the applications that put their company on the do-not-apply list."""
    return [(a, b) for a, b in _all_blocks(conn) if b["stance"] == "red"]


def _why(block):
    """A block in words: what the list shows, and the reason the search box gives for a hidden posting."""
    label = workauth.KIND_LABEL.get(block["kind"], "")
    if block["source"] == "manual":
        return "you marked it as a visa or citizenship rejection"
    if block["source"] == "email":
        return "the rejection of %s gives the reason%s" % (block["date"], " (%s)" % label if label else "")
    return ("rejected %s with no assessment or interview, and the posting says: %s"
            % (block["date"], label or "it is closed to candidates who need work authorization"))


def _marks(conn):
    """[{"company", "stance", "why", "text", "date", "app_id", "role", "source"}]: what is known about whole
    companies. From rejections: red ones are bans, a yellow one says the company would not sponsor, so
    its postings carry a yellow chip until a posting of theirs says otherwise. From the seed file's
    permanent list: a company-wide rule he can never meet, red (source "cap")."""
    out = [{"company": tracker.app_company(a), "stance": b["stance"], "why": _why(b), "text": b["text"],
            "date": b["date"], "app_id": a["id"], "role": tracker.app_role(a), "source": "rejection"}
           for a, b in _all_blocks(conn)]
    for p in _caps(conn)[1]:
        out.append({"company": p["company"], "stance": "red", "why": "a company-wide rule: %s" % (p["why"] or
                    "not open to him"), "text": "", "date": "", "app_id": None, "role": "", "source": "cap"})
    return out


def _mark_findings(company, marks):
    out = []
    for m in marks:
        if tracker.same_company(m["company"], company):
            if m.get("source") == "cap":
                label = "not eligible at this company: " + m["why"]
            else:
                label = ("on the do-not-apply list: " if m["stance"] == "red" else "would not sponsor: ") + m["why"]
            out.append(_finding(m["stance"], "", m["text"], m.get("source") or "rejection", label))
    return out


def row_stance(row, marks=()):
    """The stance of one batch row (see _decide)."""
    d = row.get("detail") or {}
    w = d.get("workauth") or {}
    read = w.get("read") or ("page" if (d.get("verdict") or {}).get("readable") else None)
    findings = _page_findings(d) + _verdict_findings(d) + _mark_findings(row.get("company") or "", marks)
    return _decide(findings, read=read, kept=d.get("kept"))


def bans(conn=None):
    """The do-not-apply list: every company no posting is offered from, and why. Red only.

    -> [{"company", "source", "why", "text", "date", "app_id", "role"}], by company name

    source  "seed" or "manual": an entry of kind `banned` in the exclusion table (the seed file, or one
            added by hand). app_id is None; the file is where it is changed.
            "permanent": the seed file's permanent list (jobs/caps.py), a company-wide rule.
            "email", "posting" or "marked": worked out from a rejection (see tracker.work_auth_block;
            "marked" is its "manual"). app_id is the application to lift it on.
    text    the sentence relied on, from the email or the posting; "" when there is none to quote
    """
    out = []
    if conn is not None:
        for e in state.list_exclusions(conn):
            if e["kind"] == "banned" and not e["title"]:
                out.append({"company": e["company"], "source": e["origin"], "why": e["note"] or "",
                            "text": "", "date": "", "app_id": None, "role": ""})
        for p in _caps(conn)[1]:
            out.append({"company": p["company"], "source": "permanent", "why": p["why"] or "a company-wide rule",
                        "text": "", "date": "", "app_id": None, "role": ""})
    for a, block in _blocks(conn):
        out.append({"company": tracker.app_company(a),
                    "source": "marked" if block["source"] == "manual" else block["source"],
                    "why": _why(block), "text": block["text"], "date": block["date"], "app_id": a["id"],
                    "role": tracker.app_role(a)})
    out.sort(key=lambda b: (b["company"].casefold(), b["app_id"] or ""))
    return out


def yellow_marks(conn=None):
    """The companies a rejection over sponsorship alone marked yellow (not banned), by name."""
    out = [m for m in _marks(conn) if m["stance"] == "yellow" and m["source"] == "rejection"]
    out.sort(key=lambda m: (m["company"].casefold(), m["app_id"]))
    return out


def _with_db(fn):
    """Call fn(conn) for a reader that must not create the jobs database: fn(None) when there is none."""
    if not os.path.exists(DB_PATH):
        return fn(None)
    conn = connect()
    try:
        return fn(conn)
    finally:
        conn.close()


def work_auth_blocks():
    """{application id: {"source", "kind", "text", "date", "why", "stance"}} for the Applications tab:
    the applications whose rejection was over work authorization, red (it put the company on the list) or
    yellow (sponsorship only). Never creates the jobs database."""
    return {a["id"]: dict(block, why=_why(block)) for a, block in _with_db(_all_blocks)}


def _app_findings(a, rows_by_app, marks):
    """Everything known about the posting and the company behind one application."""
    out = []
    for e in a.get("events") or []:
        text = e.get("work_auth") or ""
        if not text:
            continue
        if e.get("kind") == "rejection":
            found = workauth.reason(text) or {"kind": e.get("work_auth_kind") or "sponsorship", "text": text}
            out.append(_finding(workauth.stance_of(found["kind"]), found["kind"], found["text"], "rejection"))
        else:
            out += [_finding(f["stance"], f["kind"], f["text"], "mail")
                    for f in workauth.stance(text)["evidence"]]
    row = rows_by_app.get(a["id"])
    if row is not None:
        out += _page_findings(row["detail"]) + _verdict_findings(row["detail"])
    man = (a.get("manual") or {}).get("work_auth")
    if man == "yes":
        out.append(_finding("red", "", "", "manual", "you marked it as a visa or citizenship rejection"))
    others = [m for m in marks if m["app_id"] != a["id"]]
    out += _mark_findings(tracker.app_company(a), others)
    if man == "no":                    # "not a visa rejection": the rejection evidence does not count
        out = [f for f in out if f["source"] != "rejection"]
    return out


def app_stances():
    """{application id: stance} for the Applications tab, one chip per application (see _decide). Never
    creates the jobs database."""
    def work(conn):
        rows = state.applied_rows(conn) if conn is not None else []
        by_app = {r["app_id"]: r for r in rows if r.get("app_id")}
        marks = _marks(conn)
        out = {}
        for a in tracker.load(APP_DIR)["apps"]:
            row = by_app.get(a["id"])
            read = ((row["detail"] or {}).get("workauth") or {}).get("read") if row else None
            if read is None and any("work_auth" in e for e in a.get("events") or []):
                read = "mail"
            out[a["id"]] = _decide(_app_findings(a, by_app, marks), read=read)
        return out
    return _with_db(work)


def closed_by_rejection():
    """The companies a rejection has closed, by name. The mail scan asks before and after, to say what
    it just added. Never creates the jobs database."""
    return sorted({tracker.app_company(a) for a, _ in _with_db(_blocks)})


# ----------------------------------------------------------------------------
# application caps: periodic pools and permanent rules (jobs/caps.py)
# ----------------------------------------------------------------------------

def _today(now=None):
    """Today's date where he is. Caps count days, and his day is local."""
    return datetime.date.fromtimestamp(int(now if now is not None else time.time()))


def _application_dates():
    """[(company, date applied)] for every application, whatever became of it: a rejected application
    used its slot too."""
    out = []
    for a in tracker.load(APP_DIR)["apps"]:
        company = tracker.app_company(a)
        if company and company != "?":
            out.append((company, tracker.derive(a)["applied"]))
    return out


def _caps(conn):
    """(periodic, permanent) from the last good seed import; nothing without a database."""
    return caps.parse(state.seed_caps(conn)) if conn is not None else ([], [])


def cap_states(conn, now=None):
    """{"periodic": [caps.periodic_state], "permanent": [{"company", "why"}]} as of `now` (epoch seconds;
    default the clock), so the tab can say what is capped, how full, and until when."""
    periodic, permanent = _caps(conn)
    return {"periodic": caps.states(periodic, _application_dates(), _today(now), tracker.same_company),
            "permanent": permanent}


def _capped_now(conn, now=None):
    """The periodic caps that are full today."""
    return [c for c in cap_states(conn, now)["periodic"] if c["hidden"]]


def _cap_for(company, capped):
    return next((c for c in capped if any(tracker.same_company(company, n) for n in c["companies"])), None)


def _exclusions(conn, now=None):
    """Everything a listing is checked against. The companies a red rejection closed come first, so a
    posting hidden for that reason says so and not "already applied"; then the full caps and the permanent
    rules, then state.exclusion_union."""
    closed = [{"company": tracker.app_company(a), "title": None, "kind": "banned", "note": _why(block)}
              for a, block in _blocks(conn)]
    capped = [{"company": name, "title": None, "kind": "capped", "note": c["text"]}
              for c in _capped_now(conn, now) for name in c["companies"]]
    permanent = [{"company": p["company"], "title": None, "kind": "permanent", "note": p["why"]}
                 for p in _caps(conn)[1]]
    return closed + capped + permanent + state.exclusion_union(conn, applications=_applications())


# ----------------------------------------------------------------------------
# prepare
# ----------------------------------------------------------------------------

def _load_listings(fetch, opener):
    """(listings, feed status). A failed fetch is reported, not raised: the cached feed is still good."""
    feed = {"fetched": False, "changed": False, "error": None}
    if fetch:
        for name in listings.FEEDS:
            try:
                r = listings.fetch(name, CACHE_DIR, opener=opener)
                feed["fetched"] = True
                feed["changed"] = feed["changed"] or r["changed"]
            except (urllib.error.URLError, OSError, ValueError) as e:
                # Two feeds since 2026-11-06, so the message says which one, and one failing does not hide
                # the other's failure.
                why = "%s: %s: %s" % (name, type(e).__name__, e)
                feed["error"] = "%s; %s" % (feed["error"], why) if feed["error"] else why
    return listings.load(CACHE_DIR, company_key=_company_key), feed


def _pay(company, track, city=None, posting=None, read_from=None, strict=True):
    """pay.expected for one row. The firm's tier and the row's city are looked up here, so pay.py stays a
    leaf that knows nothing about the ranker or the feed. With no `posting` this is the estimate."""
    tier = rank.firm_tier(company, company_key=_company_key)
    place = listings.normalize_location(city) if city else {}
    hints = [h for h in ((city or "").split(",")[0].strip(), place.get("city")) if h]
    return pay.expected(posting, tier=tier[1] if tier else None, track=track or "swe",
                        read_from=read_from, strict=strict, prefer=hints)


def _row(entry, backlog=False, back=None):
    """A rank entry -> the row state.create_batch stores. `company` is the listing's full upstream string;
    report_applied gets exactly this, never a shortened display name. `backlog` marks a row the sweep let
    in from before the cutoff, so the tab can say why an old posting is in a batch of new ones. `back` is
    what a release passes on (_released): the batch the listing went back from, and whether he had kept
    it against a red chip, which still holds."""
    detail = {"score": entry["score"], "parts": entry["parts"], "flags": entry["flags"],
              "resume_why": entry["resume_why"], "track": entry["track"], "posted": entry["posted"],
              "pay": _pay(entry["company"], entry["track"], entry["city"])}
    if backlog:
        detail["backlog"] = True
    if back:
        detail["returned_from"] = back["batch_id"]
        if back["kept"]:
            detail["kept"] = True
    return {
        "listing_key": entry["key"], "variant_id": entry["variant_id"] or "",
        "company": entry["company"], "title": entry["title"], "city": entry["city"],
        "url": entry["url"], "resume": entry["resume"], "detail": detail,
    }


def _with_overlaps(conn, rows):
    """Add `same_company` to each row: the other roles at that company he has applied to, been shown, or
    has in front of him right now.

    A different role at a company he already has an application with passes the filters, correctly, but
    he should see the overlap before applying a second time. Computed here on every read and never stored
    on the row, for two reasons: two roles at one company in the *same* batch are the easiest to apply to
    twice, and a stored note cannot know about a row that did not exist yet; and reporting row 1 has to
    show up on row 7 at the same company straight away.

    Each entry: {"kind": "applied" | "pending" | "batch", "title", "position"?, "text"}. Only rows still
    waiting on him are annotated; a row he has applied to or skipped gets [].
    """
    known = []          # (kind, company, title) from outside this batch, most certain first
    for a in _applications():
        known.append(("applied", a["company"], a["role"] or ""))
    for e in state.list_exclusions(conn):
        if e["kind"] in ("applied", "pending"):
            known.append((e["kind"], e["company"], e["title"] or ""))

    def role_key(title):
        return frozenset(tracker.role_tokens(title)) or title.casefold()

    out = []
    for r in rows:
        r = dict(r)
        found, seen = [], set()
        if r["status"] == "shown":
            def add(kind, title, position=None):
                k = role_key(title)
                if k in seen:
                    return
                seen.add(k)
                if kind == "batch":
                    text = "Row %d in this batch is another role here: %s." % (position, title)
                elif kind == "pending":
                    text = "Suggested before at this company, not yet applied: %s." % title
                elif title:
                    text = "You already applied here for: %s." % title
                else:
                    text = "You already have an application here; its confirmation did not name the role."
                item = {"kind": kind, "title": title, "text": text}
                if position is not None:
                    item["position"] = position
                found.append(item)

            # Rows still open beside this one come first: they are the ones the cap must never cut.
            # A row he has already reported is in the tracker, so it arrives as "applied" below.
            for o in rows:
                if o["position"] != r["position"] and o["status"] == "shown" \
                        and tracker.same_company(o["company"], r["company"]):
                    add("batch", o["title"], o["position"])
            for kind, company, title in known:
                if kind == "applied" and tracker.same_company(company, r["company"]):
                    add(kind, title)
            for kind, company, title in known:
                if kind == "pending" and title and tracker.same_company(company, r["company"]):
                    add(kind, title)
        r["same_company"] = found[:5]
        out.append(r)
    return out


def _profile():
    """The resume file (jobs-data/resume.json), or None. Cover letters and the skills box both draw on it."""
    return letter.load_profile(PROFILE_PATH)


def _skills_for(row, text, read_from, profile):
    """skills.recommend for one row; None when there is no resume file to take skills from."""
    if profile is None:
        return None
    return skills.recommend(text, profile, row["resume"] or "SWE", read_from=read_from,
                            company=row["company"], company_key=_company_key)


def _view(conn, rows):
    """The rows as the tab shows them: the stored row, its overlaps (_with_overlaps), and things worked
    out on every read instead of stored. `skills_form` says whether the application form has a Skills box
    ("Workday", "Oracle") or not (None). A row with one whose posting has not been read yet gets the
    skills his resumes give on their own, so there is a list to type from before any page is fetched.
    `checked` says whether the verifier has answered for the row (verify.answered): during a Prepare the tab
    shows a row without an answer as still being read."""
    rows = _with_overlaps(conn, rows)
    marks, capped = _marks(conn), _capped_now(conn)
    profile = False                     # False: not loaded yet. None: there is no file.
    for r in rows:
        r["stance"] = row_stance(r, marks)
        r["checked"] = verify.answered((r["detail"] or {}).get("verdict"))
        r["detail"] = _with_overruled(r["detail"])
        cap = _cap_for(r["company"], capped) if r["status"] == "shown" else None
        r["capped"] = cap["text"] if cap else None
        r["skills_form"] = skills.form_of(r["url"])
        if r["skills_form"] and r["status"] == "shown" and not (r["detail"] or {}).get("skills"):
            if profile is False:
                profile = _profile()
            got = _skills_for(r, "", None, profile)
            if got is not None:
                r["detail"] = dict(r["detail"] or {}, skills=got)
    return rows


def _with_overruled(detail):
    """A row's detail with each failed gate the quote does not bear out marked `overruled` (the reason), so the
    tab can show why a "no" no longer counts. Worked out on every read, never stored."""
    v = (detail or {}).get("verdict") or {}
    checks = v.get("checks") or {}
    notes = {}
    for name, _words in _GATES:
        c = checks.get(name) or {}
        if c.get("ok") is False:
            why = verify.gate_overruled(name, c.get("evidence") or "")
            if why:
                notes[name] = why
    if not notes:
        return detail
    checks = {k: (dict(c, overruled=notes[k]) if k in notes else c) for k, c in checks.items()}
    return dict(detail, verdict=dict(v, checks=checks))


def _carry(row):
    """An unreported row of the open batch, as it goes into the next one: untouched, apart from a note of
    which batch it came from, so the tab can say why it is at the top."""
    out = {k: row[k] for k in ("listing_key", "variant_id", "company", "title", "city", "url", "resume")}
    detail = dict(row["detail"] or {})
    detail.setdefault("carried_from", row["batch_id"])       # the batch it was first shown in
    out["detail"] = detail
    return out


def _unreported(conn, batch):
    if batch is None:
        return []
    return [r for r in state.batch_rows(conn, batch["id"]) if r["status"] == "shown"]


def _settle(conn, batch, leftover, now=None):
    """Do what he chose for the open batch's unreported rows. prepare() calls this before anything is
    ranked, so a released row is back in the pool when the candidates are drawn up. -> (released,
    discarded, red), the rows each one took.

    red      first, whatever he picks: every red row he has not dealt with (skipped, reported or counted
             anyway) goes back to the pool (his call, 2026-11-23; from 2026-11-06 it rode along at the
             bottom of every batch until he skipped it). There it is a candidate like any other: if it still
             ranks it comes back, its posting is read again, and it shows red again unless the posting
             changed. A red row at a full cap or closed goes by that instead (_red_open)
    carry    nothing more happens here: prepare() carries what is left, as it always has
    release  the rows he could still apply to, the ones "N open" counts, go back to the pool too. A capped
             or closed row is not a candidate he lost, so prepare() carries it (recently closed) or retires
             it (capped, long closed) as usual
    discard  every other unreported row is skipped. Capped and long-closed ones are retired first, so the
             search box can still say why they went
    """
    if batch is None:
        return [], [], []
    red = _red_open(conn, _unreported(conn, batch), now)
    if red:
        state.mark(conn, batch["id"], [r["position"] for r in red], "released")
    if leftover == "discard":
        rows = _unreported(conn, batch)
        gone = _retire_blocked(conn, batch, rows, now)
        state.mark(conn, batch["id"], [r["position"] for r in rows if r["position"] not in gone], "skipped")
        return [], rows, red
    rows = _waiting_rows(_view(conn, state.batch_rows(conn, batch["id"]))) if leftover == "release" else []
    if rows:
        state.mark(conn, batch["id"], [r["position"] for r in rows], "released")
    return rows, [], red


def _released(conn, keys):
    """{listing_key: {"batch_id", "kept"}} for those of `keys` whose latest row was released: what the row
    that shows the listing again inherits."""
    last = {}
    for h in state.shown_history(conn, keys):
        last[h["listing_key"]] = h                  # history comes in batch order, so the latest wins
    return {k: {"batch_id": h["batch_id"], "kept": bool((h["detail"] or {}).get("kept"))}
            for k, h in last.items() if h["status"] == "released"}


def _verifier_name():
    return "llm" if env.get(KEY_NAME) else "none"


def _waiting(conn, found_listings, exclusions, now=None):
    """What a prepare would offer, best first -> (ordered, dropped, swept).

    ordered  rank entries: every eligible new listing, and, while a backlog sweep is on, the eligible
             listings from before the cutoff that score at or above its floor. Ranked as one list, so a
             swept posting takes its place by score and not at the end; then rank.prioritize puts the
             big-firm roles ahead of the rest (his call, 2026-11-11), each group still best first. A batch
             takes the first n, so a smaller firm gets in only once the big-firm roles have run out.
    dropped  the new candidates the filters removed, each with its reason. Backlog listings the filters
             remove are not reported: there are thousands and nobody asked about them.
    swept    the keys in `ordered` that came from the backlog.

    prepare() and why_dropped() both go through here, so the search box cannot disagree with the batch.
    """
    match = dict(company_key=_company_key, role_match=_same_role, company_match=tracker.same_company)
    ok, dropped = filters.check_all(state.new_since(conn, found_listings), exclusions, **match)
    floor, swept = state.sweep_floor(conn), set()
    if floor is not None:
        # Score first, match exclusions second. Matching is the slow part (every listing against every
        # application and exclusion) and the backlog is thousands of listings, nearly all of them below
        # any floor worth setting; the metadata checks and the score are cheap. An exclusion can only
        # remove a listing, never change what it scores, so the order of the two steps cannot change
        # the result, only how long it takes: on the real feed, about one second this way round and
        # about nine the other.
        held = {x["key"]: x for x in state.backlog(conn, found_listings)}
        by_tags, _ = filters.check_all(held.values(), (), company_key=_company_key)
        above = [held[e["key"]] for e in rank.rank(by_tags, company_key=_company_key, now=now)
                 if e["score"] >= floor]
        old_ok, _ = filters.check_all(above, exclusions, **match)
        swept = {v["key"] for v in old_ok}
        ok = ok + old_ok
    return rank.prioritize(rank.rank(ok, company_key=_company_key, now=now)), dropped, swept


def set_sweep(conn, floor):
    """Turn the backlog sweep on (a score floor) or off (None or ""). -> {"sweep_floor": float | None}

    Takes effect at the next prepare; the open batch is not touched. Raises ValueError for anything that
    is not a finite number."""
    if floor is None or (isinstance(floor, str) and not floor.strip()):
        value = None
    else:
        try:
            value = float(floor)
        except (TypeError, ValueError):
            raise ValueError("the backlog floor is a score, such as 8")
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("the backlog floor is a score, such as 8")
    state.set_sweep_floor(conn, value)
    return {"sweep_floor": state.sweep_floor(conn)}


def _is_closed(row):
    """True when the row's posting was last seen closed (see closed.py)."""
    return ((row.get("detail") or {}).get("closed") or {}).get("state") == "closed"


def _closed_days(row, today):
    """How many days the row's posting has been seen closed without a break; -1 when it is not closed."""
    rec = (row.get("detail") or {}).get("closed") or {}
    if rec.get("state") != "closed":
        return -1
    try:
        return (today - datetime.date.fromisoformat(rec.get("since") or rec.get("checked"))).days
    except (TypeError, ValueError):
        return 0


def _waiting_rows(rows):
    """The rows still waiting on him: shown, not red (unless kept), not at a full cap, not closed. These are
    what "N rows open" counts and what a report covers."""
    return [r for r in rows if r["status"] == "shown" and not (r.get("stance") or {}).get("blocked")
            and not r.get("capped") and not _is_closed(r)]


def _red_open(conn, rows, now=None):
    """The rows of `rows` still shown that are red (not kept), not at a full cap and not closed: the red rows
    he has not dealt with, which Prepare returns to the pool (his call, 2026-11-23). A red one at a full cap
    is retired and a closed one carried, as for any other row."""
    marks, capped = _marks(conn), _capped_now(conn, now)
    return [r for r in rows if r["status"] == "shown" and row_stance(r, marks)["blocked"]
            and not _cap_for(r["company"], capped) and not _is_closed(r)]


def _retire_blocked(conn, batch, rows, now=None, red=True):
    """Mark skipped the rows of `rows` he can no longer apply to: ones at a company whose cap filled up,
    ones whose posting has been closed for CLOSED_RETIRE_DAYS, and, when `red` is True, red ones (not kept),
    keeping why on each for the search box. -> the positions retired.

    `red` is True only for a discard, which skips every open row anyway. Either way _settle has already
    returned the open red rows to the pool (his call, 2026-11-23), so a red row still here is capped or
    closed: a discard retires it as red, an ordinary Prepare by its cap or by how long it has been closed."""
    if batch is None or not rows:
        return set()
    marks, capped, today = _marks(conn), _capped_now(conn, now), _today(now)
    gone = {}
    for r in rows:
        st = row_stance(r, marks)
        cap = _cap_for(r["company"], capped)
        if st["blocked"] and red:
            gone[r["position"]] = {"why": "not_eligible", "label": st["why"], "text": st["text"]}
        elif cap:
            gone[r["position"]] = {"why": "capped", "label": cap["text"], "text": ""}
        elif _closed_days(r, today) >= CLOSED_RETIRE_DAYS:
            rec = r["detail"]["closed"]
            gone[r["position"]] = {"why": "closed", "label": "closed since %s, last checked %s"
                                   % (rec.get("since") or rec["checked"], rec["checked"]), "text": rec["how"]}
    for pos, why in gone.items():
        state.set_row_detail(conn, batch["id"], pos, "retired", why)
    if gone:
        state.mark(conn, batch["id"], sorted(gone), "skipped")
    return set(gone)


def keep_row(conn, position, keep=True):
    """He disagrees with a red chip: count the row as one he can apply to (or undo that), so it counts toward
    the open rows and "applied through" covers it. Counted, it is an open row like any other at the next
    Prepare; not counted, it goes back to the pool then unless he skips it first. The chip stays red,
    with the evidence, so the decision is his and visible. -> the row's stance."""
    b = _require_open(conn)
    row = next((r for r in state.batch_rows(conn, b["id"]) if r["position"] == int(position)), None)
    if row is None:
        raise ValueError("no position %s in this batch" % position)
    state.set_row_detail(conn, b["id"], row["position"], "kept", bool(keep))
    row = next(r for r in state.batch_rows(conn, b["id"]) if r["position"] == int(position))
    return row_stance(row, _marks(conn))


def prepare(conn, n=20, fetch=True, now=None, opener=None, leftover="carry"):
    """Assemble the next batch. `leftover` says what happens to the open batch's unreported rows: one of
    LEFTOVER, as the module docstring describes. Anything else raises ValueError before anything is done.

    -> {"batch_id", "created", "rows", "carried", "added", "found", "requested", "short", "dropped",
        "feed", "seed_age", "seed_imported", "seed_file", "seed_problem", "verifier", "cutoff",
        "sweep_floor", "swept", "sweep_left", "leftover", "released", "back", "discarded", "red_released",
        "red_back"}

    rows      every row of the current batch, with status, in position order
    carried   how many came over unreported from the previous batch (they are first, in their old order)
    released  how many unreported rows went back to the pool. They are candidates like any other, so found
              and added count them; back is how many of them this batch took again on their score
    discarded how many unreported rows were skipped at his word
    red_released  how many red rows he had not dealt with went back to the pool, whatever he picked
    red_back      how many of them this batch took again on their score. Read again at this Prepare, they
                  show red again unless the posting changed
    found     eligible postings found this time: the new ones, plus the backlog ones a sweep lets in;
              added is how many of them fit under n
    sweep_floor  the backlog sweep's floor, None when no sweep is on
    swept     how many of `added` came from the backlog
    sweep_left   backlog postings at or above the floor that did not fit in this batch; 0 means the
                 sweep has nothing more to give
    short     fewer rows than requested. Not an error and never padded.
    dropped   the candidates the filters removed, each with its reason
    created   False when there was nothing new to add: the open batch (if any) is returned as it stands,
              so asking twice in a row does not mint a second identical batch
    """
    if leftover not in LEFTOVER:
        raise ValueError("the unreported rows can be %s, not %r" % (", ".join(LEFTOVER), leftover))
    now = int(now if now is not None else time.time())
    n = max(1, int(n))
    # Every prepare, not only the first: bootstrap sets the cutoff only when none is set, and re-reading
    # the seed is how a replaced exclusions.seed.json takes effect. Guarding this on the watermark meant
    # the seed was read once and never again.
    bootstrap(conn)

    found_listings, feed = _load_listings(fetch, opener)
    state.sync_seen(conn, found_listings, now=now)

    # Rows he has applied to outside the tab are reported first, so none of them is carried, released or
    # discarded (2026-11-13).
    _reconcile(conn, state.open_batch(conn))

    # His call on the open batch's unreported rows comes first, and every red row he has not dealt with goes
    # back to the pool with them (2026-11-23). An open row counts as pending in the exclusions, so a released
    # row has to be out of the open batch before those are drawn up.
    released, discarded, red = _settle(conn, state.open_batch(conn), leftover, now)
    exclusions = _exclusions(conn, now)
    ordered, dropped, swept_keys = _waiting(conn, found_listings, exclusions, now=now)

    current = state.open_batch(conn)
    carried = _unreported(conn, current)
    # One at a full cap or closed for CLOSED_RETIRE_DAYS leaves here, marked skipped with the reason kept, so
    # the search box can say why it went. The open red ones are back in the pool already (_settle, his call,
    # 2026-11-23). The rest carry over as before, but only the ones he can apply to count toward n: a posting
    # closed more recently, red or not, is carried along at the bottom without taking a new posting's place,
    # in case it reopens.
    gone = _retire_blocked(conn, current, carried, now, red=False)
    carried = [r for r in carried if r["position"] not in gone]
    marks = _marks(conn)
    behind = {r["position"] for r in carried if _is_closed(r) or row_stance(r, marks)["blocked"]}
    fresh = ordered[: max(0, n - len([r for r in carried if r["position"] not in behind]))]

    created = False
    if fresh:
        # Red and closed carried rows go last, after the new postings, so the numbers he reports "applied
        # through" run down the rows he can still apply to.
        returning = _released(conn, [e["key"] for e in fresh])
        rows = ([_carry(r) for r in carried if r["position"] not in behind]
                + [_row(e, backlog=e["key"] in swept_keys, back=returning.get(e["key"])) for e in fresh]
                + [_carry(r) for r in carried if r["position"] in behind])
        bid = state.create_batch(conn, rows, requested=n, now=now)
        if carried:
            # Only now does the old batch let go of them; done second so a crash in between duplicates
            # rows rather than losing them.
            state.mark(conn, current["id"], [r["position"] for r in carried], "carried")
        created = True
    else:
        bid = current["id"] if current else None

    out_rows = _view(conn, state.batch_rows(conn, bid)) if bid is not None else []
    live = _waiting_rows(out_rows)
    floor = state.sweep_floor(conn)
    swept = sum(1 for e in fresh if e["key"] in swept_keys)
    sweep_left = len(swept_keys) - swept
    gone = {r["listing_key"] for r in released}
    red_gone = {r["listing_key"] for r in red}
    choice = {"leftover": leftover, "released": len(released), "discarded": len(discarded),
              "back": sum(1 for e in fresh if e["key"] in gone),
              "red_released": len(red), "red_back": sum(1 for e in fresh if e["key"] in red_gone)}
    state.save_summary(conn, dict(choice, at=now, requested=n, found=len(ordered), added=len(fresh),
                                  carried=len(carried) if created else 0, created=created,
                                  feed_error=feed["error"], sweep_floor=floor, swept=swept,
                                  sweep_left=sweep_left))
    seed, imported, have_file, problem = _seed_status(conn, now)
    return {
        "batch_id": bid, "created": created, "rows": out_rows,
        "carried": len(carried) if created else 0,
        "added": len(fresh), "found": len(ordered), "requested": n, "short": len(live) < n,
        "dropped": [{"company": d["company"], "title": d["title"], "code": d["reasons"][0]["code"],
                     "text": d["reasons"][0]["text"]} for d in dropped],
        "feed": feed, "seed_age": seed, "seed_imported": imported, "seed_file": have_file,
        "seed_problem": problem, "verifier": _verifier_name(), "cutoff": state.watermark(conn),
        "sweep_floor": floor, "swept": swept, "sweep_left": sweep_left, **choice,
    }


def _feed_info(now):
    info = {"cached": False, "fetched_at": None, "checked_at": None, "age_hours": None}
    for name in listings.FEEDS:
        c = listings.cache_info(name, CACHE_DIR)
        info["cached"] = info["cached"] or c["cached"]
        for k in ("fetched_at", "checked_at"):
            if c[k] and (info[k] is None or c[k] > info[k]):
                info[k] = c[k]
    if info["checked_at"]:
        try:
            t = datetime.datetime.fromisoformat(info["checked_at"])
            info["age_hours"] = max(0, int((now - t.timestamp()) // 3600))
        except ValueError:
            pass
    return info


def _empty_status(now):
    return {"ready": False, "batch_id": None, "rows": [], "unreported": [], "last_batch": None,
            "last_prepare": None, "feed": _feed_info(now), "seed_age": None, "seed_stale": False,
            "seed_imported": False, "seed_file": os.path.exists(SEED_PATH),
            "letter_key": bool(env.get(KEY_NAME)), "letter_profile": os.path.exists(PROFILE_PATH),
            "letter_doc": letter_doc_path(), "letter_file": letter_file(),
            "seed_problem": _seed_problem(os.path.exists(SEED_PATH), False, False, None),
            "verifier": _verifier_name(), "key_name": KEY_NAME, "cutoff": None,
            "cutoff_date": DEFAULT_CUTOFF, "sweep_floor": None, "bans": [], "marks": [], "caps": []}


def status(now=None):
    """Everything the tab shows, read from disk. No fetch, no verification, and nothing is created: before
    the first prepare there is no database and this returns an empty payload the tab can still render.

    -> {"ready", "batch_id", "rows", "unreported", "last_batch", "last_prepare", "feed", "seed_age",
        "seed_stale", "seed_imported", "seed_file", "seed_problem", "verifier", "key_name", "cutoff",
        "cutoff_date", "sweep_floor", "bans"}
    """
    now = int(now if now is not None else time.time())
    if not os.path.exists(DB_PATH):
        return dict(_empty_status(now), bans=bans(None), marks=yellow_marks(None))
    conn = connect()
    try:
        out = _empty_status(now)
        b = state.open_batch(conn)
        rows = _view(conn, state.batch_rows(conn, b["id"])) if b else []
        last = state.last_batch(conn)
        seed, imported, have_file, problem = _seed_status(conn, now)
        cutoff = state.watermark(conn)
        out.update(
            ready=True, batch_id=b["id"] if b else None, rows=rows,
            unreported=[r["position"] for r in _waiting_rows(rows)],
            last_batch=({"batch_id": last["id"], "created_at": last["created_at"],
                         "closed_at": last["closed_at"]} if last else None),
            last_prepare=state.load_summary(conn), seed_age=seed,
            seed_stale=bool(seed and seed["days"] > SEED_STALE_DAYS),
            seed_imported=imported, seed_file=have_file, seed_problem=problem, cutoff=cutoff or None,
            sweep_floor=state.sweep_floor(conn), bans=bans(conn), marks=yellow_marks(conn),
            caps=cap_states(conn, now)["periodic"])
        if cutoff:
            out["cutoff_date"] = datetime.datetime.fromtimestamp(
                cutoff, datetime.timezone.utc).date().isoformat()
        return out
    finally:
        conn.close()


def unreported_count():
    """How many rows of the open batch are still waiting on him; 0 with no database. For the nav badge."""
    if not os.path.exists(DB_PATH):
        return 0
    conn = connect()
    try:
        b = state.open_batch(conn)
        if not b:
            return 0
        marks, capped = _marks(conn), _capped_now(conn)
        return len([r for r in _unreported(conn, b) if not _is_closed(r) and not row_stance(r, marks)["blocked"]
                    and not _cap_for(r["company"], capped)])
    finally:
        conn.close()


def open_batch(conn):
    """The current unfinished batch -> {"batch_id", "rows", "unreported"} or None."""
    b = state.open_batch(conn)
    if b is None:
        return None
    rows = _view(conn, state.batch_rows(conn, b["id"]))
    return {"batch_id": b["id"], "rows": rows,
            "unreported": [r["position"] for r in _waiting_rows(rows)]}


# ----------------------------------------------------------------------------
# reporting
# ----------------------------------------------------------------------------

def _require_open(conn):
    b = state.open_batch(conn)
    if b is None:
        raise ValueError("there is no open batch")
    return b


def report_through(conn, position):
    """ "Applied through 13": report every unreported row from 1 to `position` of the open batch.

    -> {"reported", "counted", "already_tracked", "daily", "remaining", "passed_over"}

    counted          applications this report is what counted (the daily counter went up by this much)
    already_tracked  rows whose tracker record already existed, e.g. the mail scan found the confirmation
                     first. Such a row still counts if nothing had counted it yet: counted is not "new".
    daily            the counter as of the last row that counted, or None if none did
    remaining        positions still unreported. They stay 'shown'; nothing is skipped on his behalf.
    passed_over      positions in range that were not reported because they are red (not kept), at a full
                     cap or closed: "through 13" reports only the rows he could apply to. They stay in the
                     list, a red one until he skips it or the next Prepare returns it to the pool.
    """
    b = _require_open(conn)
    rows = state.batch_rows(conn, b["id"])
    position = int(position)
    if not 1 <= position <= len(rows):
        raise ValueError("position %d is outside this batch (1-%d)" % (position, len(rows)))

    marks, capped = _marks(conn), _capped_now(conn)
    done, app_ids, passed = [], {}, []
    counted = already = 0
    daily = None
    try:
        for r in rows:
            if r["position"] > position or r["status"] != "shown":
                continue
            if _is_closed(r) or row_stance(r, marks)["blocked"] or _cap_for(r["company"], capped):
                passed.append(r["position"])
                continue
            res = report.report_applied(r["company"], r["title"], link=r["url"] or "")
            done.append(r["position"])
            app_ids[r["position"]] = res["app_id"]
            counted += 1 if res["counted"] else 0
            already += 0 if res["new"] else 1
            if res["daily"] is not None:
                daily = res["daily"]
    finally:
        if done:                # keep what did get reported even if a later row raised
            state.mark(conn, b["id"], done, "applied", app_ids=app_ids)
    left = [r["position"] for r in state.batch_rows(conn, b["id"]) if r["status"] == "shown"]
    return {"reported": len(done), "counted": counted, "already_tracked": already, "daily": daily,
            "remaining": left, "passed_over": passed}


def _named_applications():
    """[(app, company, roles)] for every tracker record whose mail or report names a role. A record with no
    role is left out: it cannot say which posting it was for."""
    out = []
    for a in tracker.load(APP_DIR)["apps"]:
        company = tracker.app_company(a)
        if not company or company == "?":
            continue
        roles = []
        own = tracker.app_role(a)
        if own:
            roles.append(own)
        for e in a.get("events") or []:
            r = (e.get("role") or "").strip()
            if len(tracker.role_tokens(r)) >= 2 and r not in roles:
                roles.append(r)
        if roles:
            out.append((a, company, roles))
    return out


def _reconcile(conn, b):
    """Report the open rows of batch `b` that the tracker shows he already applied to. -> [positions].

    Each one goes through report.report_applied with the record's own role and the day it was applied,
    so it joins that record instead of making a second one, and the daily counter counts it once, on the
    right day. Red, capped and closed rows are included: the application already happened."""
    if b is None:
        return []
    rows = [r for r in state.batch_rows(conn, b["id"]) if r["status"] == "shown"]
    if not rows:
        return []
    named = _named_applications()
    done, app_ids = [], {}
    try:
        for r in rows:
            for a, company, roles in named:
                if not tracker.same_company(company, r["company"]):
                    continue
                if not any(_same_role(r["title"], x) for x in roles):
                    continue
                res = report.report_applied(company, tracker.app_role(a) or roles[0],
                                            date=tracker.derive(a)["applied"], link=r["url"] or "")
                done.append(r["position"])
                app_ids[r["position"]] = res["app_id"]
                break
    finally:
        if done:
            state.mark(conn, b["id"], done, "applied", app_ids=app_ids)
    return done


def reconcile_applied():
    """After a mail scan: close the open batch's rows he has already applied to. -> [positions]. Never
    creates the jobs database."""
    def work(conn):
        return _reconcile(conn, state.open_batch(conn)) if conn is not None else []
    return _with_db(work)


def skip(conn, positions):
    """He passes on these rows. This, and only this, retires a listing he did not apply to."""
    b = _require_open(conn)
    live = {r["position"] for r in state.batch_rows(conn, b["id"]) if r["status"] == "shown"}
    todo = sorted(int(p) for p in positions if int(p) in live)
    state.mark(conn, b["id"], todo, "skipped")
    return {"skipped": todo}


def close_batch(conn):
    """Mark every unreported row of the open batch skipped. -> {"skipped": [positions]}; no-op if none."""
    b = state.open_batch(conn)
    if b is None:
        return {"skipped": []}
    return skip(conn, [r["position"] for r in _unreported(conn, b)])


# ----------------------------------------------------------------------------
# reading the postings: pay, the work-authorization line, the skills to enter
# ----------------------------------------------------------------------------

def _stance_record(page):
    """What a fetched posting page says about work authorization, as it is kept on a row under
    "workauth": workauth.stance's answer plus "read". stance is gray, kind None and text "" when the page
    says nothing; read is "page", or "unreadable" for a page that could not be read."""
    readable = bool(page.get("readable"))
    found = workauth.stance(page.get("text") or "") if readable else workauth.stance("")
    return {"stance": found["stance"], "kind": found["kind"], "text": found["text"],
            "evidence": found["evidence"], "read": "page" if readable else "unreadable"}


def _keep_page(conn, batch_id, row, page, profile):
    """Store on a row what a fetched posting page says beside its pay: the sentence, if there is one,
    that closes the role to someone who needs work authorization, and for a Workday or Oracle application
    the skills to type into its form. An unreadable page is recorded as unreadable, so it is tried again,
    but it never replaces what an earlier fetch of the same posting did read."""
    readable = bool(page.get("readable"))
    text = (page.get("text") or "") if readable else ""
    read_from = "page" if readable else "unreadable"
    had = row["detail"] or {}

    def keep(name, value):
        if readable or (had.get(name) or {}).get("read") != "page":
            state.set_row_detail(conn, batch_id, row["position"], name, value)

    keep("workauth", _stance_record(page))
    if skills.form_of(row["url"]):
        got = _skills_for(row, text, read_from, profile)
        if got is not None:
            keep("skills", got)


def _unread(row, profile):
    """True when an open row's page still has something to give beside pay: nobody has read its
    work-authorization line (not this module by pattern, not a verifier), or it is a Workday or Oracle row
    whose skills have not been set against the posting. Without a resume file there are no skills to set."""
    d = row["detail"] or {}
    if not row["url"]:
        return False
    if (d.get("workauth") or {}).get("read") != "page" and not (d.get("verdict") or {}).get("readable"):
        return True
    return (profile is not None and skills.form_of(row["url"]) is not None
            and (d.get("skills") or {}).get("read") != "page")


def _check_closed(url, page):
    """closed.check for one row; a module-level function so tests can stand in for the network."""
    return closed.check(url, page=page)


def _safe_check(check, url, page):
    try:
        return check(url, page)
    except Exception as e:                         # noqa: BLE001 - a failed check is "unknown", never a crash
        return {"state": "unknown", "how": "could not ask: %s" % type(e).__name__,
                "checked": datetime.date.today().isoformat()}


def _keep_closed(conn, batch_id, row, st):
    """Store what a check found on the row under "closed": {"state", "how", "checked", "since"}.

    since  the first check in a row of checks that found it closed, so the tab can tell a posting that
           closed today from one that has been closed for weeks; None while it is open
    An "unknown" answer (the site did not answer, or nothing tells) changes nothing: what an earlier check
    knew stands. -> True when the row is closed now."""
    had = (row.get("detail") or {}).get("closed") or {}
    if st["state"] == "unknown":
        return had.get("state") == "closed"
    rec = {"state": st["state"], "how": st["how"], "checked": st["checked"], "since": None}
    if st["state"] == "closed":
        rec["since"] = had.get("since") if had.get("state") == "closed" and had.get("since") else st["checked"]
    state.set_row_detail(conn, batch_id, row["position"], "closed", rec)
    return st["state"] == "closed"


def read_postings(conn, fetch=None, progress=None, check=None, pages=None):
    """Read each open row's posting once and keep what it says: the pay, the work-authorization line,
    and for a Workday or Oracle row the skills to enter.

    -> {"rows", "posting", "estimate", "fetched", "unreadable", "closed"}

    rows        open rows looked at
    closed      of those, how many are closed now (closed.py asked their ATS, or read their page)
    posting     how many now show the posting's pay figure
    estimate    how many show our estimate: the posting gave no figure, or one that does not hold up
    fetched     pages fetched by this call
    unreadable  of those, how many could not be read; they keep what they had and are tried again next
                time

    Pay is settled in this order, stopping at the first that gives a figure that holds up: the figure
    the row already has from the posting; the pay line of its verdict, if he has had it verified; the
    posting page, fetched here and read by pattern. A page that was read and had nothing usable is not
    fetched again for pay.

    A page is fetched when the row's pay still needs it, or when it has not been read yet for the other
    two things (_unread). One fetch serves all three. No key is used and no model is called.

    Every open row is also asked whether its posting is still open (closed.py): with its page when the
    page is read anyway, else through its ATS's public API, else by fetching the page for that alone.

    `fetch(url)` -> a verify.page_text result, and `check(url, page)` -> a closed.check result; both
    injectable for tests. `progress(done, total)` is called as each page comes back. Pages are fetched a
    few at a time on threads; the database is only touched from the caller's thread. `pages`, a dict when
    given, collects {url: page} for every page fetched here, so check_postings can hand the verifier the
    same pages instead of fetching them a second time.
    """
    out = {"rows": 0, "posting": 0, "estimate": 0, "fetched": 0, "unreadable": 0, "closed": 0}
    b = state.open_batch(conn)
    if b is None:
        return out
    fetch = fetch or (lambda url: verify.page_text(url, timeout=PAY_FETCH_TIMEOUT))
    check = check or _check_closed
    profile = _profile()

    def settle(row, got):
        state.set_row_detail(conn, b["id"], row["position"], "pay", got)
        out[got["source"]] += 1

    todo = []                                      # (row, whether its pay is waiting on the page)
    rest = []                                      # rows whose page is not needed: only asked if still open
    for r in _unreported(conn, b):
        out["rows"] += 1
        d = r["detail"] or {}
        have = d.get("pay") or {}
        wants_pay = False
        if have.get("source") == "posting":
            out["posting"] += 1
        else:
            line = (d.get("verdict") or {}).get("pay")
            got = _pay(r["company"], d.get("track"), r["city"], line, "verifier", strict=False) if line else None
            if got and got["source"] == "posting":
                settle(r, got)
            elif have.get("read") == "page" or not r["url"]:
                if have:
                    out["estimate"] += 1
                else:                              # a row from before rows carried pay, with no link
                    settle(r, _pay(r["company"], d.get("track"), r["city"]))
            else:
                wants_pay = True
        if wants_pay or _unread(r, profile):
            todo.append((r, wants_pay))
        elif r["url"]:
            rest.append(r)
    if not todo and not rest:
        return out

    def one(row, wants_pay):
        # wants_pay None: the page is not needed, only whether the posting is still open.
        page = None
        if wants_pay is not None:
            try:
                page = fetch(row["url"])
            except Exception as e:                 # noqa: BLE001 - one bad page must not cost the rest
                page = {"readable": False, "text": "", "error": "%s: %s" % (type(e).__name__, e)}
        return row, wants_pay, page, _safe_check(check, row["url"], page)

    # Every open row is asked whether its posting is still open, at every Prepare: a closed one stops
    # counting, and one that reopens comes back. A row whose page is read anyway is asked with that page
    # (closed.py reads its words; for a known ATS it asks the ATS); the rest only ask their ATS.
    with concurrent.futures.ThreadPoolExecutor(max_workers=PAY_WORKERS) as pool:
        jobs_ = [pool.submit(one, r, w) for r, w in todo] + [pool.submit(one, r, None) for r in rest]
        for fut in concurrent.futures.as_completed(jobs_):
            row, wants_pay, page, st = fut.result()
            if _keep_closed(conn, b["id"], row, st):
                out["closed"] += 1
            if wants_pay is None:
                continue
            if pages is not None:
                pages[row["url"]] = page
            track = (row["detail"] or {}).get("track")
            readable = bool(page.get("readable"))
            out["fetched"] += 1
            if not readable:
                out["unreadable"] += 1
            if wants_pay:
                settle(row, _pay(row["company"], track, row["city"], page.get("text") if readable else None,
                                 "page" if readable else "unreadable"))
            _keep_page(conn, b["id"], row, page, profile)
            if progress:
                progress(out["fetched"], len(todo))
    return out


# The name it had while pay was all it read. The pay tests, and anything written against them, use it.
read_pay = read_postings


def check_row(conn, position, check=None):
    """Ask again whether one row's posting is open, when he opens the row. -> {"closed", "changed"}

    closed   the row's record as it now stands ({"state", "how", "checked", "since"}), or the unknown
             answer when nothing could tell and nothing was known before
    changed  True when the answer moved the row between open and closed
    Works on any row of the open batch, so a closed one can come back. `check` is injectable for tests."""
    b = _require_open(conn)
    row = _batch_row(conn, b, position)
    before = _is_closed(row)
    st = _safe_check(check or _check_closed, row["url"], None)
    now_closed = _keep_closed(conn, b["id"], row, st)
    rec = (_batch_row(conn, b, position)["detail"] or {}).get("closed") or st
    return {"closed": rec, "changed": before != now_closed}


def _batch_row(conn, b, position):
    row = next((r for r in state.batch_rows(conn, b["id"]) if r["position"] == int(position)), None)
    if row is None:
        raise ValueError("no position %s in this batch" % position)
    return row


def read_applied(conn, fetch=None, progress=None):
    """Read, once, the posting behind each application reported from this tab whose work-authorization
    line nobody has looked for: rows he applied to before read_postings kept that line, and never had
    verified.

    -> {"rows", "fetched", "unreadable"}
       rows        applied rows that needed it, all of which are fetched by this call
       unreadable  of those, how many could not be read

    A rejection can only be held against a posting whose words are known (_row_stance), and for these
    rows they are not. Each is asked a single time whatever comes back: a posting applied to weeks ago
    that cannot be read now has usually been taken down, and asking at every Prepare would not bring it
    back. No key is used and no model is called. `fetch` and `progress` are as in read_postings.
    """
    def asked(detail):
        d = detail or {}
        return bool((d.get("workauth") or {}).get("read")) or bool((d.get("verdict") or {}).get("readable"))

    todo = [r for r in state.applied_rows(conn) if r["url"] and not asked(r["detail"])]
    out = {"rows": len(todo), "fetched": 0, "unreadable": 0}
    if not todo:
        return out
    fetch = fetch or (lambda url: verify.page_text(url, timeout=PAY_FETCH_TIMEOUT))

    def one(row):
        try:
            return row, fetch(row["url"])
        except Exception as e:                     # noqa: BLE001 - one bad page must not cost the rest
            return row, {"readable": False, "text": "", "error": "%s: %s" % (type(e).__name__, e)}

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(PAY_WORKERS, len(todo))) as pool:
        for fut in concurrent.futures.as_completed([pool.submit(one, r) for r in todo]):
            row, page = fut.result()
            record = _stance_record(page)
            state.set_row_detail(conn, row["batch_id"], row["position"], "workauth", record)
            out["fetched"] += 1
            if record["read"] != "page":
                out["unreadable"] += 1
            if progress:
                progress(out["fetched"], len(todo))
    return out


# ----------------------------------------------------------------------------
# verification: every open row at Prepare, and one row again when he asks
# ----------------------------------------------------------------------------

def _to_check(row, marks):
    """True when an open row still needs the verifier: it has a link and no answer yet (verify.answered),
    and it is not red already. A row its own posting or a company-wide rule already rules out is red
    whatever the verifier says, since the most severe finding decides, so it is not paid for."""
    d = row["detail"] or {}
    if row["status"] != "shown" or not row["url"] or verify.answered(d.get("verdict")):
        return False
    return row_stance(row, marks)["stance"] != "red"


def check_postings(conn, fetch=None, transport=None, progress=None, pages=None):
    """Have the verifier read every open row that has no answer yet, so each row shows where it stands
    (sponsors, no sponsorship, not eligible) before he opens anything. Prepare runs this right after
    read_postings (his call, 2026-11-06).

    -> {"verifier", "rows", "checked", "failed", "stances", "error"}

    rows      open rows that needed the verifier
    checked   of those, how many now have its answer (from the cache or a call)
    failed    how many do not: the page could not be read, or the call failed. They keep what the page said
              by pattern, and the next Prepare reads them again.
    stances   {stance: how many rows show it now}, over the open rows that are not closed
    error     the first exception a row raised, or None; the other rows are read all the same

    A row already answered is left alone (a carried row brings its answer along), and so is one that is red
    already. Nothing here changes a row's status: a red row stays in the list until he skips it or the
    next Prepare returns it to the pool. With no key nothing is fetched and nothing is paid for, and the rows
    keep what read_postings found.

    `pages` is the {url: page} read_postings fetched in this Prepare. A page it read is used as it is; one it
    could not read, or did not fetch, is fetched again with the verifier's own, longer wait, which is the
    second chance opening the row used to give a slow page. `fetch` and `transport` are injectable for
    tests, and progress(done, total) is called as each row is done. The verifier reads a few rows at a time
    on threads. Each thread keeps the verdict cache through a connection of its own (a SQLite connection
    must not cross threads), and the rows are written only from the caller's thread.
    """
    out = {"verifier": _verifier_name(), "rows": 0, "checked": 0, "failed": 0, "stances": {}, "error": None}
    b = state.open_batch(conn)
    if b is None:
        return out
    key = env.get(KEY_NAME)
    marks = _marks(conn)
    todo = [r for r in _unreported(conn, b) if _to_check(r, marks)] if key else []
    out["rows"] = len(todo)
    if todo:
        verifier = verify.LLMVerifier(key, transport=transport)
        fetch = fetch or verify.page_text
        have = {url: page for url, page in (pages or {}).items() if page and page.get("readable")}
        profile = _profile()

        def one(row):
            fetched = []                    # a page this row needed that read_postings did not fetch

            def page_of(url):
                if url in have:
                    return have[url]
                try:
                    page = fetch(url)
                except Exception as e:      # noqa: BLE001 - one bad page must not cost the rest
                    page = {"readable": False, "text": "", "error": "%s: %s" % (type(e).__name__, e)}
                fetched.append(page)
                return page

            try:
                with contextlib.closing(connect()) as c:
                    v = verify.verify(
                        {"url": row["url"], "company": row["company"], "title": row["title"], "city": row["city"]},
                        verifier,
                        lambda h, name: state.get_verdict(c, h, name),
                        lambda h, name, verdict, url: state.put_verdict(c, h, name, verdict, url=url),
                        fetch=page_of)
            except Exception as e:          # noqa: BLE001 - one row's trouble must not cost the rest
                return row, None, None, "%s: %s" % (type(e).__name__, e)
            return row, v, (fetched[-1] if fetched else None), None

        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(CHECK_WORKERS, len(todo))) as pool:
            for fut in concurrent.futures.as_completed([pool.submit(one, r) for r in todo]):
                row, v, page, error = fut.result()
                done += 1
                if v is None:
                    out["failed"] += 1
                    out["error"] = out["error"] or error
                else:
                    # Stored even when it is not an answer: the row's detail then says why (an unreadable
                    # page, a failed call), and verify.answered() still sends it back to the next Prepare.
                    state.set_row_detail(conn, b["id"], row["position"], "verdict", v)
                    if page is not None:
                        _keep_page(conn, b["id"], row, page, profile)
                    if v.get("pay"):
                        # The verifier read the whole posting, so its figure replaces one found by pattern.
                        got = _pay(row["company"], (row["detail"] or {}).get("track"), row["city"], v["pay"],
                                   "verifier", strict=False)
                        if got["source"] == "posting":
                            state.set_row_detail(conn, b["id"], row["position"], "pay", got)
                    if verify.answered(v):
                        out["checked"] += 1
                    else:
                        out["failed"] += 1
                if progress:
                    progress(done, len(todo))

    for r in _unreported(conn, b):
        if not _is_closed(r):
            st = row_stance(r, marks)["stance"]
            out["stances"][st] = out["stances"].get(st, 0) + 1
    return out


def verify_row(conn, position, fetch=None, transport=None, check=None):
    """Have the verifier read one row of the open batch again, when he presses Verify. Prepare reads every
    row (check_postings), and opening a row reads nothing. The verdict is stored on the row and returned.

    No key: the row is marked unverified and nothing is fetched or paid for. Either way the row is asked
    again whether its posting is open (with the page the verifier read, when there is one). `fetch`,
    `transport` and `check` are injectable for tests.
    """
    b = _require_open(conn)
    row = next((r for r in state.batch_rows(conn, b["id"]) if r["position"] == int(position)), None)
    if row is None:
        raise ValueError("no position %s in this batch" % position)
    key = env.get(KEY_NAME)
    seen = []                           # the page the verifier is given, to read the rest off it below
    if not key:
        v = verify.NullVerifier().verify(row, "")
        v.update(summary="Not verified: no %s in .env." % KEY_NAME, page_hash=None, cached=False,
                 readable=None, error=None)
    else:

        def fetch_and_keep(url):
            seen.append((fetch or verify.page_text)(url))
            return seen[-1]

        verifier = verify.LLMVerifier(key, transport=transport)
        v = verify.verify(
            {"url": row["url"], "company": row["company"], "title": row["title"], "city": row["city"]},
            verifier,
            lambda h, name: state.get_verdict(conn, h, name),
            lambda h, name, verdict, url: state.put_verdict(conn, h, name, verdict, url=url),
            fetch=fetch_and_keep)
        if seen:
            _keep_page(conn, b["id"], row, seen[-1], _profile())
    _keep_closed(conn, b["id"], row, _safe_check(check or _check_closed, row["url"], seen[-1] if seen else None))
    state.set_row_detail(conn, b["id"], row["position"], "verdict", v)
    if v.get("pay"):
        # The verifier read the whole posting, so its figure replaces one found by pattern or estimated.
        got = _pay(row["company"], (row["detail"] or {}).get("track"), row["city"], v["pay"], "verifier",
                   strict=False)
        if got["source"] == "posting":
            state.set_row_detail(conn, b["id"], row["position"], "pay", got)
    return v


def skills_row(conn, position, fetch=None, check=None):
    """Read one Workday or Oracle row's posting for the skills to enter, when he opens the row and the list has
    not been set against the posting yet. -> the skills dict now on the row (see skills.recommend).

    One page fetch, no key, no model. What else the page says is kept too, exactly as read_postings
    keeps it, and whether the posting is still open. `fetch` and `check` are injectable for tests."""
    b = _require_open(conn)
    row = next((r for r in state.batch_rows(conn, b["id"]) if r["position"] == int(position)), None)
    if row is None:
        raise ValueError("no position %s in this batch" % position)
    if not skills.form_of(row["url"]):
        raise ValueError("row %s is not a Workday or Oracle application, so there is no Skills box"
                         % position)
    profile = _profile()
    if profile is None:
        raise ValueError("no jobs-data/%s, so there are no skills to take from your resume"
                         % letter.PROFILE_NAME)
    page = (fetch or verify.page_text)(row["url"])
    _keep_page(conn, b["id"], row, page, profile)
    _keep_closed(conn, b["id"], row, _safe_check(check or _check_closed, row["url"], page))
    row = next(r for r in state.batch_rows(conn, b["id"]) if r["position"] == int(position))
    return row["detail"]["skills"]


# ----------------------------------------------------------------------------
# cover letters
# ----------------------------------------------------------------------------

def write_letter(conn, position, fetch=None, transport=None):
    """Draft a cover letter for one row, grounded in the resume variant the ranker picked for it.

    -> the letter dict from letter.Writer, stored on the row so it survives a carry-over and a restart.

    Refuses rather than guessing: without a key there is nothing to call, and without resume.json there
    is nothing to ground on, and a letter that invents a job is worse than no letter. `fetch` and
    `transport` are injectable for tests.
    """
    b = _require_open(conn)
    row = next((r for r in state.batch_rows(conn, b["id"]) if r["position"] == int(position)), None)
    if row is None:
        raise ValueError("no position %s in this batch" % position)
    key = env.get(KEY_NAME)
    if not key:
        raise ValueError("cover letters need %s in ~/.config/today/.env" % KEY_NAME)
    profile = letter.load_profile(PROFILE_PATH)
    if profile is None:
        raise ValueError("no jobs-data/%s, so there is nothing to ground the letter in"
                         % letter.PROFILE_NAME)

    page = (fetch or verify.page_text)(row["url"] or "")
    out = letter.Writer(key, transport=transport).write(
        {"company": row["company"], "title": row["title"], "city": row["city"], "url": row["url"]},
        page.get("text") or "", profile, row["resume"] or "SWE")
    out["readable"] = bool(page.get("readable"))
    if not out["readable"] and not out["error"]:
        # The posting itself could not be read, so the letter rests on the resume and the row alone.
        out["problems"] = list(out["problems"]) + ["the posting page could not be read, so nothing in "
                                                   "this draft comes from the posting itself"]
    state.set_row_detail(conn, b["id"], row["position"], "letter", out)
    return out


def letter_doc_path():
    return os.path.expanduser(env.get("TODAY_LETTER_DOC", "").strip() or DEFAULT_LETTER_DOC)


@functools.lru_cache(maxsize=1)
def _window_programs():
    """(the app, the program inside it) that run this window, as macOS's privacy settings list them: the
    Today.app bundle install-gui.sh builds, and the Python it starts. The Python is the binary actually
    running now (ps says which), shown as its .app bundle when it is inside one: a framework build runs
    GUI code from Python.app, and that is the program the Files and Folders list names."""
    app = os.path.expanduser("~/Applications/Today.app")
    exe = os.path.realpath(sys.executable)
    try:
        ran = subprocess.run(["ps", "-o", "comm=", "-p", str(os.getpid())], capture_output=True, text=True,
                             timeout=5).stdout.strip()
        if ran.startswith("/"):
            exe = ran
    except (OSError, subprocess.SubprocessError):
        pass
    m = re.match(r"^(.*?\.app)/Contents/MacOS/", exe)
    return app, (m.group(1) if m else exe)


def _blocked_text(path, copy):
    app, python = _window_programs()
    return ("macOS did not let the Today window write %s. The letter is saved in %s. To fix it: System "
            "Settings > Privacy & Security > Files and Folders, find Today (or Python) and turn on "
            "Documents Folder. If neither is listed: Privacy & Security > Full Disk Access, click +, add %s, "
            "and if saving still fails add %s too. Then quit and reopen Today."
            % (_tilde(path), _tilde(copy) if copy else "nowhere else", _tilde(app), python))


def _tilde(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path and path.startswith(home + os.sep) else path


def letter_file():
    """Whether "Save to document" can write the letter file now -> {"state", "path", "text"}.

    state  "ready": it is there and can be read; "blocked": macOS (or the file's permissions) refuses;
           "missing": the file is not there yet (the first save makes it from a blank document), or its
           folder is not there (a save would fail; every letter still goes to letters/)
    Reading the file is the test, because macOS's privacy settings guard reading and writing alike and
    os.access does not know about them. The first such read can make macOS ask him, which is the fix."""
    path = letter_doc_path()
    folder = os.path.dirname(path)
    out = {"state": "ready", "path": path, "text": ""}
    try:
        os.stat(folder)
        with open(path, "rb"):
            pass
        if not os.access(path, os.W_OK):
            out.update(state="blocked", text="the file is read-only")
    except FileNotFoundError:
        if os.path.exists(folder):
            out.update(state="missing", text="the first save makes it from a blank document")
        else:
            out.update(state="missing", text="there is no folder %s" % _tilde(folder))
    except PermissionError:
        out.update(state="blocked", text=_blocked_text(path, LETTERS_DIR))
    except OSError as e:
        out.update(state="blocked", text="%s: %s" % (type(e).__name__, e))
    return out


def _copy_name(row):
    """letters/<date> <company> - <title>.docx, safe to use as a file name on any system."""
    raw = "%s %s - %s" % (datetime.date.today().isoformat(), row["company"], row["title"])
    clean = re.sub(r"[^\w .,&()+-]+", " ", raw)
    return " ".join(clean.split())[:120] + ".docx"


def save_letter(conn, position):
    """Write the letter already drafted for this row into the document, and a copy into letters/.

    -> {"path", "paragraphs", "copy", "saved", "problem"}
       saved    True when the document itself was written
       copy     the copy in ~/.config/today/letters/, written first, every time
       problem  why the document was not written (macOS refused, with the fix; or there is no folder)

    Only ever writes a draft that exists: drafting costs money and a page fetch, so this does not
    quietly make one. Overwrites the document, which is the point, and does it atomically.
    """
    b = _require_open(conn)
    row = next((r for r in state.batch_rows(conn, b["id"]) if r["position"] == int(position)), None)
    if row is None:
        raise ValueError("no position %s in this batch" % position)
    draft = (row.get("detail") or {}).get("letter") or {}
    if not (draft.get("text") or "").strip():
        raise ValueError("draft the letter first")
    os.makedirs(LETTERS_DIR, exist_ok=True)
    copy = os.path.join(LETTERS_DIR, _copy_name(row))
    docxout.write(copy, draft["text"])
    path = letter_doc_path()
    out = {"path": path, "paragraphs": 0, "copy": copy, "saved": False, "problem": None}
    try:
        out["paragraphs"] = len(docxout.write(path, draft["text"]))
        out["saved"] = True
    except PermissionError:
        out["problem"] = _blocked_text(path, copy)
    except ValueError as e:
        out["problem"] = "%s. The letter is saved in %s." % (e, _tilde(copy))
    state.set_row_detail(conn, b["id"], row["position"], "letter",
                         dict(draft, saved_to=path if out["saved"] else None, saved_copy=copy,
                              saved_paragraphs=out["paragraphs"], save_problem=out["problem"]))
    return out


def letter_ready():
    """(has_key, has_profile) -- what the tab needs to know before offering the button."""
    return bool(env.get(KEY_NAME)), letter.load_profile(PROFILE_PATH) is not None


# ----------------------------------------------------------------------------
# "why isn't X here?"
# ----------------------------------------------------------------------------

def why_dropped(conn, company):
    """Every live posting at `company` and why it is or is not in front of him. Reads the cached feed; no
    network. -> list of {"company", "title", "status", "text", "reasons"}

    status: shown | excluded | backlog | waiting | not_in_feed
    """
    q = (company or "").strip()
    if not q:
        return []
    all_listings = listings.load(CACHE_DIR, company_key=_company_key)
    mine = [x for x in all_listings
            if tracker.same_company(q, x["company"]) or q.casefold() in x["company"].casefold()]
    if not mine:
        return [{"company": q, "title": "", "status": "not_in_feed", "reasons": [],
                 "text": "No live posting for %s in the feed." % q}]

    exclusions = _exclusions(conn)
    marks = _marks(conn)
    history = {}
    for h in state.shown_history(conn, [x["key"] for x in mine]):
        history[h["listing_key"]] = h            # the latest showing wins
    cutoff = state.watermark(conn)
    floor = state.sweep_floor(conn)
    waiting, _, swept_keys = _waiting(conn, all_listings, exclusions)
    place = {e["key"]: i for i, e in enumerate(waiting, 1)}

    out = []
    for x in mine:
        item = {"company": x["company"], "title": x["title"], "reasons": []}
        h = history.get(x["key"])
        if h is not None and h["status"] != "released":
            word = {"shown": "is in batch %d at position %d, not yet reported",
                    "applied": "was in batch %d at position %d; you applied",
                    "skipped": "was in batch %d at position %d; you skipped it",
                    "carried": "was in batch %d at position %d and carried forward"}[h["status"]]
            text = ("It " + word + ".") % (h["batch_id"], h["position"])
            shut = (h.get("detail") or {}).get("closed") or {}
            if h["status"] == "shown" and shut.get("state") == "closed":
                text += " The posting looks closed (checked %s: %s), so it does not count." % (
                    shut.get("checked"), shut.get("how"))
            elif h["status"] == "shown":
                st = row_stance(h, marks)
                if st["blocked"]:
                    why = re.sub(r"^not eligible(?: at this company)?:\s*", "", st["why"])
                    text += (" It is not eligible (%s), so it does not count and a report passes over it. It "
                             "stays in the list until you skip it or the next Prepare returns it to the pool."
                             % why)
            retired = (h.get("detail") or {}).get("retired") or {}
            if h["status"] == "skipped" and retired.get("why") == "not_eligible":
                text = ("It was in batch %d at position %d and was taken out as not eligible: %s%s."
                        % (h["batch_id"], h["position"], retired.get("label") or "red",
                           (' ("%s")' % retired["text"]) if retired.get("text") else ""))
            elif h["status"] == "skipped" and retired.get("why") == "capped":
                text = ("It was in batch %d at position %d and was taken out when the company's cap filled (%s)."
                        % (h["batch_id"], h["position"], retired.get("label") or "cap"))
            elif h["status"] == "skipped" and retired.get("why") == "closed":
                text = ("It was in batch %d at position %d and was taken out because the posting closed (%s)."
                        % (h["batch_id"], h["position"], retired.get("label") or "checked"))
            item.update(status="shown", text=text)
            out.append(item)
            continue
        # A carried-over or self-pending row would otherwise "exclude" itself; history handled those above.
        # A released one is a candidate again, so it is judged like any other, with where it went said first.
        back = ("It went back to the pool from batch %d. " % h["batch_id"]) if h is not None else ""
        st = row_stance(h, marks) if h is not None else None
        red = bool(st and st["blocked"])
        if red:
            # Returned as red (2026-11-23): a candidate again, but what its posting said still stands.
            why = re.sub(r"^not eligible(?: at this company)?:\s*", "", st["why"])
            back = "It went back to the pool from batch %d as not eligible (%s). " % (h["batch_id"], why)
        v = filters.check(x, exclusions, company_key=_company_key, role_match=_same_role,
                          company_match=tracker.same_company)
        if not v["ok"]:
            item.update(status="excluded", reasons=v["reasons"], text=v["reasons"][0]["text"])
        else:
            seen = state.first_seen(conn, x["ids"])
            newest = max(seen.values()) if seen else 0
            if x["key"] in swept_keys:
                item.update(status="waiting",
                            text="From before the cutoff, let in by the backlog sweep: number %d of %d "
                                 "waiting." % (place[x["key"]], len(waiting)))
            elif newest <= cutoff:
                day = datetime.datetime.fromtimestamp(cutoff, datetime.timezone.utc).date().isoformat()
                text = "Posted on or before %s, the date you had screened up to." % day
                if floor is not None:
                    points = rank.score(v, company_key=_company_key)["score"]
                    text += " It scores %g, below the backlog sweep's floor of %g." % (points, floor)
                item.update(status="backlog", text=text)
            else:
                if red:
                    text = "If it ranks again, it comes back and is read again: number %d of %d waiting."
                elif back:
                    text = "Eligible again: number %d of %d waiting."
                else:
                    text = "Eligible and not shown yet: number %d of %d waiting."
                item.update(status="waiting", text=text % (place.get(x["key"], 0), len(waiting)))
        item["text"] = back + item["text"]
        out.append(item)
    return out

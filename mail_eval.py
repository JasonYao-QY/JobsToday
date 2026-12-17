# -*- coding: utf-8 -*-
"""How well the mail scan reads job mail, measured on a labeled corpus of real messages.

    python3 mail_eval.py [corpus.jsonl] [--ai] [--show N] [--json]

The corpus is private (his own mail) and lives in the data folder, never in the repository:
~/.config/today/jobs-data/mailcases/corpus.jsonl, one message per line with what a careful reader says it
is: {"id", "subject", "from", "date" (UTC), "body", "kind", "company", "role", "due" (ISO with offset, or
null), "flags", "unsure", "note"}.

Each message goes through the same code a scan uses (mail.read_one), and this prints:
  - a confusion matrix of the kind (applied / oa / oa_done / interview / rejection / offer / other)
  - the misses that matter: an OA, an interview or a rejection read as anything else
  - deadline accuracy on the OA and interview mail whose label has a deadline, to the minute, plus
    deadlines it invented where the mail states none
  - company and role errors, company compared the tolerant way the tracker compares names
--ai also asks the model about the ambiguous mail, as a scan with a key does (mailai.py; needs
TODAY_LLM_KEY and the network, and caches its answers by message id).

Dates are read on his clock (America/New_York unless TZ says otherwise), as the scan reads them on his Mac.
"""

import datetime as dt
import json
import os
import sys
import time

import mail
import tracker
from store import APP_DIR

KINDS = ["applied", "oa", "oa_done", "interview", "rejection", "offer", "other"]
MUST_NOT_MISS = ("oa", "interview", "rejection")
DEFAULT_CORPUS = os.path.join(APP_DIR, "jobs-data", "mailcases", "corpus.jsonl")


def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def header(case):
    """The header dict mail.fetch_headers would build. Most corpus cases keep the sender's address only, so
    their display name is empty here; a case may carry one ("from_name") when the name is what it tests (a
    recruiter writing under her own name)."""
    sent = dt.datetime.fromisoformat(case["date"].replace("Z", "+00:00"))
    return {"uid": b"0", "subject": mail.clean_subject(case["subject"]), "reply": mail.is_reply(case["subject"]),
            "from_name": case.get("from_name") or "",
            "from_addr": case["from"].lower(), "date": sent.astimezone().date().isoformat(),
            "sent": sent.isoformat(), "msgid": "<%s@corpus>" % case["id"], "unsub": "unsub" in case["flags"]}


def body(case):
    """The body as mail.body_text leaves it: runs of spaces collapsed, blank lines dropped."""
    return mail.tidy_text(case["body"])


def expected_kind(case):
    return case["kind"]


def predicted_kind(item):
    """What the scan made of it, in the corpus's terms. Mail the scan drops, an "important" flag and an
    expiry notice (which only closes an assessment) are all "other"."""
    if item is None:
        return "other"
    k = item["kind"]
    return k if k in KINDS else "other"


def when(due):
    """An item's due ("YYYY-MM-DD HH:MM" or "YYYY-MM-DD", his local time) -> aware datetime, or None. A day
    with no time is the end of that day, as the deadlines slice shows it."""
    if not due:
        return None
    try:
        if len(due) == 10:
            d = dt.datetime.fromisoformat(due + " 23:59")
        else:
            d = dt.datetime.fromisoformat(due[:16])
    except ValueError:
        return None
    return d.astimezone() if d.tzinfo is None else d


def labeled(due):
    return dt.datetime.fromisoformat(due.replace("Z", "+00:00")) if due else None


def read(hd, text, ai=None):
    """mail.read_one, or what a scan did before that existed (so the code from before a change can be
    measured with this same file)."""
    if hasattr(mail, "read_one"):
        return mail.read_one("eval@example.test", hd, text, auth=None, ai=ai)
    kind, platform = mail.classify(hd, text)
    return mail.make_item("eval@example.test", hd, text, kind, platform, auth=None) if kind else None


def role_right(got, want):
    """The same role: the same words once the tracker's filler is dropped, give or take one word."""
    if " ".join(got.lower().split()) == " ".join(want.lower().split()):
        return True
    extra = tracker.role_tokens(got) - tracker.role_tokens(want)
    return tracker.role_sim(got, want) >= 0.75 and len(extra) <= 1


def run(cases, ai=None):
    rows = [(c, read(header(c), body(c), ai=ai)) for c in cases]
    try:
        import inbox                          # deadlines counted from the application need the other mail
        inbox.resolve_windows([item for _, item in rows if item])
    except AttributeError:
        pass                                  # code from before resolve_windows existed
    return rows


def report(rows, show=10):
    out = []
    p = out.append
    n = len(rows)
    matrix = {(e, g): 0 for e in KINDS for g in KINDS}
    for c, item in rows:
        matrix[(expected_kind(c), predicted_kind(item))] += 1
    right = sum(matrix[(k, k)] for k in KINDS)
    p("Mail corpus: %d messages. Kind right on %d (%.0f%%)." % (n, right, 100.0 * right / max(1, n)))
    p("")
    p("Confusion matrix (rows: labeled, columns: read as)")
    p("%-10s" % "" + "".join("%9s" % k[:8] for k in KINDS) + "   total")
    for e in KINDS:
        tot = sum(matrix[(e, g)] for g in KINDS)
        p("%-10s" % e + "".join("%9s" % (matrix[(e, g)] or ".") for g in KINDS) + "%8d" % tot)
    missed = [(c, item) for c, item in rows if c["kind"] in MUST_NOT_MISS and predicted_kind(item) != c["kind"]]
    p("")
    p("Missed OAs, interviews and rejections: %d" % len(missed))
    for c, item in missed[:show]:
        p("  %s %s  %-9s read as %-9s %s" % (c["id"], c["date"][:10], c["kind"], predicted_kind(item),
                                              c["subject"][:70]))

    # deadlines
    want = [(c, item) for c, item in rows if c["kind"] in ("oa", "interview") and c["due"]]
    exact = day = wrong = none = 0
    bad = []
    for c, item in want:
        got = when((item or {}).get("due")) if predicted_kind(item) == c["kind"] else None
        exp = labeled(c["due"])
        if got is None:
            none += 1
            bad.append((c, item, "none"))
        elif abs((got - exp).total_seconds()) <= 120:
            exact += 1
        elif got.astimezone(exp.tzinfo).date() == exp.date():
            day += 1
            bad.append((c, item, "same day"))
        else:
            wrong += 1
            bad.append((c, item, "wrong"))
    invented = [(c, item) for c, item in rows if c["kind"] in ("oa", "interview") and not c["due"]
                and predicted_kind(item) == c["kind"] and (item or {}).get("due")]
    p("")
    p("Deadlines on %d labeled OA/interview mails: %d right to the minute, %d right day only, %d wrong, %d not "
      "found. Invented where the mail states none: %d." % (len(want), exact, day, wrong, none, len(invented)))
    for c, item, why in bad[:show]:
        p("  %s %-8s want %s  got %r  (%s)" % (c["id"], why, c["due"], (item or {}).get("due"), c["subject"][:50]))
    for c, item in invented[:show]:
        p("  %s invented %r  (%s)" % (c["id"], item.get("due"), c["subject"][:60]))

    # company and role
    co_bad, role_bad, co_n, role_n = [], [], 0, 0
    for c, item in rows:
        if c["kind"] == "other" or predicted_kind(item) != c["kind"]:
            continue
        if c["company"]:
            co_n += 1
            if not tracker.same_company(item.get("company") or "", c["company"]):
                co_bad.append((c, item))
        if c["role"]:
            role_n += 1
            if not role_right(item.get("role") or "", c["role"]):
                role_bad.append((c, item))
    p("")
    p("Company wrong on %d of %d job mails read as the right kind." % (len(co_bad), co_n))
    for c, item in co_bad[:show]:
        p("  %s want %-28r got %r" % (c["id"], c["company"], item.get("company")))
    p("Role wrong or missing on %d of %d mails that name one." % (len(role_bad), role_n))
    for c, item in role_bad[:show]:
        p("  %s want %-45r got %r" % (c["id"], c["role"][:45], (item.get("role") or "")[:60]))
    return "\n".join(out), {
        "messages": n, "kind_right": right, "missed": len(missed), "due_labeled": len(want), "due_exact": exact,
        "due_day": day, "due_wrong": wrong, "due_none": none, "due_invented": len(invented),
        "company_wrong": len(co_bad), "company_n": co_n, "role_wrong": len(role_bad), "role_n": role_n,
        "matrix": {"%s>%s" % k: v for k, v in matrix.items() if v}}


def main(argv):
    if "TZ" not in os.environ:                # his clock, as on his Mac, wherever this runs
        os.environ["TZ"] = "America/New_York"
        time.tzset()
    args = [a for a in argv if not a.startswith("--")]
    path = args[0] if args else DEFAULT_CORPUS
    show = 10
    for a in argv:
        if a.startswith("--show="):
            show = int(a.split("=", 1)[1])
    ai = None
    if "--ai" in argv:
        import mailai
        ai = mailai.from_env()
        if ai is None:
            print("--ai needs TODAY_LLM_KEY in .env", file=sys.stderr)
            return 2
    text, numbers = report(run(load(path), ai=ai), show=show)
    print(json.dumps(numbers, indent=1) if "--json" in argv else text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

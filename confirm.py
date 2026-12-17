# -*- coding: utf-8 -*-
"""Which email stands behind each application, and finding one for an application nothing backs yet.

An application is confirmed when an email is filed under it: the one saying it was received, mail that
shows it being dealt with (an assessment, an interview, an offer), or the one that ended it (a
rejection). tracker.evidence() reads that off one record. An application you report yourself ("applied
through 13" on the Jobs tab) starts with none, and the email that does come is often filed somewhere
else, because it names the job or the employer differently from the posting you applied through:
"Globexpost" for The Globex Post, a parent company for its brand, "WDS Intern - Software
Engineer - Warehouse Travel" for "Software Developer Intern - Software Engineer - Warehouse Travel", or a
second "Thank you for applying" that joined the first application at that company.

reconcile() files that mail under the application it belongs to:

  the same posting reported twice   the bare report joins the record that has the mail
  a record made from mail alone     joins the reported application when the employer and the role agree
                                    and its first email came near the day you reported it (a week before
                                    to three weeks after, for a confirmation)
  one email on the wrong record     moves when it names the reported role clearly better than the record
                                    it sits on does, or names the posting's own number

The employer agrees when the names are the same company (tracker.same_company), when the posting link you
applied through names it (jobs.lever.co/initech/..., globex.wd3.myworkdayjobs.com), when the names share
two words one of which is not generic ("First Harbor BancShares", "First Harbor Bank"), or when one
side's role spells the other's name out ("Globex Post - Backend Engineering Intern"). Roles are compared
without the employer's name, places, degrees and years. When two applications fit one email about equally,
or the roles disagree, nothing moves: suggestions() offers the pair in the panel instead. Mail moved or
merged by hand never moves again, a record edited by hand is never merged away, and every email this
files says why (its event's "matched").

lookup_targets() lists the applications still unconfirmed after that, for Check mail to look for in Gmail
by the employer's name (mail.lookup_mail). What it finds goes through the same matching, and
note_lookups() records on each application when it was looked for and what came of it.

Public: reconcile, suggestions, lookup_targets, note_lookups, dismiss, company_links, posting_ids,
posting_tenant, role_fit, BACKED, LOOKUP_VERSION
"""

import datetime as dt
import re
import time
import urllib.parse

import tracker as TR

# Event sources that are an email: the scan's, and the hand-seeded first inbox's (also mail).
BACKED = ("mail", "seed")

BEFORE, AFTER = 7, 21           # a confirmation, from a week before the day you reported to three weeks after
LATER_DAYS = 150                # later mail (an assessment, a rejection) up to this long after
MERGE_FIT = 0.6                 # how alike two roles must be to call them one application
LATER_FIT = 0.75                # ...for a record that holds only later mail, no confirmation
MARGIN = 0.15                   # how much better an email must fit the reported role than its own record
SPARE_MARGIN = 0.05             # ...when the record already has its own confirmation and this one is extra
TIE = 0.1                       # two candidates closer than this are a tie: offer, do not move
SUGGEST_DAYS = 3                # a pair whose roles disagree is offered when it came within this many days

LOOKUP_VERSION = 1              # bump when lookup_targets would look somewhere new for every application
LOOKUP_DAYS = 150               # applications reported in the last this-many days are looked up
LOOKUP_SPAN = 45                # each lookup reads mail from a week before the report to this long after it


# ----------------------------------------------------------------------------
# reading a record
# ----------------------------------------------------------------------------

def _backed(e):
    return e.get("source", "mail") in BACKED


def _reported(e):
    return e.get("source") == "reported"


def _target(a):
    """Only you have vouched for this application: it has your report and no email."""
    evs = a.get("events") or []
    return any(_reported(e) for e in evs) and not any(_backed(e) for e in evs)


def _orphan(a):
    """A record made from mail alone that nobody touched (no report, no hand edit or note, no email moved
    or merged by hand). It may be folded into a reported application."""
    evs = a.get("events") or []
    if not evs or a.get("manual") or a.get("note"):
        return False
    return all(_backed(e) and not e.get("moved") for e in evs)


def _report_day(a):
    ds = [e["date"] for e in a.get("events") or [] if _reported(e) and e.get("date")]
    return min(ds) if ds else TR.first_date(a)


def _receipts(a):
    return [e for e in a.get("events") or [] if _backed(e) and e.get("kind") == "applied"]


def _gap(day, ref):
    """Signed days from ref to day; None when either is not a date."""
    try:
        return (dt.date.fromisoformat(day[:10]) - dt.date.fromisoformat(ref[:10])).days
    except (TypeError, ValueError):
        return None


def _plus(day, n):
    return (dt.date.fromisoformat(day[:10]) + dt.timedelta(days=n)).isoformat()


# ----------------------------------------------------------------------------
# the posting you applied through
# ----------------------------------------------------------------------------

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_LINK_NUM = re.compile(r"(?<!\d)(\d{5,})(?!\d)")
# In a subject or a role: "R14123", "JR-202621508", "(ID: 10590290)", "(200118847)", "2026-14201". A date
# ("2026-11-20") and a year are not numbers of a posting.
_TEXT_NUM = re.compile(r"(?<![\w/])(?:(?:R|JR|REQ|ID)[\s:#-]*)?(\d{4}-\d{4,}|\d{5,})(?![\w-])", re.I)


def posting_ids(text, link=False):
    """The posting numbers in a link (link=True) or in an email's subject or role, as digit strings, plus a
    link's posting uuid (Lever, Ashby): "..._JR-202621508" -> {"202621508"}, "Data Scientist (200060965)"
    -> {"200060965"}."""
    out = set()
    if not text:
        return out
    if link:
        try:
            u = urllib.parse.urlsplit(text)
        except ValueError:
            return out
        hay = u.path + "?" + u.query
        out.update(x.lower() for x in _UUID.findall(hay))
        out.update(_LINK_NUM.findall(_UUID.sub(" ", hay)))
        return out
    for m in _TEXT_NUM.finditer(text):
        out.add(m.group(1).replace("-", ""))
        if "-" in m.group(1):
            out.add(m.group(1).split("-")[-1])   # "2026-14207": the year's req 14207, as its link has it
    return out


def _posting_key(link):
    """One posting, however its link was written ("/apply", "?embed=true"): the host and path with the
    posting's numbers. "" for a link that names no posting number (a careers page), which is no identity:
    tower-research.com/open-positions/?gh_jid=8044334 and ?gh_jid=8024128 are two postings."""
    try:
        u = urllib.parse.urlsplit(link or "")
    except ValueError:
        return ""
    if not u.hostname:
        return ""
    ids = posting_ids(link, link=True)
    if not ids:
        return ""
    path = re.sub(r"/(?:apply|application|job)/?$", "", u.path.rstrip("/"))
    return (u.hostname.lower().replace("www.", "", 1) + path).lower() + "#" + ",".join(sorted(ids))


# Hosts whose first path segment is the employer, and hosts whose own first label is.
_PATH_TENANT = ("lever.co", "ashbyhq.com", "greenhouse.io", "smartrecruiters.com", "workable.com", "recruitee.com",
                "jobvite.com", "rippling.com", "dover.com", "gem.com", "teamtailor.com")
_HOST_TENANT = ("myworkdayjobs.com", "myworkdaysite.com", "jibeapply.com", "icims.com", "taleo.net", "eightfold.ai",
                "breezy.hr", "bamboohr.com", "applytojob.com", "oraclecloud.com", "successfactors.com", "avature.net",
                "phenompeople.com")
_TENANT_PREFIX = re.compile(r"^(?:careers?|jobs?|campus(?:-us)?|us|external|apply|recruiting)-")
_NOT_A_TENANT = {"www", "jobs", "careers", "career", "boards", "job", "apply", "en", "us", "embed", "recruiting"}
# Job boards and hiring services whose own name is in the link, not the employer's.
_NOT_EMPLOYER = {"gusto", "ycombinator", "workatastartup", "wellfound", "angel", "linkedin", "indeed", "builtin",
                 "simplify", "notion", "google", "typeform", "airtable", "glassdoor", "ziprecruiter", "handshake",
                 "joinhandshake", "trueup", "otta", "welcometothejungle", "dice", "monster", "levels", "jobright",
                 "hiringcafe", "careerpuck", "pinpointhq", "recruiterbox", "zohorecruit", "freshteam", "comeet",
                 "personio", "homerun", "adp", "dayforcehcm", "csod", "brassring", "paycomonline", "hire",
                 "applytojob", "jazzhr", "breezy", "recruitee", "workable", "lever", "greenhouse", "ashbyhq",
                 "paylocity", "ultipro"}         # recruiting.paylocity.com/.../Details/<id>: no employer in the link


def _slug(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def posting_tenant(link):
    """The employer a posting link names: jobs.lever.co/initech/... -> "initech",
    globex.wd3.myworkdayjobs.com -> "globex", careers.globexnuclear.com -> "globexnuclear".
    "" when the link names none."""
    try:
        u = urllib.parse.urlsplit(link or "")
    except ValueError:
        return ""
    host = (u.hostname or "").lower()
    if not host:
        return ""
    parts = [p for p in u.path.split("/") if p]
    if any(host == h or host.endswith("." + h) for h in _PATH_TENANT):
        return _slug(parts[0]) if parts and parts[0].lower() not in _NOT_A_TENANT else ""
    for h in _HOST_TENANT:
        if host.endswith("." + h):
            label = _TENANT_PREFIX.sub("", host[: -len(h) - 1].split(".")[0])
            return "" if label in _NOT_A_TENANT else _slug(label)
    labels = [x for x in host.split(".") if x not in ("www", "careers", "jobs", "apply", "join", "explore")]
    name = _slug(labels[-2]) if len(labels) >= 2 else ""
    return "" if name in _NOT_EMPLOYER else name


# ----------------------------------------------------------------------------
# is it the same employer?
# ----------------------------------------------------------------------------

# Words too common in company names to say two names are the same company by themselves.
_GENERIC = {"american", "national", "general", "united", "first", "global", "international", "capital", "financial",
            "technologies", "technology", "systems", "solutions", "services", "partners", "labs", "lab", "health",
            "insurance", "bank", "data", "digital", "energy", "research", "software", "media", "networks",
            "robotics", "ai", "analytics", "trading", "investments", "investment", "management", "advisors",
            "consulting", "intelligence", "dynamics", "motors", "pharmaceuticals", "bio", "therapeutics", "medical",
            "new", "north", "south", "east", "west", "city", "state", "life", "mutual", "securities", "markets",
            "brands", "foods", "works", "studios", "games", "cloud", "inc", "co"}
# What a posting link's employer may carry after the name ("firstharbor" for "First Harbor Bank").
_SUFFIXES = {"inc", "llc", "corp", "co", "bank", "group", "global", "technologies", "tech", "holdings", "financial",
             "company", "careers", "jobs", "us", "usa", "hq", "corporation", "limited", "ltd", "plc", "lp", "llp",
             "the", "intl", "international", "bancshares"}


def _name_words(name):
    return [t for t in TR.tokens(name) if t not in TR.COMPANY_DROP]


def _keys(name):
    return {k for k in (TR.company_key(name), TR.company_key(TR.canonical_company(name))) if k}


def _slug_names(slug, key):
    if not slug or not key:
        return False
    if slug == key:
        return True
    short, long_ = sorted((slug, key), key=len)
    if len(short) < 5:
        return False
    if long_.startswith(short) and long_[len(short):] in _SUFFIXES:
        return True
    return long_.endswith(short) and long_[: -len(short)] in _SUFFIXES


def _spells(text, name):
    """Does `text` (a role, a subject) spell the employer's name out? A one-word name counts only when it is
    long and not a common word."""
    words = _name_words(name)
    if not words or (len(words) == 1 and (len(words[0]) < 5 or words[0] in _GENERIC)):
        return False
    have = set(TR.tokens(text))
    return all(w in have for w in words)


def company_links(names, slugs, company, text="", own_text=""):
    """How an application's employer and another name are one company, or "".

    names     the application's employer names (its record's, its reports')
    slugs     the employers its posting links name (posting_tenant)
    company   the other side's employer: an email's or another record's
    text      the other side's role and subject, which sometimes spell the employer out
    own_text  the application's own roles, likewise
    -> "name" (tracker.same_company), "posting", "words" or "spelled"."""
    if not company:
        return ""
    if any(TR.same_company(n, company) for n in names if n):
        return "name"
    keys = _keys(company)
    if any(_slug_names(s, k) for s in slugs for k in keys):
        return "posting"
    theirs = set(_name_words(company))
    for n in names:
        shared = set(_name_words(n)) & theirs
        if len(shared) >= 2 and shared - _GENERIC:
            return "words"
    if any(_spells(text, n) for n in names if n) or _spells(own_text, company):
        return "spelled"
    return ""


# ----------------------------------------------------------------------------
# is it the same job?
# ----------------------------------------------------------------------------

_PAREN = re.compile(r"\([^)]*\)|\([^)]*$|\[[^\]]*\]")
_DEGREE = {"bachelor", "bachelors", "master", "masters", "ms", "bs", "ba", "mba", "phd", "doctoral", "degree",
           "undergraduate", "undergrad", "mse", "msc", "bsc", "postgraduate"}
_PLACES = {"san", "francisco", "jose", "diego", "mateo", "santa", "clara", "monica", "new", "york", "nyc", "ny",
           "seattle", "bellevue", "chicago", "boston", "austin", "dallas", "houston", "atlanta", "denver", "miami",
           "pittsburgh", "philadelphia", "raleigh", "charlotte", "washington", "dc", "reston", "mountain", "view",
           "palo", "alto", "sunnyvale", "redmond", "cambridge", "los", "angeles", "la", "jersey", "city", "ca", "wa",
           "tx", "il", "ma", "nc", "va", "ga", "co", "pa", "nj", "fl", "mi", "oh", "az", "ut", "or", "mn", "md", "hq",
           "us", "usa", "united", "states", "america", "remote", "hybrid", "onsite"}
# Words an email wraps a role in ("excited to have your application for Data Scientist Intern").
_FILLER = {"excited", "have", "has", "your", "you", "our", "we", "thank", "thanks", "application", "applications",
           "applying", "applied", "apply", "received", "receiving", "interest", "interested", "opportunity",
           "opportunities", "with", "about", "on", "is", "are", "be", "this", "that", "job", "jobs", "team", "joining",
           "consideration", "submitted", "submission", "re", "update", "status", "next", "step", "steps", "it",
           "summer", "2026", "2027", "2028", "s"}
_EXPAND = {"ml": ("machine", "learning"), "ai/ml": ("ai", "machine", "learning")}
_STEM2 = {"manager": "manage", "management": "manage", "managers": "manage", "modelling": "model", "modeling": "model",
          "models": "model", "algorithms": "algorithm", "assessments": "assessment"}


def _role_words(text, drop=()):
    out = set()
    for t in TR.role_tokens(_PAREN.sub(" ", text or "")):
        if len(t) < 2 or t.isdigit() or t in _DEGREE or t in _PLACES or t in _FILLER or t in drop:
            continue
        for w in _EXPAND.get(t, (t,)):
            out.add(_STEM2.get(w, w))
    return out


def role_fit(a, b, drop=()):
    """How alike two role names are, 0..1, or None when either names nothing. Half Jaccard, half overlap
    (the share of the shorter name the longer one contains), so a role the email wraps in extra words
    still fits; but one shared word that is all of the shorter name counts as Jaccard only ("AI Intern"
    against "Full Stack AI Development Intern"). drop: words not to count (the employers' names)."""
    A, B = _role_words(a, drop), _role_words(b, drop)
    if not A or not B:
        return None
    inter = len(A & B)
    if not inter:
        return 0.0
    jac = inter / float(len(A | B))
    if inter == 1 and min(len(A), len(B)) == 1 and len(A) != len(B):
        return round(jac, 3)
    return round((jac + inter / float(min(len(A), len(B)))) / 2.0, 3)


# ----------------------------------------------------------------------------
# what is known about one reported application
# ----------------------------------------------------------------------------

class _App(object):
    """A reported application as the matching sees it."""

    def __init__(self, a):
        self.a = a
        self.id = a["id"]
        reps = [e for e in a.get("events") or [] if _reported(e)]
        self.day = _report_day(a)
        self.names = [n for n in [TR.app_company(a)] + [e.get("company", "") for e in reps] if n]
        self.slugs = {s for s in (posting_tenant(e.get("link")) for e in reps) if s}
        self.roles = [r for r in [TR.app_role(a)] + [e.get("role", "") for e in reps] if r]
        self.ids = set()
        for e in reps:
            self.ids |= posting_ids(e.get("link"), link=True)
        for r in self.roles:
            self.ids |= posting_ids(r)
        self.posts = {k for k in (_posting_key(e.get("link")) for e in reps) if k}

    def drop(self, *companies):
        words = set()
        for n in list(self.names) + list(companies):
            words |= set(TR.tokens(n))
            words |= set(TR.tokens(TR.canonical_company(n)))
        return words

    def links(self, company, text):
        return company_links(self.names, self.slugs, company, text, " ".join(self.roles))

    def fit(self, role, company, subject=""):
        """-> (fit or None, by): by "posting number" when the email names this posting's number."""
        if self.ids and self.ids & (posting_ids(role) | posting_ids(subject)):
            return 1.0, "posting number"
        drop = self.drop(company)
        fits = [f for f in (role_fit(r, role, drop) for r in self.roles) if f is not None]
        return (max(fits) if fits else None), "role"


def _label(a):
    role = TR.app_role(a)
    return TR.app_company(a) + (" · " + role if role else "")


def _when(day):
    try:
        d = dt.date.fromisoformat(day[:10])
    except (TypeError, ValueError):
        return day or ""
    return d.strftime("%b ") + str(d.day)


def _apart(gap):
    if gap == 0:
        return "the day you reported applying"
    n = abs(gap)
    return "%d day%s %s you reported applying" % (n, "" if n == 1 else "s", "before" if gap < 0 else "after")


def _link_why(link, other):
    return {"name": "", "posting": "the posting you applied through is " + other + "'s",
            "words": other + " is the same employer by name", "spelled": "it names the employer in full"}[link]


# ----------------------------------------------------------------------------
# reconcile
# ----------------------------------------------------------------------------

def reconcile(d, today=None):
    """File the mail already in the tracker under the applications you reported and no email backs.
    Changes d in place. -> {"merged": [...], "moved": [...], "duplicates": [...]}, each entry
    {"app", "label", "why"} (plus "key" for a moved email). An application already backed by mail is
    left alone, except that one this run gave its first email can also take that job's later mail;
    nothing done by hand is undone, and running it again changes nothing."""
    today = today or time.strftime("%Y-%m-%d")
    out = {"merged": [], "moved": [], "duplicates": []}
    _duplicates(d, today, out)
    fresh, receipted = set(), set()          # given mail in this run; given a confirmation in this run
    _by_number(d, today, out, fresh, receipted)
    for _ in range(4):                       # one change can make the next pair the best one
        if not _one_pass(d, today, out, fresh, receipted):
            break
    return out


def _mark(e, today, why, uncertain=False):
    e["matched"] = {"by": "reconcile", "on": today, "why": why}
    e["uncertain"] = bool(uncertain)


def _drop_if_empty(d, a):
    if not a.get("events") and not a.get("manual") and not a.get("note"):
        d["apps"] = [x for x in d["apps"] if x is not a]


def _absorb(d, dst, src, today, why, uncertain=False, mark=True):
    """Every event of `src` goes to `dst`, and `src` goes."""
    for e in src["events"]:
        if mark and _backed(e):
            _mark(e, today, why, uncertain)
        dst["events"].append(e)
        d["seen"][e["key"]] = dst["id"]
    dst["events"].sort(key=TR._event_order)
    if not dst.get("role") and src.get("role"):
        dst["role"] = src["role"]
    if src.get("counted_on") and not dst.get("counted_on"):
        dst["counted_on"] = src["counted_on"]
    src["events"] = []
    d["apps"] = [x for x in d["apps"] if x is not src]


def _move(d, e, src, dst, today, why, uncertain=False):
    src["events"] = [x for x in src["events"] if x is not e]
    _mark(e, today, why, uncertain)
    dst["events"].append(e)
    dst["events"].sort(key=TR._event_order)
    d["seen"][e["key"]] = dst["id"]
    _drop_if_empty(d, src)


def _duplicates(d, today, out):
    """A posting you reported twice, once on a record that has its mail: the bare report joins it. A bare
    report you edited or wrote a note on stays where it is."""
    by_post = {}
    for a in d["apps"]:
        for e in a.get("events") or []:
            if _reported(e):
                k = _posting_key(e.get("link"))
                if k:
                    by_post.setdefault(k, []).append(a)
    for a in list(d["apps"]):
        if not _target(a) or a.get("manual") or a.get("note") or a not in d["apps"]:
            continue
        me = _App(a)
        homes = {}
        for k in me.posts:
            for x in by_post.get(k, []):
                if x is not a and x in d["apps"] and any(_backed(e) for e in x["events"]):
                    homes[x["id"]] = x
        if len(homes) != 1:
            continue
        home = list(homes.values())[0]
        why = "the same posting, reported again on %s" % _when(me.day)
        _absorb(d, home, a, today, why, mark=False)
        out["duplicates"].append({"app": home["id"], "label": _label(home), "why": why})


def _by_number(d, today, out, fresh, receipted):
    """An email that names a posting's number ("Warehouse Co - #10431 WDS Intern - InfoSec AI/ML - Applicant
    update") goes to the application you reported through that posting, wherever it was filed: the
    surest sign there is. Only when exactly one application has that posting, its employer agrees, and
    the email was not moved by hand."""
    owners = {}
    for a in d["apps"]:
        ids = set()
        for e in a.get("events") or []:
            if _reported(e):
                ids |= posting_ids(e.get("link"), link=True)
        for n in ids:
            owners.setdefault(n, {})[a["id"]] = a
    if not owners:
        return
    for x in list(d["apps"]):
        for e in list(x.get("events") or []):
            if not _backed(e) or e.get("moved") or x not in d["apps"] or e not in x["events"]:
                continue
            nums = posting_ids(e.get("role", "")) | posting_ids(e.get("subject", ""))
            homes = {}
            for n in nums:
                homes.update(owners.get(n, {}))
            if len(homes) != 1:
                continue
            home = list(homes.values())[0]
            if home is x or home not in d["apps"]:
                continue
            me = _App(home)
            if not (me.links(e.get("company") or "", e.get("role", "")) or me.links(TR.app_company(x), "")):
                continue
            num = sorted(nums & me.ids)[0] if nums & me.ids else sorted(nums)[0]
            why = ("this email names posting %s, the one you applied to as “%s”; it was filed under %s"
                   % (num, TR.app_role(home), _label(x)))
            if _target(home):
                fresh.add(home["id"])            # its other mail may be found the other ways, below
            if e.get("kind") == "applied":
                receipted.add(home["id"])
            _move(d, e, x, home, today, why)
            out["moved"].append({"app": home["id"], "label": _label(home), "key": e["key"], "why": why})


def _identity(x, e):
    """What record `x` stands for, apart from its email `e`. -> (roles, own_receipt)
    A record you reported stands for its reports' roles; a record made from mail for its own role (the
    role its first email named, unless you renamed it). own_receipt: another confirmation on it, against
    which `e` may be a spare one."""
    reps = [r.get("role", "") for r in x["events"] if _reported(r) and r.get("role")]
    roles = reps if any(_reported(r) for r in x["events"]) else []
    roles = roles or [TR.app_role(x)]
    others = [r for r in _receipts(x) if r is not e]
    return [r for r in roles if r], (others[0] if others else None)


def _frozen(x):
    """A record whose name you set by hand or wrote a note on: its mail stays where you left it."""
    man = x.get("manual") or {}
    return bool(man.get("company") or man.get("role") or x.get("note"))


def _one_application(x, me):
    """Do all of a record's confirmations speak of one application (the ATS's and the employer's own
    "thank you" for one job), rather than several piled together?"""
    rs = _receipts(x)
    if len(rs) <= 1:
        return True
    first = rs[0].get("role") or ""
    for r in rs[1:]:
        f = role_fit(first, r.get("role") or "", me.drop(TR.app_company(x)))
        if f is None or f < 0.95 or abs(_gap(r["date"], rs[0]["date"]) or 0) > 2:
            return False
    return True


def _texts(x):
    return [TR.app_role(x)] + [(e.get("role") or "") + " " + (e.get("subject") or "") for e in x["events"] if _backed(e)]


# Words that say what kind of job a role is, not whose: never a reason to look a company up by them.
_ROLE_VOCAB = {"software", "engineer", "develop", "machine", "learning", "data", "science", "research", "quant",
               "analyst", "intern", "ai", "product", "manage", "platform", "systems", "full", "stack", "backend",
               "frontend", "mobile", "cloud", "security", "infrastructure", "applied", "technology", "business"}


class _Index(object):
    """The records that hold mail, looked up by the words of their employers' names and of their mail's
    roles, so each reported application is compared only with records that could be its employer's."""

    def __init__(self, others):
        self.others = others
        self.by_name, self.by_text, self.keys = {}, {}, []
        for x in others:
            names = {TR.app_company(x)} | {e.get("company", "") for e in x["events"] if _backed(e)}
            names.discard("")
            for n in names:
                for w in set(TR.tokens(n)) | set(TR.tokens(TR.canonical_company(n))):
                    self.by_name.setdefault(w, []).append(x)
            for w in set(TR.tokens(" ".join(_texts(x)))):
                self.by_text.setdefault(w, []).append(x)
            ks = set()
            for n in names:
                ks |= _keys(n)
            self.keys.append((x, ks))

    def near(self, me):
        words = set()
        for n in me.names:
            words |= set(_name_words(n)) | set(_name_words(TR.canonical_company(n)))
        found = {}
        for w in words:
            for x in self.by_name.get(w, []) + self.by_text.get(w, []):
                found[x["id"]] = x
        for w in set(TR.tokens(" ".join(me.roles))) - _ROLE_VOCAB - TR.ROLE_DROP:
            for x in self.by_name.get(w, []):
                found[x["id"]] = x
        for x, ks in self.keys:
            if x["id"] not in found and any(_slug_names(s, k) for s in me.slugs for k in ks):
                found[x["id"]] = x
        if any(len(_slug(n)) <= 5 for n in me.names):     # "HRT", "CTC": same_company knows initials
            for x, _ks in self.keys:
                if x["id"] not in found and any(TR.same_company(n, TR.app_company(x)) for n in me.names):
                    found[x["id"]] = x
        return list(found.values())


def _candidates(d, targets, receipted):
    """Every way mail already in the tracker could belong to an application in `targets`.
    -> (cands, near). cands: [{"score", "t", "x", "e", "why", "uncertain", "kind"}], e None for folding the
    whole record x in; kind "receipt" (it brings a confirmation) or "later". near: close calls for
    suggestions(), [(score, t, x, e, why)]."""
    cands, near = [], []
    others = [x for x in d["apps"] if any(_backed(e) for e in x.get("events") or [])]
    index = _Index(others)
    for t in targets:
        me = _App(t)
        for x in index.near(me):
            if x is t:
                continue
            xc = TR.app_company(x)
            link = me.links(xc, " ".join(_texts(x)))
            if not link:
                for e in x["events"]:
                    if _backed(e) and e.get("company") and me.links(e["company"], e.get("role", "")):
                        link = me.links(e["company"], e.get("role", ""))
                        break
            if not link:
                continue
            extra = _link_why(link, xc)
            if _orphan(x) and _one_application(x, me):
                _merge_candidate(me, x, xc, extra, me.id not in receipted, cands, near)
            elif not _frozen(x):
                _move_candidates(me, x, xc, extra, me.id not in receipted, cands, near)
    return cands, near


def _merge_candidate(me, x, xc, extra, want_receipt, cands, near):
    first = x["events"][0]
    gap = _gap(first["date"], me.day)
    if gap is None:
        return
    receipt = bool(_receipts(x))
    if receipt and (not want_receipt or not -BEFORE <= gap <= AFTER):
        return
    if not receipt and not -1 <= gap <= LATER_DAYS:
        return
    kind = "receipt" if receipt else "later"
    fits = [me.fit(TR.app_role(x), xc)] + [me.fit(e.get("role", ""), xc, e.get("subject", ""))
                                          for e in x["events"]]
    known = [f for f in fits if f[0] is not None]
    fit, by = max(known, key=lambda f: f[0]) if known else (None, "role")
    what = "its confirmation" if receipt else "“%s”" % (first.get("subject") or "its email")
    if fit is None:
        if receipt and abs(gap) <= 2:
            why = "%s came %s; neither names the role" % (what, _apart(gap))
            cands.append({"score": 0.5, "t": me, "x": x, "e": None, "why": why + _and(extra),
                          "uncertain": True, "kind": kind})
        return
    need = MERGE_FIT if receipt or by == "posting number" else LATER_FIT
    role = TR.app_role(x) or first.get("role", "")
    why = "%s came %s and %s" % (what, _apart(gap), "names this posting's number" if by == "posting number"
                                 else "names the role as “%s”" % role)
    if fit >= need:
        cands.append({"score": fit + (0.05 if abs(gap) <= 1 else 0), "t": me, "x": x, "e": None,
                      "why": why + _and(extra), "uncertain": False, "kind": kind})
    elif receipt and abs(gap) <= SUGGEST_DAYS and not _other_posting(me, x):
        near.append((fit, me, x, None, "came %s and names the role as “%s”" % (_apart(gap), role)))


def _and(extra):
    return "; " + extra if extra else ""


def _other_posting(me, x):
    """Both name a posting number and the numbers differ: certainly two applications."""
    theirs = set()
    for e in x["events"]:
        theirs |= posting_ids(e.get("role", "")) | posting_ids(e.get("subject", ""))
    return bool(me.ids and theirs and not (me.ids & theirs))


def _move_candidates(me, x, xc, extra, want_receipt, cands, near):
    backed = [e for e in x["events"] if _backed(e)]
    reported = any(_reported(r) for r in x["events"])
    receipts = _receipts(x)
    for e in backed:
        if e.get("moved"):
            continue
        receipt = e.get("kind") == "applied"
        if receipt and not want_receipt:
            continue
        gap = _gap(e.get("date", ""), me.day)
        if gap is None or (receipt and not -BEFORE <= gap <= AFTER) or (not receipt and not -1 <= gap <= LATER_DAYS):
            continue
        roles, own_receipt = _identity(x, e)
        alone = reported and len(backed) == 1   # all the mail a reported application has
        kind = "receipt" if receipt else "later"
        fit_t, by = me.fit(e.get("role", ""), e.get("company") or xc, e.get("subject", ""))
        fits_x = [f for f in (role_fit(r, e.get("role", ""), me.drop(xc)) for r in roles) if f is not None]
        fit_x = max(fits_x) if fits_x else None
        if fit_t is None or (fit_x is None and not e.get("role")):
            # Neither the email nor the report names the role. Two "Thank you for applying" from one
            # employer the day you applied to two jobs there: the later one can be this application's.
            if receipt and len(receipts) >= 2 and e is receipts[-1] and not alone and abs(gap) <= 2 \
                    and abs(_gap(e["date"], receipts[0]["date"]) or 0) <= 2:
                why = "a second confirmation from %s came %s; neither names the role" % (xc, _apart(gap))
                cands.append({"score": 0.45, "t": me, "x": x, "e": e, "why": why + _and(extra),
                              "uncertain": True, "kind": kind})
            continue
        spare = own_receipt is not None and receipt and abs(_gap(e["date"], own_receipt["date"]) or 0) >= 3
        margin = SPARE_MARGIN if (spare or e.get("uncertain")) else MARGIN
        need = MERGE_FIT if receipt else LATER_FIT
        if alone:
            need, margin = 0.85, 0.4
        if by == "posting number" or (fit_t >= need and (fit_x is None or fit_t >= fit_x + margin)):
            why = ("this email names this posting's number" if by == "posting number" else
                   "this email names “%s”, the role you reported, and came %s" % (e.get("role", ""), _apart(gap)))
            why += "; it was filed under %s" % _label(x) + _and(extra)
            score = (1.0 if by == "posting number" else fit_t) + (0.05 if abs(gap) <= 1 else 0)
            cands.append({"score": score, "t": me, "x": x, "e": e, "why": why, "uncertain": False, "kind": kind})
        elif receipt and fit_t >= 0.5 and abs(gap) <= SUGGEST_DAYS:
            near.append((fit_t, me, x, e, "names “%s” and came %s" % (e.get("role", ""), _apart(gap))))


def _ref(c):
    return c["e"]["key"] if c["e"] is not None else "app:" + c["x"]["id"]


def _one_pass(d, today, out, fresh, receipted):
    targets = [a for a in d["apps"] if _target(a) or a["id"] in fresh]
    if not targets:
        return False
    cands, _ = _candidates(d, targets, receipted)
    changed, used = False, set()
    # Best first. A pair is taken only when it is clearly the best for both sides: a close second for the
    # same email, or a close second confirmation for the same application, leaves it to the panel.
    for c in sorted(cands, key=lambda c: -c["score"]):
        t, x, e = c["t"], c["x"], c["e"]
        if _ref(c) in used or t.a not in d["apps"] or x not in d["apps"] or (e is not None and e not in x["events"]):
            continue
        if c["kind"] == "receipt" and t.id in receipted:
            continue
        rivals = [o for o in cands if o is not c and _ref(o) not in used and (
            (_ref(o) == _ref(c) and o["t"].id != t.id and not (o["kind"] == "receipt" and o["t"].id in receipted))
            or (c["kind"] == "receipt" and o["kind"] == "receipt" and o["t"].id == t.id))]
        if any(o["score"] > c["score"] - TIE for o in rivals):
            continue
        label = _label(x)
        if e is None:
            _absorb(d, t.a, x, today, c["why"], c["uncertain"])
            out["merged"].append({"app": t.id, "label": label, "why": c["why"]})
        else:
            _move(d, e, x, t.a, today, c["why"], c["uncertain"])
            out["moved"].append({"app": t.id, "label": _label(t.a), "key": e["key"], "why": c["why"]})
        used.add(_ref(c))
        fresh.add(t.id)
        if c["kind"] == "receipt":
            receipted.add(t.id)
        changed = True
    return changed


# ----------------------------------------------------------------------------
# what the panel offers when nothing moved
# ----------------------------------------------------------------------------

def suggestions(d, limit=3):
    """{app id: [{"ref", "id", "key", "company", "role", "date", "subject", "link", "why"}]}: for each
    application no email backs, the records (id) or single emails (key, on record id) that may be its own
    but did not fit clearly enough to move. Pairs you said are not the same (dismiss) are left out."""
    targets = [a for a in d["apps"] if _target(a)]
    if not targets:
        return {}
    cands, near = _candidates(d, targets, set())
    for c in cands:                                      # what reconcile left alone: a tie
        near.append((c["score"], c["t"], c["x"], c["e"], c["why"]))
    out = {}
    for score, me, x, e, why in sorted(near, key=lambda n: -n[0]):
        no = set((me.a.get("manual") or {}).get("not_same") or [])
        ref = e["key"] if e is not None else x["id"]
        if ref in no or x["id"] in no:
            continue
        lst = out.setdefault(me.id, [])
        if len(lst) >= limit or any(s["ref"] == ref for s in lst):
            continue
        src = e if e is not None else x["events"][0]
        lst.append({"ref": ref, "id": x["id"], "key": e["key"] if e is not None else "",
                    "company": TR.app_company(x), "role": (e.get("role") if e is not None else TR.app_role(x)) or "",
                    "date": src.get("date", ""), "subject": src.get("subject", ""), "link": src.get("link", ""),
                    "why": why})
    return {k: v for k, v in out.items() if v}


def dismiss(d, app_id, ref):
    """You said record or email `ref` is not application `app_id`'s: stop offering it."""
    a = TR.find(d, app_id)
    if a is None:
        raise KeyError(app_id)
    lst = a.setdefault("manual", {}).setdefault("not_same", [])
    if ref and ref not in lst:
        lst.append(ref)
    return a


# ----------------------------------------------------------------------------
# looking in Gmail for the rest
# ----------------------------------------------------------------------------

def _terms(me):
    """What to search Gmail for: the employer's names, quoted, and the name its posting link uses."""
    out = []
    for n in list(me.names) + [TR.canonical_company(n) for n in me.names]:
        n = re.sub(r"^the\s+", "", (n or "").strip(), flags=re.I)
        n = re.sub(r"[\"()\[\]]", " ", n)
        n = re.sub(r"\s+", " ", n).strip(" .,-")
        if len(_slug(n)) < 2:
            continue
        q = '"%s"' % n if " " in n else n
        if q.lower() not in [x.lower() for x in out]:
            out.append(q)
    for s in sorted(me.slugs):
        if len(s) >= 5 and s not in [_slug(x) for x in out]:
            out.append(s)
    return out[:5]


def lookup_targets(d, today=None, limit=150):
    """The applications Check mail should look for in Gmail: reported in the last LOOKUP_DAYS, no email
    filed under them even after reconcile, not marked confirmed by hand, and not looked for yet (or looked
    for less than a week after the report, when a late confirmation could not have come yet).
    -> [{"id", "company", "names", "slugs", "roles", "since", "until", "terms"}], never looked-for first."""
    today = today or time.strftime("%Y-%m-%d")
    out = []
    for a in d["apps"]:
        if not _target(a) or (a.get("manual") or {}).get("confirm"):
            continue
        me = _App(a)
        g = _gap(today, me.day)
        if g is None or g > LOOKUP_DAYS:
            continue
        lk = a.get("lookup") or {}
        week = _plus(me.day, 7)
        if lk.get("version") == LOOKUP_VERSION and not (lk.get("on", "") < week <= today):
            continue
        terms = _terms(me)
        if not terms:
            continue
        until = min(_plus(me.day, LOOKUP_SPAN), _plus(today, 1))
        out.append({"id": a["id"], "company": TR.app_company(a), "names": me.names, "slugs": sorted(me.slugs),
                    "roles": me.roles, "since": _plus(me.day, -BEFORE), "until": until, "terms": terms,
                    "day": me.day, "looked": lk.get("on") or ""})
    out.sort(key=lambda t: t["day"], reverse=True)        # newest reports first,
    out.sort(key=lambda t: t["looked"])                   # and never-looked-for before looked-for
    return out[:limit]


def found_for(target, item):
    """Is a job email a lookup found about the target's employer? The search matched the name anywhere in
    the mail, so the email's own employer has to be the target's: by name, by the posting link, or by a
    role that spells the name out ("Globex Post - Backend Engineering Intern"). A subject that only
    mentions the name is not enough."""
    return bool(company_links(target["names"], target["slugs"], item.get("company", ""), item.get("role") or "",
                              " ".join(target["roles"])))


def note_lookups(d, looked):
    """Record on each application when Check mail looked for it in Gmail and what came of it.
    looked: {app id: {"on", "since", "until", "searched", "found"}} from mail.lookup_mail."""
    for app_id, info in (looked or {}).items():
        a = TR.find(d, app_id)
        if a is None:
            continue
        rec = dict(info)
        rec["version"] = LOOKUP_VERSION
        a["lookup"] = rec

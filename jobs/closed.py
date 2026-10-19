# -*- coding: utf-8 -*-
"""Is a posting still open? Ask the ATS where it has a public answer, else read the page.

  check(url, page=None, fetch=None, today=None)
    -> {"state": "open" | "closed" | "unknown", "how": str, "checked": "YYYY-MM-DD"}

How each ATS is asked (the URL decides which):

  Greenhouse       boards-api.greenhouse.io/v1/boards/<board>/jobs/<id>: 404 is closed. A job page that
                   redirects to its board with ?error=true is closed too.
  Ashby            api.ashbyhq.com/posting-api/job-board/<org>: the posting's id missing from the board is closed
  Lever            api.lever.co/v0/postings/<company>/<id>: 404 is closed
  SmartRecruiters  api.smartrecruiters.com/v1/companies/<company>/postings/<id>: 404 is closed
  Workday          the cxs JSON verify.py already reads: 404, or a posting it says cannot be applied to
  Oracle Cloud     the requisition JSON verify.py reads: no requisition under that id, or one whose posting
                   end date has passed
  Eightfold        (Netflix's explore.jobs.netflix.net, *.eightfold.ai) the job page and its JSON keep serving a
                   closed job, with no closed flag and no Apply button. The search view, <host>/careers?pid=<id>,
                   is what tells: it puts an open posting first among the positions it embeds, and leaves a
                   closed one out ("The job you are looking for may have closed.").
  any other page   wording that says so about the job itself: "no longer accepting applications", "this job is
                   no longer available", "position has been filled", "may have closed", "job not found"; or a
                   page that is gone (404, 410). A page that still shows the posting is "open".

When an ATS does not answer, a page the caller already has still gets its say. Anything else is "unknown",
and unknown never hides a row. `page` is a verify.page_text result the caller
already has (so a page read for pay is not fetched twice); `fetch(url) -> (status, text, final_url)` is
injectable for tests, like every network step in jobs/.
"""

import datetime
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request

__all__ = ["check", "ats_of", "closed_by_words"]

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
       "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")
TIMEOUT = 15


def _get(url, timeout=TIMEOUT):
    """(status, text, final url). An HTTP error is an answer here (404 is the point), not an exception."""
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json,text/html,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(3_000_000).decode("utf-8", "replace"), r.geturl()
    except urllib.error.HTTPError as e:
        try:
            body = e.read(200_000).decode("utf-8", "replace")
        except Exception:                                       # noqa: BLE001 - the status is what matters
            body = ""
        return e.code, body, url


# --------------------------------------------------------------------------
# which ATS

_GREENHOUSE = re.compile(r"^(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io$")
_ASHBY = re.compile(r"^jobs\.ashbyhq\.com$")
_LEVER = re.compile(r"^jobs\.(eu\.)?lever\.co$")
_SMART = re.compile(r"^jobs\.smartrecruiters\.com$")
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


def ats_of(url):
    """(kind, details) for a posting URL; ("page", {}) when no ATS-specific question applies."""
    try:
        u = urllib.parse.urlsplit(url or "")
    except ValueError:
        return "page", {}
    host, path = (u.hostname or "").lower(), u.path or ""
    q = urllib.parse.parse_qs(u.query)
    if _GREENHOUSE.match(host):
        m = re.match(r"^/([\w-]+)/jobs/(\d+)", path)
        if m and m.group(1) != "embed":
            return "greenhouse", {"board": m.group(1), "id": m.group(2)}
        if path.startswith("/embed/job_app") and q.get("token"):
            return "greenhouse", {"board": (q.get("for") or [""])[0], "id": q["token"][0]}
    if _ASHBY.match(host):
        m = re.match(r"^/([^/]+)/(%s)" % _UUID, path)
        if m:
            return "ashby", {"org": urllib.parse.unquote(m.group(1)), "id": m.group(2).lower()}
    m = _LEVER.match(host)
    if m:
        p = re.match(r"^/([^/]+)/(%s)" % _UUID, path)
        if p:
            return "lever", {"eu": bool(m.group(1)), "company": p.group(1), "id": p.group(2)}
    if _SMART.match(host):
        m = re.match(r"^/([^/]+)/(\d{6,})", path)
        if m:
            return "smartrecruiters", {"company": m.group(1), "id": m.group(2)}
    if re.search(r"\.myworkdayjobs\.com$|^wd\d+\.myworkdaysite\.com$", host):
        return "workday", {}
    if host.endswith(".oraclecloud.com") and "/hcmUI/CandidateExperience/" in path:
        return "oracle", {}
    pid = None
    m = re.match(r"^/careers/job/(\d{6,})", path)
    if m:
        pid = m.group(1)
    elif path.rstrip("/") == "/careers" and q.get("pid"):
        pid = q["pid"][0]
    if pid and (host.endswith(".eightfold.ai") or m or q.get("pid")):
        return "eightfold", {"host": host, "pid": pid, "domain": (q.get("domain") or [""])[0]}
    return "page", {}


# --------------------------------------------------------------------------
# the page itself

# Each phrase names the job (or is only ever said of one), so a posting that says "sponsorship is no longer
# available" or "we are not accepting applications from agencies" is not read as closed.
_SUBJ = r"(?:job|position|posting|role|requisition|opening|vacancy|listing|page)"
_CLOSED_WORDS = re.compile(
    r"no longer accepting (?:applications|candidates|applicants)"
    r"|" + _SUBJ + r"(?: you(?:'re| are| were) looking for)?(?: (?:is|has been|was))? no longer "
    r"(?:available|open|active|posted|listed|exists?)"
    r"|" + _SUBJ + r" (?:has|have) (?:been )?(?:filled|closed|expired|removed)"
    r"|this " + _SUBJ + r" (?:is )?(?:closed|expired)"
    r"|may have (?:been )?closed"
    r"|(?:job|position|posting) (?:is )?(?:not found|unavailable)"
    r"|(?:is|are) (?:currently )?not accepting (?:applications|applicants)(?! (?:from|via|by|through|over))"
    r"|applications (?:are|have) (?:now )?closed"
    r"|the job you(?:'re| are) looking for (?:is|was|may|no longer|cannot)",
    re.I)
_JOB_WORD = re.compile(r"\b(?:job|position|posting|role|opening|requisition|application)s?\b", re.I)


def closed_by_words(text):
    """The sentence of a page that says the posting is closed, or "". The wording has to sit next to a word
    about the job, so "this offer is no longer available" in a benefits paragraph does not close anything."""
    for m in _CLOSED_WORDS.finditer(text or ""):
        around = text[max(0, m.start() - 80): m.end() + 80]
        if _JOB_WORD.search(around):
            start = max(text.rfind("\n", 0, m.start()), text.rfind(". ", 0, m.start()) + 1, 0)
            end = min([i for i in (text.find("\n", m.end()), text.find(". ", m.end())) if i >= 0] or [len(text)])
            return " ".join(text[start:end + 1].split())[:200]
    return ""


# --------------------------------------------------------------------------
# the checks

def _result(state, how, today):
    return {"state": state, "how": how, "checked": (today or datetime.date.today()).isoformat()}


def _api_404(fetch, api, today, name):
    status, _, _ = fetch(api)
    if status in (404, 410):
        return _result("closed", "%s says it is gone (HTTP %d)" % (name, status), today)
    if status == 200:
        return _result("open", "%s lists it" % name, today)
    return _result("unknown", "%s answered HTTP %s" % (name, status), today)


def _greenhouse(d, url, fetch, today):
    if d["board"]:
        api = "https://boards-api.greenhouse.io/v1/boards/%s/jobs/%s" % (d["board"], d["id"])
        return _api_404(fetch, api, today, "Greenhouse")
    status, text, final = fetch(url)
    if "error=true" in (final or ""):
        return _result("closed", "Greenhouse sent the job page back to the board (error=true)", today)
    return _page(status, text, today)


def _ashby(d, fetch, today):
    status, text, _ = fetch("https://api.ashbyhq.com/posting-api/job-board/%s" % urllib.parse.quote(d["org"]))
    if status != 200:
        return _result("unknown", "Ashby board answered HTTP %s" % status, today)
    try:
        jobs = json.loads(text).get("jobs")
    except (ValueError, AttributeError):
        jobs = None
    if not isinstance(jobs, list):
        return _result("unknown", "Ashby board was not readable", today)
    if any(str(j.get("id", "")).lower() == d["id"] for j in jobs if isinstance(j, dict)):
        return _result("open", "Ashby lists it", today)
    return _result("closed", "no longer on the company's Ashby board", today)


def _workday(url, fetch, today):
    from jobs import verify                                     # the cxs address is verify.py's knowledge
    api, kind = verify.page_url(url)
    if kind != "workday":
        return _result("unknown", "not a Workday posting link", today)
    status, text, _ = fetch(api)
    if status in (404, 410):
        return _result("closed", "Workday says it is gone (HTTP %d)" % status, today)
    if status != 200:
        return _result("unknown", "Workday answered HTTP %s" % status, today)
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    data = data if isinstance(data, dict) else {}
    if str(data.get("httpStatus")) in ("404", "410"):      # some tenants answer 200 with the error inside
        return _result("closed", "Workday says it is gone (%s)" % data.get("httpStatus"), today)
    info = data.get("jobPostingInfo")
    if not isinstance(info, dict):
        return _result("unknown", "Workday's answer had no posting in it", today)
    if info.get("canApply") is False or info.get("posted") is False:
        return _result("closed", "Workday shows the posting but no longer takes applications", today)
    return _result("open", "Workday lists it", today)


def _oracle(url, fetch, today):
    from jobs import verify                                     # the REST address is verify.py's knowledge
    api, kind = verify.page_url(url)
    if kind != "oracle":
        return _result("unknown", "not an Oracle Cloud posting link", today)
    status, text, _ = fetch(api)
    if status in (404, 410):
        return _result("closed", "Oracle says it is gone (HTTP %d)" % status, today)
    if status != 200:
        return _result("unknown", "Oracle answered HTTP %s" % status, today)
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return _result("unknown", "Oracle's answer had no requisitions in it", today)
    if not items:
        return _result("closed", "the company's Oracle site no longer has it", today)
    end = str((items[0] or {}).get("ExternalPostedEndDate") or "")[:10]
    if end and end < (today or datetime.date.today()).isoformat():
        return _result("closed", "its posting ended on %s" % end, today)
    return _result("open", "Oracle lists it", today)


_SMART_APPLY = re.compile(r'<code[^>]*\bid=["\']?smartApplyData\b["\']?[^>]*>(.*?)</code>', re.S | re.I)


def _eightfold(d, fetch, today):
    q = {"pid": d["pid"]}
    if d["domain"]:
        q["domain"] = d["domain"]
    status, text, _ = fetch("https://%s/careers?%s" % (d["host"], urllib.parse.urlencode(q)))
    if status != 200:
        return _result("unknown", "the careers search answered HTTP %s" % status, today)
    m = _SMART_APPLY.search(text or "")
    try:
        data = json.loads(html.unescape(m.group(1))) if m else None
    except ValueError:
        data = None
    positions = (data or {}).get("positions") if isinstance(data, dict) else None
    if not isinstance(positions, list):
        return _result("unknown", "the careers search page had no positions in it", today)
    if any(str(p.get("id")) == str(d["pid"]) for p in positions if isinstance(p, dict)):
        return _result("open", "the careers search shows it", today)
    if not positions:
        return _result("unknown", "the careers search listed nothing at all", today)
    return _result("closed", "the careers search leaves it out (\"may have closed\")", today)


def _page(status, text, today):
    if status in (404, 410):
        return _result("closed", "the page is gone (HTTP %d)" % status, today)
    said = closed_by_words(text)
    if said:
        return _result("closed", "the page says: %s" % said, today)
    if status == 200 and len(text or "") >= 400:
        return _result("open", "the page still shows the posting", today)
    return _result("unknown", "the page did not say", today)


def _ask_ats(kind, d, url, fetch, today):
    if kind == "greenhouse":
        return _greenhouse(d, url, fetch, today)
    if kind == "ashby":
        return _ashby(d, fetch, today)
    if kind == "lever":
        host = "api.eu.lever.co" if d["eu"] else "api.lever.co"
        return _api_404(fetch, "https://%s/v0/postings/%s/%s" % (host, d["company"], d["id"]), today, "Lever")
    if kind == "smartrecruiters":
        return _api_404(fetch, "https://api.smartrecruiters.com/v1/companies/%s/postings/%s"
                        % (d["company"], d["id"]), today, "SmartRecruiters")
    if kind == "workday":
        return _workday(url, fetch, today)
    if kind == "oracle":
        return _oracle(url, fetch, today)
    return _eightfold(d, fetch, today)


def _from_page(page, today):
    """A verify.page_text result the caller already has: its words decide, and an HTTP 404 in its error
    says the page is gone."""
    m = re.search(r"HTTP Error (\d{3})", page.get("error") or "")
    status = int(m.group(1)) if m else (200 if page.get("readable") else 0)
    return _page(status, page.get("text") or "", today)


def check(url, page=None, fetch=None, today=None):
    """Is this posting open? See the module docstring. Never raises: a failure is "unknown"."""
    fetch = fetch or _get
    if not url:
        return _result("unknown", "no link", today)
    kind, d = ats_of(url)
    try:
        if kind != "page":
            got = _ask_ats(kind, d, url, fetch, today)
            # The ATS did not answer (or this is not really that ATS): a page already in hand still gets
            # its say, but nothing more is fetched for it.
            if got["state"] == "unknown" and page is not None:
                said = _from_page(page, today)
                return said if said["state"] == "closed" else got
            return got
        if page is not None:
            return _from_page(page, today)
        status, text, _ = fetch(url)
        return _page(status, text, today)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return _result("unknown", "could not ask: %s" % type(e).__name__, today)

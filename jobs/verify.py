"""Per-posting eligibility, read from the posting itself.

The feed cannot see sponsorship, citizenship, class standing, graduation
window or pay (proposal §3.1, §3.2). Those are exactly what wastes his
time, so the last word on eligibility comes from the posting's own text.

Shape:
  page_text(url)          fetch a posting and reduce it to plain text
  Verifier                interface: verify(listing_entry, text) -> verdict
  NullVerifier            says "unknown" to everything; free; the default
  LLMVerifier             asks a model; the API key lives here and nowhere else
  verify(...)             fetch, hash, look up the cache, call, store
  answered(verdict)       whether a stored verdict is the verifier's answer, or a row
                          still to be read (nothing yet, an unreadable page, a failed call)
  gate_overruled(...)     why a failed graduation or term gate does not stand on its own
                          quote, or None when it does

The cache is keyed on a hash of the *fetched text* plus the verifier's
identity (implementation, model, prompt version), so an edited posting or a
changed prompt never serves a stale verdict (proposal §5).

A verdict:
  {eligible: True | False | None,        None = could not tell
   checks: {term, degree, graduation, class_standing, sponsorship,
            citizenship, location, clearance}: {ok: bool|None, evidence: str},
   stance: {stance: green|yellow|red|gray, evidence: str, said: str},
   pay: str | None, summary: str, verifier: str}

Only a red-class failure makes eligible False (owner decision, 2026-10-19): a hard gate (term, degree,
graduation window, class standing, location), a citizenship / residency / US-person rule, a clearance, or a
posting that excludes F-1 / CPT / OPT students by name. A posting that will not sponsor is yellow: CPT is
still possible, so failing the sponsorship check alone leaves eligible as the other checks say.
"""

import hashlib
import html
import html.parser
import json
import re
import urllib.error
import urllib.parse
import urllib.request

import env
import workauth

__all__ = [
    "CHECKS",
    "HARD_CHECKS",
    "Verifier",
    "NullVerifier",
    "LLMVerifier",
    "page_url",
    "page_text",
    "text_hash",
    "verify",
    "answered",
    "gate_overruled",
]

CHECKS = ("term", "degree", "graduation", "class_standing", "sponsorship",
          "citizenship", "location", "clearance")

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
       "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")

# Below this, a page is a JavaScript shell, not a posting. A verdict on it
# would be a guess, so it is reported unreadable instead.
MIN_TEXT = 400


# --------------------------------------------------------------------------
# fetching

# The locale segment is optional, and the feed has it in both cases ("en-US", "en-us").
_LOCALE = r"(?:[a-z]{2}-[A-Za-z]{2}/)?"
_WORKDAY = re.compile(
    r"^https://(?P<host>(?P<tenant>[\w-]+)\.wd\d+\.myworkdayjobs\.com)/"
    + _LOCALE + r"(?P<site>[^/?#]+)/(?P<rest>job/[^?#]+)")
# The same kind of site on Workday's shared host, where the tenant is in the path:
# wd3.myworkdaysite.com/recruiting/<tenant>/<site>/job/...
_WORKDAY_SITE = re.compile(
    r"^https://(?P<host>wd\d+\.myworkdaysite\.com)/" + _LOCALE
    + r"recruiting/(?P<tenant>[^/?#]+)/(?P<site>[^/?#]+)/(?P<rest>job/[^?#]+)")


# Oracle Recruiting Cloud's candidate site, also a JavaScript app:
# <host>.oraclecloud.com/hcmUI/CandidateExperience/en/sites/<site>/job/<id> (or .../requisitions/preview/<id>).
_ORACLE = re.compile(
    r"^https://(?P<host>[\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/(?:[\w-]+/)?sites/"
    r"(?P<site>[^/?#]+)/(?:job|requisitions/preview)/(?P<id>\d+)")


def page_url(url):
    """(fetch_url, kind). Workday and Oracle Cloud postings are rendered by JavaScript; their public JSON
    endpoints carry the same description, so fetch those. Everything else is fetched as HTML."""
    m = _WORKDAY.match(url or "") or _WORKDAY_SITE.match(url or "")
    if m:
        return ("https://%s/wday/cxs/%s/%s/%s" % (
            m.group("host"), m.group("tenant"), m.group("site"), m.group("rest")),
            "workday")
    m = _ORACLE.match(url or "")
    if m:
        finder = 'ById;Id="%s",siteNumber=%s' % (m.group("id"), m.group("site"))
        return ("https://%s/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
                "?expand=all&onlyData=true&finder=%s" % (m.group("host"), urllib.parse.quote(finder, safe="")),
                "oracle")
    return url, "html"


def _oracle_text(body):
    """The posting out of Oracle's requisition JSON: title, location, the description, the duties, the
    qualifications, and the skills the requisition lists. "" when the requisition is not there."""
    try:
        items = json.loads(body).get("items") or []
    except (ValueError, AttributeError):
        items = []
    req = items[0] if items and isinstance(items[0], dict) else {}
    parts = [req.get("Title") or "", req.get("PrimaryLocation") or ""]
    for k in ("ShortDescriptionStr", "ExternalDescriptionStr", "ExternalResponsibilitiesStr",
              "ExternalQualificationsStr", "CorporateDescriptionStr"):
        parts.append(html_to_text(req.get(k) or ""))
    listed = [x.get("Skill") or x.get("Name") or "" for x in req.get("skills") or [] if isinstance(x, dict)]
    if any(listed):
        parts.append("Skills: " + ", ".join(x for x in listed if x))
    return "\n".join(p for p in parts if p)


class _Text(html.parser.HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "head", "template"}
    _BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5",
              "h6", "tr", "section", "article", "header", "footer", "td"}

    def __init__(self):
        html.parser.HTMLParser.__init__(self, convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self.skip += 1
        elif tag in self._BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self.skip:
            self.skip -= 1
        elif tag in self._BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(markup):
    p = _Text()
    try:
        p.feed(markup or "")
        p.close()
    except Exception:           # HTMLParser is lenient; this is belt and braces
        pass
    text = "".join(p.out)
    lines = [" ".join(l.split()) for l in text.splitlines()]
    return "\n".join(l for l in lines if l)


def _json_ld_text(markup):
    """schema.org JobPosting description, which many ATS pages embed even
    when the visible page is client-rendered."""
    out = []
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>',
                         markup or "", re.S | re.I):
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            continue
        for d in data if isinstance(data, list) else [data]:
            if isinstance(d, dict) and d.get("@type") == "JobPosting":
                out.append(html_to_text(html.unescape(d.get("description") or "")))
                if d.get("baseSalary"):
                    out.append("Salary: " + json.dumps(d["baseSalary"]))
    return "\n".join(x for x in out if x)


def page_text(url, timeout=30, opener=None):
    """Fetch a posting -> {url, fetched, kind, text, readable, error}.
    Never raises; a failure is a result the UI can show."""
    fetch_url, kind = page_url(url)
    opener = opener or urllib.request.urlopen
    headers = {"User-Agent": _UA,
               "Accept": "application/json" if kind in ("workday", "oracle") else "text/html,*/*"}
    out = {"url": url, "fetched": fetch_url, "kind": kind, "text": "",
           "readable": False, "error": None}
    try:
        with opener(urllib.request.Request(fetch_url, headers=headers), timeout=timeout) as r:
            raw = r.read(3_000_000)
            charset = "utf-8"
            ct = r.headers.get("Content-Type", "") if r.headers else ""
            m = re.search(r"charset=([\w-]+)", ct)
            if m:
                charset = m.group(1)
        body = raw.decode(charset, "replace")
    except (urllib.error.URLError, OSError, ValueError) as e:
        out["error"] = "%s: %s" % (type(e).__name__, e)
        return out

    if kind == "workday":
        try:
            info = json.loads(body).get("jobPostingInfo") or {}
        except (ValueError, AttributeError):
            info = {}
        parts = [info.get("title") or "", info.get("location") or "",
                 " ".join(info.get("additionalLocations") or []),
                 info.get("timeType") or "", info.get("startDate") or "",
                 html_to_text(info.get("jobDescription") or "")]
        text = "\n".join(p for p in parts if p)
    elif kind == "oracle":
        text = _oracle_text(body)
    else:
        text = _json_ld_text(body)
        visible = html_to_text(body)
        if len(visible) > len(text):
            text = text + "\n" + visible if text else visible
    out["text"] = text.strip()
    out["readable"] = len(out["text"]) >= MIN_TEXT
    if not out["readable"] and not out["error"]:
        out["error"] = "Page has no readable posting text (%d chars)." % len(out["text"])
    return out


def text_hash(text):
    norm = " ".join((text or "").split())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# verifiers

def _unknown(summary, verifier):
    return {"eligible": None,
            "checks": {c: {"ok": None, "evidence": ""} for c in CHECKS},
            "stance": {"stance": "gray", "evidence": "", "said": "unclear"},
            "pay": None, "summary": summary, "verifier": verifier}


class Verifier(object):
    """Interface. `name` must change whenever the verdict for the same text
    could change (model, prompt), because it is half of the cache key."""

    name = "abstract"

    def verify(self, entry, text):
        raise NotImplementedError


class NullVerifier(Verifier):
    """Reads nothing, decides nothing. The default until he opts in to
    paying for LLM verification, and the stand-in for tests."""

    name = "null/1"

    def verify(self, entry, text):
        return _unknown("Not verified.", self.name)


# Bumped whenever the prompt or the reading of its answer changes: the verifier's name carries it, and the
# name is half of the cache key, so every cached verdict is read again under the new rules.
_PROMPT_VERSION = 2

# The summaries of a call that gave no answer. Named, because answered() has to tell such a verdict from an
# answer: those rows are read again at the next Prepare.
_CALL_FAILED = "Verifier call failed: "
_BAD_ANSWER = "Verifier answer was not readable."

# The checks a "no" on which rules him out. Sponsorship is not one of them: a posting that will not sponsor
# is yellow, and he can still intern on CPT.
HARD_CHECKS = ("term", "degree", "graduation", "class_standing", "location", "citizenship", "clearance")

# The verifier's words for the four stances (workauth.py has the definitions).
_STANCE_WORD = {"sponsors": "green", "no_sponsorship": "yellow", "not_eligible": "red", "unclear": "gray"}

_SYSTEM = """You check internship postings against one candidate's eligibility.
Answer only from the posting text. Quote short evidence, copied word for word from the posting. If the text
does not say, the answer is null, not a guess.

The candidate:
- {candidate}.
- On an F-1 visa; he would do the internship on CPT, which is work authorization. A posting that will not
  sponsor a visa, now or later, does NOT rule him out by itself. He IS ruled out by: a requirement of US
  citizenship, permanent residency (green card) or US-person status (ITAR/EAR); a security clearance; or a
  posting that explicitly excludes F-1, J-1, CPT or OPT students.
- Wants a Summer 2027 internship in the United States. Not a January, spring, fall or multi-season co-op start.

Return one JSON object and nothing else:
{"checks": {
   "term":           {"ok": true|false|null, "evidence": "..."},
   "degree":         {"ok": ..., "evidence": "..."},   // Master's students eligible?
   "graduation":     {"ok": ..., "evidence": "..."},   // window includes his graduation?
   "class_standing": {"ok": ..., "evidence": "..."},   // no freshman/sophomore/junior/undergrad-only/early-career gate?
   "sponsorship":    {"ok": ..., "evidence": "..."},   // false = will not sponsor now or later (CPT still possible)
   "citizenship":    {"ok": ..., "evidence": "..."},   // false = citizenship / permanent residency / US-person rule
   "location":       {"ok": ..., "evidence": "..."},   // a US location?
   "clearance":      {"ok": ..., "evidence": "..."}},  // no clearance / defense requirement?
 "work_auth": {"stance": "sponsors" | "no_sponsorship" | "not_eligible" | "unclear",
               "evidence": "the posting's own sentence, word for word, or empty"},
 "pay": "hourly or salary range as written, or null",
 "summary": "one sentence"}
ok=true means the candidate passes that check; false means the text rules him out.
work_auth.stance: sponsors = offers visa sponsorship or welcomes F-1/CPT/OPT/international students;
no_sponsorship = will not sponsor now or later, no H-1B, or "authorized to work without sponsorship";
not_eligible = citizenship, permanent residency, US-person, clearance, or F-1/J-1/CPT/OPT excluded by name;
unclear = nothing said, only "must be authorized to work in the US", or hedged wording ("may require").
"""

def api_error(e):
    """An HTTPError from the Messages API, as a sentence worth showing.

    urllib puts the reason in the response body and leaves it out of str(e), so "HTTP Error 400: Bad
    Request" is all the tab would otherwise get -- true and useless. The body says whether it is a bad
    model name, an expired key or an empty credit balance.
    """
    body = ""
    try:
        body = e.read().decode("utf-8", "replace").strip()
    except Exception:                                        # noqa: BLE001 - never hide the real error
        pass
    try:
        import json as _json
        msg = _json.loads(body)["error"]["message"]
    except Exception:                                        # noqa: BLE001
        msg = body[:300]
    return "HTTP %s%s" % (getattr(e, "code", "?"), ": " + msg if msg else "")



def candidate():
    """His degree, school and graduation for the prompt, from TODAY_CANDIDATE in .env: his own facts stay out
    of the source. Without it the verifier knows only that he is a master's student, and graduation windows
    come back unknown."""
    return env.get("TODAY_CANDIDATE", "").strip().rstrip(".") or "Master's student (graduation date not given)"


def system_prompt():
    return _SYSTEM.replace("{candidate}", candidate())


class LLMVerifier(Verifier):
    """Anthropic Messages API over urllib (no SDK; the core stays
    dependency-free). The key is passed in by batch.py from the jobs-only
    setting and is never logged, stored or returned."""

    # Haiku 4.5 reached its earliest retirement date on 2026-10-15; Haiku 5.5 is the current small model.
    def __init__(self, api_key, model="claude-haiku-5-5", transport=None,
                 max_chars=24000, timeout=60):
        if not api_key:
            raise ValueError("LLMVerifier needs an API key")
        self._key = api_key
        self.model = model
        self.max_chars = max_chars
        self.timeout = timeout
        self._transport = transport or self._post
        self.name = "llm/%s/p%d" % (model, _PROMPT_VERSION)

    def __repr__(self):
        return "LLMVerifier(model=%r)" % self.model         # never the key

    def _post(self, payload):
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=json.dumps(payload).encode("utf-8"),
            headers={"x-api-key": self._key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def verify(self, entry, text):
        user = "Company: %s\nRole: %s\nListed cities: %s\n\nPosting text:\n%s" % (
            entry.get("company"), entry.get("title"),
            entry.get("city") or "", (text or "")[:self.max_chars])
        # Haiku 5.5 thinks before it answers unless told not to. On 2026-10-19 that took 400-600 of the 900
        # tokens and cut two answers in three off before the JSON closed, so nothing was ever cached. A
        # checklist read from the posting needs no thinking, and the room goes to the answer.
        payload = {"model": self.model, "max_tokens": 1200, "thinking": {"type": "disabled"},
                   "system": system_prompt(),
                   "messages": [{"role": "user", "content": user}]}
        try:
            resp = self._transport(payload)
        except urllib.error.HTTPError as e:                  # before URLError: HTTPError is a subclass
            v = _unknown(_CALL_FAILED + "%s." % api_error(e), self.name)
            v["transient"] = True       # do not cache
            return v
        except (urllib.error.URLError, OSError, ValueError) as e:
            v = _unknown(_CALL_FAILED + "%s." % type(e).__name__, self.name)
            v["transient"] = True       # do not cache
            return v
        return self.parse(resp)

    def parse(self, resp):
        try:
            text = "".join(b.get("text", "") for b in resp.get("content", [])
                           if b.get("type") == "text")
            m = re.search(r"\{.*\}", text, re.S)
            data = json.loads(m.group(0)) if m else None
        except (AttributeError, ValueError, TypeError):
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("checks"), dict):
            v = _unknown(_BAD_ANSWER, self.name)
            v["transient"] = True
            return v
        checks = {}
        for c in CHECKS:
            x = data["checks"].get(c) or {}
            ok = x.get("ok") if isinstance(x, dict) else None
            checks[c] = {"ok": ok if ok in (True, False) else None,
                         "evidence": str((x.get("evidence") if isinstance(x, dict) else "") or "")[:300]}
        stance = _stance(data.get("work_auth"), checks)
        hard = [checks[c]["ok"] for c in HARD_CHECKS]
        if False in hard or stance["stance"] == "red":
            eligible = False
        elif all(o is True for o in hard):
            eligible = True
        else:
            eligible = None
        pay = data.get("pay")
        return {"eligible": eligible, "checks": checks, "stance": stance,
                "pay": pay if isinstance(pay, str) and pay.strip() else None,
                "summary": str(data.get("summary") or "")[:300], "verifier": self.name}


def _stance(raw, checks):
    """The verifier's work-authorization answer -> {"stance", "evidence", "said"}.

    Its stance is taken only as far as its own quote bears it out, read by workauth.py: a red answer whose
    quote does not read red would hide a posting on the model's word alone, and only red hides anything.
    So a red or yellow answer is kept when the quote reads at least that severe; otherwise the quote's own
    reading stands (gray when it says nothing). A green answer is kept when the quote is not worse. With no
    work_auth block at all (an answer in the old shape), a failed citizenship or clearance check whose quote
    reads red is the evidence."""
    raw = raw if isinstance(raw, dict) else {}
    said = _STANCE_WORD.get(str(raw.get("stance") or "").strip().lower(), "")
    evidence = str(raw.get("evidence") or "")[:300]
    if not evidence:
        for name in ("citizenship", "clearance", "sponsorship"):
            c = checks.get(name) or {}
            if c.get("ok") is False and c.get("evidence"):
                evidence = c["evidence"]
                break
    read = workauth.stance(evidence)["stance"] if evidence else "gray"
    order = workauth.STANCES
    if said in ("red", "yellow"):
        final = said if order.index(read) <= order.index(said) else read
    elif said == "green":
        final = "green" if read in ("green", "gray") else read
    else:
        final = read
    return {"stance": final, "evidence": evidence, "said": said or "unclear"}


# --------------------------------------------------------------------------
# the cached path

def verify(entry, verifier, cache_get, cache_put, fetch=None):
    """entry: a rank.score() entry (needs url, company, title, city).
    cache_get(hash, name) / cache_put(hash, name, verdict, url) are bound
    to state.get_verdict / put_verdict by batch.py.

    Returns the verdict plus {page_hash, cached, readable, error}. An
    unreadable page or a failed call is never cached, so it is retried on
    the next run rather than remembered as "unknown" forever."""
    fetch = fetch or page_text
    page = fetch(entry.get("url") or "")
    if not page["readable"]:
        # Summary is the sentence for him, error the raw reason. Making them the same string had the tab
        # printing it twice; job boards refuse a plain fetch often, so this line is seen a lot.
        why = page["error"] or "the page could not be read"
        v = _unknown("Could not read the posting: %s." % why.rstrip("."), verifier.name)
        v.update(page_hash=None, cached=False, readable=False, error=page["error"])
        return v
    h = text_hash(page["text"])
    hit = cache_get(h, verifier.name)
    if hit is not None:
        hit = dict(hit, page_hash=h, cached=True, readable=True, error=None)
        return hit
    v = verifier.verify(entry, page["text"])
    if not v.pop("transient", False) and verifier.name != NullVerifier.name:
        cache_put(h, verifier.name, v, entry.get("url"))
    v.update(page_hash=h, cached=False, readable=True, error=None)
    return v


def answered(verdict):
    """True when a stored verdict is the verifier's answer about the posting: the page was read and the answer
    came back whole. False for no verdict, an unreadable page, a call that failed or came back garbled, and the
    stand-in a row gets when there is no key. Prepare has the verifier read every open row this says False for
    (batch.check_postings), so an answer is never paid for twice and a failure is tried again."""
    v = verdict or {}
    if not v.get("readable") or not v.get("page_hash") or v.get("verifier") == NullVerifier.name:
        return False
    summary = str(v.get("summary") or "")
    return not (summary.startswith(_CALL_FAILED) or summary == _BAD_ANSWER)



# --------------------------------------------------------------------------
# a failed gate stands only as far as its own quote bears it out

# The model reads what a posting says far better than what it means for him. In one batch (2026-11-07) it
# failed the graduation gate on "November 2027 or later", "between December 2027 and June 2028" and "Fall 2027
# or Spring 2028" for a December 2027 graduate, and failed the term gate on postings that only leave the
# season unsaid: 7 of the 9 red rows. The work-authorization stance already has to be borne out by its own
# quote (_stance); these two gates get the same rule, read here without a model. A failed graduation gate
# stands when the quoted window leaves his graduation month out. A failed term gate stands when the quote
# names a start other than Summer 2027. Where the words cannot be read either way, the model's answer stands.

TERM_YEAR = 2027                        # the summer he wants (the prompt says so in words)

_MONTH = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"), 1)}
_MONTH.update({m[:3]: i for m, i in list(_MONTH.items())})
_MONTH["sept"] = 9
# A graduation season as the months it can mean: a fall graduation is a December one at most schools.
_SEASON = {"spring": (1, 5), "summer": (6, 8), "fall": (9, 12), "autumn": (9, 12)}
_DATE = re.compile(r"\b(?:(?P<mon>%s)\.?|(?P<season>spring|summer|fall|autumn))\s+(?:of\s+)?(?P<year>20\d\d)\b"
                   % "|".join(sorted(_MONTH, key=len, reverse=True)), re.I)
_LATER = re.compile(r"^\s*,?\s*(?:(?:or|and)\s+(?:later|after|beyond)|onwards?\b|or\s+thereafter)", re.I)
_EARLIER = re.compile(r"^\s*,?\s*(?:or|and)\s+(?:earlier|before|sooner)", re.I)
_RANGE_OPEN = re.compile(r"\b(?:between|from)\s*$", re.I)
_RANGE_JOIN = re.compile(r"^\s*(?:and|to|through|thru|until|-|\u2013|\u2014)\s*$", re.I)
# A start that is not Summer 2027, as the term quote might name it. May to September are summer here.
_OTHER_TERM = re.compile(
    r"\b(?:spring|fall|autumn|winter|co-?op|multi-?season|year[- ]round|immediate(?:ly)?|asap|as\s+soon\s+as\s+"
    r"possible|part[- ]time|(?:[4-9]|1[0-2]|four|five|six|seven|eight|nine|ten|eleven|twelve)[- ]months?|"
    r"january|february|march|april|october|november|december|jan|feb|mar|apr|oct|nov|dec)\b", re.I)

# The model saying the posting does not state a start: "no Summer 2027 start stated", "does not state ...".
_UNSAID = re.compile(r"\b(?:not|no|n't)\b[^.;]{0,60}?\b(?:state[sd]?|mention(?:s|ed)?|specif(?:y|ies|ied)|says?|said|"
                     r"given|listed)\b|\bunstated\b|\bunspecified\b", re.I)
_SUMMER = re.compile(r"\b(?:summer|may|june|july|august|aug|sept?|september)\b", re.I)


def _months(m):
    """A _DATE match -> (first, last) month it can mean, counted as year * 12 + month."""
    y = int(m.group("year"))
    if m.group("mon"):
        k = _MONTH[m.group("mon").lower().rstrip(".")]
        return y * 12 + k, y * 12 + k
    a, b = _SEASON[m.group("season").lower()]
    return y * 12 + a, y * 12 + b


def _window(text):
    """The graduation window a quote states, from its first "graduat..." on -> [(lo, hi)], any one of which
    will do, in months (None = open at that end). [] when no date follows the word."""
    at = re.search(r"graduat", text, re.I)
    if not at:
        return []
    t = text[at.start():]
    ms = list(_DATE.finditer(t))
    spans, k = [], 0
    while k < len(ms):
        m = ms[k]
        lo, hi = _months(m)
        before = t[ms[k - 1].end() if k else 0:m.start()]
        if k + 1 < len(ms):
            join = t[m.end():ms[k + 1].start()]
            if _RANGE_JOIN.match(join) and (_RANGE_OPEN.search(before) or join.strip() in ("-", "\u2013", "\u2014")):
                spans.append((lo, _months(ms[k + 1])[1]))
                k += 2
                continue
        after = t[m.end():m.end() + 25]
        if _LATER.match(after):
            spans.append((lo, None))
        elif _EARLIER.match(after):
            spans.append((None, hi))
        # The longer phrase first: "no later than" holds "later than", "on or before" holds "before".
        elif re.search(r"(?:no\s+later\s+than|\bby|on\s+or\s+before)\s*$", before, re.I):
            spans.append((None, hi))
        elif re.search(r"(?:\bbefore|\bprior\s+to)\s*$", before, re.I):
            spans.append((None, lo - 1))
        elif re.search(r"(?:no\s+earlier\s+than|on\s+or\s+after)\s*$", before, re.I):
            spans.append((lo, None))
        elif re.search(r"\bafter\s*$|\blater\s+than\s*$", before, re.I):
            spans.append((hi + 1, None))
        else:
            spans.append((lo, hi))
        k += 1
    return spans


def his_graduation(text=None):
    """His graduation month (year * 12 + month) from TODAY_CANDIDATE, or None when it gives none."""
    t = text if text is not None else candidate()
    at = re.search(r"graduat", t, re.I)
    m = _DATE.search(t, at.start() if at else 0)
    return _months(m)[1] if m else None


def _month_words(n):
    y, k = divmod(n - 1, 12)
    return "%s %d" % (("January", "February", "March", "April", "May", "June", "July", "August", "September",
                       "October", "November", "December")[k], y)


def gate_overruled(name, evidence, graduation=None):
    """Why a failed hard gate does not stand on its own quote -> a short reason, or None when it stands.

    graduation  the quoted window includes his graduation month (graduation, default his_graduation()):
                "November 2027 or later", "between December 2027 and June 2028", "Fall 2027 or Spring 2028"
    term        the quote names Summer 2027, or no start at all: a posting that only leaves the season unsaid
                has not ruled him out, and the prompt asks for null then, not false. A quote that names
                another season, a co-op, a start month outside May to September or another year stands.
    Any other gate, an empty quote, or words that cannot be read either way: None, so the model's answer
    stands. Pure but for reading TODAY_CANDIDATE, and run on every read, so it reaches rows checked before it.
    """
    text = " ".join(str(evidence or "").split())
    if not text:
        return None
    if name == "graduation":
        g = graduation if graduation is not None else his_graduation()
        spans = _window(text) if g is not None else []
        if any((lo is None or lo <= g) and (hi is None or g <= hi) for lo, hi in spans):
            return "the quoted window includes your %s graduation" % _month_words(g)
        return None
    if name == "term":
        rest = re.sub(r"[^.;]*graduat[^.;]*[.;]?", " ", text, flags=re.I)      # its graduation words are not a term
        if _OTHER_TERM.search(rest):
            return None
        if any(int(y) != TERM_YEAR for y in re.findall(r"\b(20\d\d)\b", rest)):
            return None
        if _UNSAID.search(text):
            return "the posting leaves its start unsaid, which is not a no"
        if _SUMMER.search(rest) and str(TERM_YEAR) in rest:
            return "the quote names a Summer %d start" % TERM_YEAR
        return "the quote names no start other than Summer %d" % TERM_YEAR
    return None

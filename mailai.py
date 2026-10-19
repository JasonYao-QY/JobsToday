# -*- coding: utf-8 -*-
"""A second reading, by a model, of the job mail the rules find ambiguous. Approved by him on 2026-10-19 for
this one purpose; everything else about mail stays in mail.py's rules.

When it is asked (mail.ambiguity says why, and nothing else is ever sent):
  - job mail the rules read as no event at all
  - mail whose words point at two different events (a rejection and an interview, say)
  - an assessment with no deadline found
  - a company read only from the sender's domain or from the assessment platform's name

What is sent: the subject, the sender's domain (not the address), the date it was sent, and the body cut to
4,000 characters, with quoted history and the signature taken off and email addresses and phone numbers
masked. What comes back must be strict JSON:
    {"kind", "company", "role", "due_iso", "tz", "confidence", "evidence"}
evidence is a quote from the mail. An answer whose quote is not in the mail is thrown away; a company or
role that the mail does not contain is not used; a deadline is used only for an assessment with none
found, and never one at or before the send time.

Each message is asked once: answers are kept by Message-ID in jobs-data/mailai.json (personal data, never
committed). Any failure (no key, no network, a refusal, malformed JSON) leaves the rules' reading as it was.

Public: Reader, from_env, MODEL
"""

import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request

import env
import mail
import tracker
from store import APP_DIR, load_json, save_json

__all__ = ["Reader", "from_env", "MODEL"]

# Cheap and current (checked 2026-10-19 against Anthropic's model status table).
MODEL = "claude-haiku-5-5"
KEY_NAME = "TODAY_LLM_KEY"
CACHE_PATH = os.path.join(APP_DIR, "jobs-data", "mailai.json")
MAX_BODY = 4000
KINDS = ("applied", "oa", "oa_done", "interview", "rejection", "offer", "other")
PROMPT_VERSION = 2                     # 2: thinking off (a version 1 answer could be cut off before its JSON)

SYSTEM = """You read one email a student received while applying for internships, and say what it is.

kind, exactly one of:
- applied: confirms an application he submitted was received or is under review
- oa: invites him to take an assessment (coding test, HireVue or other one-way video, AI interviewer,
  aptitude or game test, take-home), or reminds him of one, or re-sends its link
- oa_done: confirms he completed or submitted an assessment
- interview: asks him to schedule, book or confirm an interview or recruiter call, or confirms one
- rejection: a decision not to move forward with him, including "the position has been filled"
- offer: an offer is extended
- other: anything else (job alerts, newsletters, events, surveys, verification codes, reminders to finish an
  application he never submitted, notices that an assessment link expired)

company: the employer's usual name, never the platform (not Workday, Greenhouse, HackerRank, CodeSignal,
Criteria). Empty if not job related. role: the role exactly as the email names it, or empty.
due_iso: for oa or interview only, the deadline he must act by, as ISO 8601 with offset, or null. Relative
windows ("within 7 days") count from the Sent time given. Never the Sent time itself.
tz: the time zone the email states for the deadline, or null.
confidence: 0 to 1.
evidence: one short exact quote (under 200 characters) from the email that shows the kind, copied
character for character.

Answer with that JSON object only."""


_QUOTED = re.compile(r"^(?:on .{0,120} wrote:|-----original message-----|from: .*\n(?:sent|date): )",
                     re.I | re.M)
_SIGN_OFF = re.compile(r"^\s*(?:best|best regards|kind regards|regards|sincerely|thanks|thank you|warmly|cheers|"
                       r"all the best|best wishes)[,!.]?\s*$", re.I | re.M)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")


def trimmed(body):
    """The body as it is sent: quoted history and the signature cut, addresses and phone numbers masked,
    at most MAX_BODY characters."""
    text = body or ""
    m = _QUOTED.search(text)
    if m:
        text = text[:m.start()]
    lines = text.split("\n")
    for i in range(len(lines) - 1, max(-1, len(lines) - 12), -1):
        if _SIGN_OFF.match(lines[i]):
            text = "\n".join(lines[:i + 1])
            break
    text = _EMAIL.sub("[email]", text)
    text = _PHONE.sub("[phone]", text)
    return text[:MAX_BODY]


def _flat(s):
    return " ".join((s or "").lower().replace("’", "'").split())


def _quoted(quote, subject, body):
    q = _flat(quote)
    return len(q) >= 8 and q in _flat(subject + "\n" + body)


def _parse(text):
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("kind") not in KINDS:
        return None
    return data


class Reader(object):
    """Asks the Messages API about one message at a time, over urllib like the rest of the app (no SDK).
    The key is held here and never logged, stored or returned."""

    def __init__(self, api_key, cache_path=CACHE_PATH, transport=None, model=MODEL, timeout=60):
        if not api_key:
            raise ValueError("Reader needs an API key")
        self._key = api_key
        self.model = model
        self.cache_path = cache_path
        self.timeout = timeout
        self._transport = transport or self._post
        self._cache = None
        self.asked = 0                     # calls made this run (the cache answers the rest)

    def __repr__(self):
        return "Reader(model=%r)" % self.model

    def _post(self, payload):
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages", data=json.dumps(payload).encode("utf-8"),
            headers={"x-api-key": self._key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def _load(self):
        if self._cache is None:
            data = load_json(self.cache_path, {})
            self._cache = data if isinstance(data, dict) else {}
        return self._cache

    def ask(self, hd, body):
        """The model's answer about one message (cached by Message-ID), or None on any failure."""
        key = (hd.get("msgid") or "").strip("<>")
        cache = self._load()
        tag = "%s/v%d" % (self.model, PROMPT_VERSION)
        if key and key in cache and cache[key].get("model") == tag:
            return cache[key].get("answer")
        user = "Subject: %s\nFrom domain: %s\nSent: %s\n\n%s" % (
            hd.get("subject") or "", (hd.get("from_addr") or "").split("@")[-1], hd.get("sent") or hd.get("date"),
            trimmed(body))
        # Haiku 5.5 thinks before it answers unless told not to, and the thinking used up the token budget
        # before the JSON was written (2026-10-19). Reading one mail needs no thinking.
        payload = {"model": self.model, "max_tokens": 500, "thinking": {"type": "disabled"}, "system": SYSTEM,
                   "messages": [{"role": "user", "content": user}]}
        try:
            self.asked += 1
            resp = self._transport(payload)
            text = "".join(b.get("text", "") for b in (resp.get("content") or []) if b.get("type") == "text")
            cut_off = resp.get("stop_reason") == "max_tokens"
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, AttributeError):
            return None                    # not cached: asked again at the next scan
        if cut_off:
            return None                    # an answer that ran out of room is not an answer; asked again later
        answer = _parse(text)
        if key:
            cache[key] = {"model": tag, "answer": answer}
            try:
                save_json(self.cache_path, cache)
            except OSError:
                pass
        return answer

    def review(self, acct, hd, body, item, make):
        """The rules' item, changed where the model's answer is both needed (mail.ambiguity) and borne out by
        the mail. `make(kind, platform)` builds an item the way the rules would for another kind."""
        why = mail.ambiguity(hd, body, item)
        if not why:
            return item
        answer = self.ask(hd, body)
        if not answer:
            return item
        mailtext = trimmed(body)
        if not _quoted(answer.get("evidence") or "", hd.get("subject") or "", mailtext):
            return item                    # the quote is not in the mail: none of the answer is used
        try:
            sure = float(answer.get("confidence") or 0)
        except (TypeError, ValueError):
            sure = 0.0
        changed = []
        kind = answer.get("kind")
        if ("no event" in why or "conflict" in why) and sure >= 0.6:
            if kind == "other" and item is not None and "no event" not in why:
                pass                       # the rules saw an event; "other" from the model is not enough
            elif kind != "other" and (item is None or kind != item["kind"]):
                platform = (item or {}).get("platform") or mail.platform_words(_flat(hd.get("subject", "") + " " +
                                                                                     body[:900]))
                new = make(kind, platform)
                if item is not None:
                    new["company"] = item["company"]
                item = new
                changed.append("kind")
        if item is None:
            return None
        company = (answer.get("company") or "").strip()
        # Only an employer the mail names, never a platform's name (the model sometimes answers "HackerRank"
        # however it is told), and only when it says more than the rules already did.
        if "weak company" in why and company and mail.plausible_company(company) \
                and _flat(company.split()[0]) in _flat(hd.get("subject", "") + " " + body) \
                and not tracker.same_company(company, item.get("company") or ""):
            item["company"] = company[:60]
            changed.append("company")
        role = (answer.get("role") or "").strip()
        if not item.get("role") and role and _flat(role) in _flat(hd.get("subject", "") + " " + body):
            item["role"] = role[:110]
            changed.append("role")
        if item["kind"] in ("oa", "interview") and not item.get("due") and answer.get("due_iso"):
            due = _local(answer["due_iso"], hd)
            if due:
                item["due"] = due
                item["detail"] = " · ".join(x for x in (item.get("detail", "").replace("no deadline found", "")
                                                        .strip(" ·"), "closes " + mail.fmt_when(due)) if x)
                changed.append("due")
        if changed:
            item["ai"] = {"model": self.model, "changed": changed, "evidence": (answer.get("evidence") or "")[:200]}
        return item


def _local(due_iso, hd):
    """The model's deadline as his local "YYYY-MM-DD HH:MM", or "" when it is not usable: unparseable, or at
    or before the time the mail was sent."""
    try:
        d = dt.datetime.fromisoformat(str(due_iso).replace("Z", "+00:00"))
    except ValueError:
        return ""
    d = d if d.tzinfo else d.astimezone()
    sent = mail._sent_at(hd.get("date"), hd.get("sent"))
    if d <= sent + dt.timedelta(minutes=2):
        return ""
    return d.astimezone().strftime("%Y-%m-%d %H:%M")


def from_env(cache_path=None, transport=None):
    """A Reader when TODAY_LLM_KEY is set, else None (the rules alone)."""
    key = env.get(KEY_NAME)
    if not key:
        return None
    return Reader(key, cache_path=cache_path or CACHE_PATH, transport=transport)

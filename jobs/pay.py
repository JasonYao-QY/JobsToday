# -*- coding: utf-8 -*-
"""Expected pay for a posting: its own figure when that holds up, our estimate when it does not.

Pure. Text in, a small dict out; no I/O, no network, no key. batch.py decides where the text comes
from (the posting page it fetched, or the "pay as written" line the verifier returned).

  read(text)       the pay figure a posting states, or why none could be taken from it
  check(figure)    None when the figure is one an intern could be paid, else what is wrong with it
  estimate(...)    our own number for a firm tier and track
  expected(...)    the dict a row carries: dollars an hour, where the number came from, and a sentence
                   saying so in words he can check against the posting

Everything ends up in dollars an hour, because postings do not agree on a scale. The same ten weeks are
quoted as $45 an hour, $8,100 a month, $4,900 a week, $6,500 twice a month and "base salary $250,000",
and a column of those cannot be compared by eye. The posting's own words are kept beside the converted
figure so the conversion can be checked.

A posting's figure is replaced by the estimate only when it does not hold up: no unit and no way to tell
one from the size of the number, a low end above the high end, an hourly rate no internship pays, or a
range so wide it says nothing ("$60,000 - $250,000"). A wide but real range, such as a firm quoting one
band for every degree level, is kept as posted.

Reading a whole page with patterns is less sure than reading one line, so it is stricter: a figure
counts only with its own unit or a pay word in the sentences around it, and money that is plainly
something else (a sign-on bonus, a housing stipend, assets under management) is passed over.
"""

import json
import re

__all__ = [
    "ESTIMATES",
    "HOURS",
    "read",
    "check",
    "hourly",
    "estimate",
    "expected",
]

# Hours behind one unit of each pay period, at 40 hours a week and 2,080 a year.
HOURS = {"hour": 1.0, "week": 40.0, "biweek": 80.0, "semimonth": 2080 / 24.0,
         "month": 2080 / 12.0, "year": 2080.0}

# What an internship can pay, in dollars an hour. Outside this a figure is some other kind of number.
MIN_HOURLY, MAX_HOURLY = 10.0, 250.0
# High end over low end. Past this a range is a company-wide band, not this role's pay.
MAX_SPREAD = 3.0

# Our own numbers, dollars an hour, by the ranker's firm tier and track. They were set from the figures
# postings themselves gave: about thirty read through the Jobs tab by 2026-10-03, plus the trading-firm
# and big-tech postings checked by hand that day. They are his to change; nothing else depends on them.
ESTIMATES = {
    "top-tier firm": {"finance": 115, "swe": 60},
    "strong firm": {"finance": 70, "swe": 50},
    "large firm": {"finance": 38, "swe": 38},
    None: {"finance": 30, "swe": 30},
}
_TIER_WORDS = {None: "a firm in no tier"}
_TRACK_WORDS = {"finance": "finance", "swe": "software"}

_T = lambda p: re.compile(p, re.I)

_NUM = r"(\d[\d,]*(?:\.\d+)?)\s?([kK]\b)?"
_INLINE_UNIT = r"(?:\s?(?:USD)?\s?(?:/|per\s)\s?(?:hour|hr|week|wk|month|mo|year|yr)\b\.?)?"
# "$45", "$45.00–$51.00", "$8,100 – 11,800", "$45/hr - $51/hr", "$120k to $150k", "USD 45"
_FIGURE = _T(r"(?:\$|\bUSD\s?)\s?" + _NUM + _INLINE_UNIT
             + r"(?:\s*(?:-|–|—|\bto\b|\band\b)\s*(?:\$|USD\s?)?\s?" + _NUM + r")?")

_UNIT_WORDS = [
    # longest first, so "semi-monthly" is not read as "monthly"
    (r"semi[- ]?monthly|twice (?:a|per) month", "semimonth"),
    (r"bi[- ]?weekly|every (?:two|2) weeks", "biweek"),
    (r"hourly|(?:/|per|an|each)\s*(?:hour|hr)\b", "hour"),
    (r"weekly|(?:/|per|a|each)\s*(?:week|wk)\b", "week"),
    (r"monthly|(?:/|per|a|each)\s*(?:month|mo)\b", "month"),
    (r"annual(?:ly|ized|ised)?|yearly|(?:/|per|a|each)\s*(?:year|yr|annum)\b", "year"),
]
_UNIT = _T("|".join("(?P<u%d>%s)" % (i, p) for i, (p, _) in enumerate(_UNIT_WORDS)))
_TOTAL = _T(r"^\s*(?:total\s*)?(?:for|over)\s+(?:the\s+|a\s+)?(\d{1,2})[\s-]*weeks?\b")

# A figure with no unit of its own still counts when the text around it is about pay.
_PAY_WORD = _T(r"\bpay\b|\bpaid\b|salar|compensat|\bwage|stipend|\bearn")
# Money that is not the pay. Looked for right beside the figure, never across the sentence: "$45 an
# hour plus a housing stipend" is pay, "a housing stipend of $2,500 a month" is not.
_NOT_PAY = _T(r"bonus|sign[- ]?on|signing|relocat|housing|allowance|reimburs|tuition|401|[bm]illion"
              r"|trillion|revenue|funding|valuation|\bassets\b|\baum\b|\braised\b|scholarship|prize"
              r"|lump sum|per diem|travel|\bmeal|wellness|commut")
_MASTERS = _T(r"master|\bM\.?S\.?\b|\bgraduate|\bgrad\b")

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“*(\[$])")
_LD_UNITS = {"HOUR": "hour", "WEEK": "week", "MONTH": "month", "YEAR": "year"}


def _number(digits, k):
    try:
        n = float(digits.replace(",", ""))
    except ValueError:
        return None
    return n * 1000 if k else n


def _unit_of(match):
    for i, (_, unit) in enumerate(_UNIT_WORDS):
        if match.group("u%d" % i):
            return unit
    return None


def _sentences(text):
    out = []
    for line in (text or "").splitlines():
        line = " ".join(line.split())
        if line:
            out.extend(s for s in _SENTENCE_END.split(line) if s)
    return out


def _clip(s, at, width=120):
    """`s` cut to about `width` characters around position `at`, on word boundaries, for quoting."""
    s = s.strip()
    if len(s) <= width:
        return s
    start = max(0, min(at - width // 3, len(s) - width))
    stop = start + width
    if start:
        start = s.find(" ", start) + 1
    if stop < len(s):
        stop = s.rfind(" ", start, stop)
    return ("… " if start else "") + s[start:stop].strip() + (" …" if stop < len(s) else "")


def _mentions(sentence, hints):
    return any(h and len(h) > 1 and re.search(r"\b%s\b" % re.escape(h), sentence, re.I) for h in hints)


def _from_metadata(line):
    """A figure from the schema.org salary block verify.page_text appends as 'Salary: {...}'."""
    try:
        d = json.loads(line[len("Salary:"):].strip())
        value = d.get("value") if isinstance(d, dict) else None
        if not isinstance(value, dict):
            return None
        low = value.get("minValue", value.get("value"))
        high = value.get("maxValue", low)
        low, high = float(low), float(high)
    except (ValueError, TypeError, AttributeError):
        return None
    unit = _LD_UNITS.get(str(value.get("unitText") or "").upper())
    if low <= 0 or high <= 0:
        return None
    words = "$%s" % _money(low) + ("–$%s" % _money(high) if high != low else "")
    if unit:
        words += " a%s %s" % ("n" if unit == "hour" else "", unit)
    return {"low": low, "high": high, "unit": unit, "weeks": None,
            "words": words + " (the posting's salary metadata)", "masters": False}


def _candidates(text, strict):
    """Every pay figure in `text`, in reading order."""
    sents = _sentences(text)
    out = []
    for i, s in enumerate(sents):
        if s.startswith("Salary: {"):
            fig = _from_metadata(s)
            if fig:
                out.append(fig)
            continue
        around = " ".join(sents[max(0, i - 3):i])         # the sentences leading up to this one
        for m in _FIGURE.finditer(s):
            low = _number(m.group(1), m.group(2))
            high = _number(m.group(3), m.group(4)) if m.group(3) else None
            end = m.end()
            marked = re.search(r"\$|USD", s[m.end(1):m.start(3)]) if m.group(3) else None
            if high is not None and not marked and not low <= high <= 10 * low:
                # "$45 - 10 weeks": the second number is not the top of a range. Stop after the first.
                high, end = None, m.end(2) if m.group(2) else m.end(1)
            if low is None or low <= 0:
                continue
            before, after = s[max(0, m.start() - 90):m.start()], s[end:end + 40]

            unit, weeks = None, None
            total = _TOTAL.match(after)
            near = _UNIT.search(s[m.end(1):end + 14])       # a unit inside or right after the figure
            if total:
                unit, weeks = "total", int(total.group(1))
            elif near:
                unit = _unit_of(near)
            own_unit = unit is not None
            if _NOT_PAY.search(before[-25:]) or (not own_unit and _NOT_PAY.search(after[:30])):
                continue
            talks_pay = bool(_PAY_WORD.search(s) or _PAY_WORD.search(around))
            if strict and not (own_unit or talks_pay):
                continue
            fig = {"low": low, "high": high if high is not None else low, "unit": unit, "weeks": weeks,
                   "words": _clip(s, m.start()) if strict else s.strip(), "sentence": s,
                   "masters": bool(_MASTERS.search(after[:24]))}
            if not own_unit:
                # "weekly base pay of $4,900", "Salary Range (Semi-Monthly Rate): $6,500": the nearest
                # unit word before the figure, in this sentence or the ones leading up to it. Failing
                # that, or when that word turns out to be about something else ("paid weekly. The
                # salary is $95,000"), the size of the number settles the two clear cases.
                earlier = list(_UNIT.finditer(before)) or list(_UNIT.finditer(around[-300:]))
                top = fig["high"]
                by_size = "year" if top >= 20000 else ("hour" if top < 200 else None)
                options = ([_unit_of(earlier[-1])] if earlier else []) + [by_size]
                fig["unit"] = next((u for u in options if u and check(dict(fig, unit=u)) is None),
                                   next((u for u in options if u), None))
            out.append(fig)
    return out


def hourly(figure):
    """(low, high) in dollars an hour, or None when the figure has no unit to convert from."""
    unit = figure.get("unit")
    if unit == "total":
        hours = (figure.get("weeks") or 0) * HOURS["week"]
    else:
        hours = HOURS.get(unit)
    if not hours:
        return None
    return figure["low"] / hours, figure["high"] / hours


def check(figure):
    """None when the figure holds up as internship pay; otherwise what is wrong with it, worded to
    follow "That ": "That is too wide a range to say what this role pays."."""
    rate = hourly(figure)
    if rate is None:
        return "does not say whether it is paid by the hour, the month or the year"
    low, high = rate
    if low > high:
        return "has its low end above its high end"
    if low < MIN_HOURLY or high > MAX_HOURLY:
        return "works out to %s an hour, which no internship pays" % _span(low, high)
    if high > MAX_SPREAD * low:
        return "is too wide a range to say what this role pays"
    return None


def read(text, strict=True, prefer=()):
    """The figure a posting states -> {"figure", "problem", "words"}.

    figure   the first figure that holds up; None when none does. When the posting lists pay by city
             or by degree, the one for a city named in `prefer` wins, then the one marked for Master's
             students, since those are the two he is.
    problem  None, or why the first figure found does not hold up (see check)
    words    the posting's own words around the figure; "" when it gives none

    strict is for whole pages (see the module docstring). The verifier's one-line answer is read with
    strict=False: it is already the pay, so no pay word is asked for.
    """
    found = _candidates(text, strict)
    if not found:
        return {"figure": None, "problem": None, "words": ""}
    sound = [f for f in found if check(f) is None]
    if sound:
        # max() keeps the first of equals, so with nothing to prefer this is the first sound figure.
        best = max(sound, key=lambda f: (_mentions(f.get("sentence", ""), prefer), f["masters"]))
        return {"figure": best, "problem": None, "words": best["words"]}
    return {"figure": None, "problem": check(found[0]), "words": found[0]["words"]}


def estimate(tier=None, track="swe"):
    """Our number, dollars an hour, for a firm tier (the ranker's label, or None) and a track."""
    row = ESTIMATES.get(tier) or ESTIMATES[None]
    return float(row.get(track) or row["swe"])


def _money(x):
    return "{:,.0f}".format(x) if x >= 100 else ("%g" % round(x, 2))


def _span(low, high):
    a, b = int(round(low)), int(round(high))
    return "$%d" % a if a == b else "$%d–%d" % (a, b)


def expected(posting=None, tier=None, track="swe", read_from=None, strict=True, prefer=()):
    """The pay a row shows.

    posting    the text that was read: a posting page, or the verifier's pay line. None when nothing
               has been read, or when the page could not be read.
    tier       the ranker's tier label for the firm, or None; track is "swe" or "finance". Used only
               for the estimate.
    read_from  where `posting` came from: "page", "verifier", "unreadable" (a fetch that failed), or
               None (not tried yet). Stored so the caller knows what has been attempted.
    prefer     city names for the role, used when a posting lists pay by location (see read).

    -> {"low", "high", "source", "text", "note", "posted", "read"}
       low, high  dollars an hour; equal for a single figure
       source     "posting" or "estimate"
       text       what the row shows: "$45–51/hr", or "~$38/hr" for an estimate
       note       one or two sentences: the posting's words and the conversion, or why it is an estimate
       posted     the posting's own words about pay, "" when it gave none
    """
    got = (read(posting, strict=strict, prefer=prefer) if posting
           else {"figure": None, "problem": None, "words": ""})
    fig = got["figure"]
    if fig is not None:
        low, high = hourly(fig)
        note = "The posting says: %s" % got["words"].rstrip(".") + "."
        if fig["unit"] != "hour":
            note += " At 40 hours a week that is %s an hour." % _span(low, high)
        return {"low": round(low, 2), "high": round(high, 2), "source": "posting",
                "text": _span(low, high) + "/hr", "note": note, "posted": got["words"],
                "read": read_from}

    ours = estimate(tier, track)
    who = _TIER_WORDS.get(tier, "a " + tier if tier else _TIER_WORDS[None])
    note = "Our estimate for %s on the %s track." % (who, _TRACK_WORDS.get(track, track))
    if got["problem"]:
        note += " The posting says: %s. That %s." % (got["words"].rstrip("."), got["problem"])
    elif read_from == "unreadable":
        note += " The posting could not be read."
    elif read_from is None:
        note += " The posting has not been read yet."
    else:
        note += " The posting gives no pay figure."
    return {"low": ours, "high": ours, "source": "estimate", "text": "~$%d/hr" % round(ours),
            "note": note, "posted": got["words"], "read": read_from}

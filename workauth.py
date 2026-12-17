# -*- coding: utf-8 -*-
"""What does a text say about work authorization, for someone on F-1 who works on CPT? Leaf module.

Every posting row and every application gets one of four stances (owner decision, 2026-10-19):

  green   "sponsors"        offers visa sponsorship, or welcomes F-1 / CPT / OPT / international students
  yellow  "no sponsorship"  will not sponsor (now or later), no H-1B, "authorized without sponsorship", or an
                            authorization CPT cannot meet (unrestricted, permanent, for any employer). An
                            internship on CPT is still possible, so a yellow posting stays in the batch.
  red     "not eligible"    US citizenship, permanent residency / green card, a security clearance, an
                            ITAR/EAR "U.S. person" rule, or a posting that EXPLICITLY excludes F-1, J-1, CPT or
                            OPT students. Only red keeps anything out: a red posting does not count, and
                            a red rejection bans the company (a red row itself stays in the list until he
                            skips it, 2026-11-06).
  gray    "unclear"         no statement, an unreadable page, or hedged wording ("may require"). A bare "must
                            be authorized to work in the US" is gray, because CPT is that authorization.

Each finding has a kind, and the kind decides the stance (KIND_STANCE):

  sponsors -> green     sponsorship -> yellow     f1, citizenship, clearance -> red
  hedged, authorized -> gray (kept as evidence: the hover shows what was found)

Pure. Text in, a small dict out. Three readings, because the texts differ:

  stance(text)        for posting text, wherever it turns up (a posting page, a verifier's quote, a
                      confirmation email that pastes the posting): every sentence is read and the most
                      severe finding decides, with the sentences that support it kept as evidence.
  restriction(text)   the sentence that closes the role (a red or yellow finding), or None. A sentence that
                      refuses H-1B but welcomes CPT in the same breath does not close it.
  reason(text)        for a rejection email: everything restriction() finds, plus any sentence that ties the
                      decision to work authorization, because in a rejection a mention of it is the reason.

What never counts: equal-opportunity boilerplate (it lists citizenship among the things nobody is judged on),
E-Verify notices, a question on an application form ("Will you now or in the future require sponsorship?"),
a sentence that offers work authorization as an alternative to citizenship, "sponsorship" in its other sense
(a team that sells sponsorships), and, in posting text, the applicant's own answers mailed back to him.

The patterns are tuned against wording postings and ATS mail really use; those sentences are in
tests/test_unit_workauth.py. Change a pattern only together with the sentence that justifies it.
"""

import html
import re

__all__ = ["KIND_LABEL", "KIND_STANCE", "STANCE_LABEL", "STANCES", "RED_KINDS", "stance", "stance_of",
           "restriction", "reason", "worst"]

# The few words the window shows next to the quoted sentence.
KIND_LABEL = {
    "sponsors": "sponsors visas or welcomes F-1/CPT/OPT",
    "sponsorship": "no visa sponsorship",
    "f1": "excludes F-1/CPT/OPT students",
    "citizenship": "citizens or permanent residents only",
    "clearance": "security clearance needed",
    "hedged": "hedged wording",
    "authorized": "must be authorized to work (CPT counts)",
}
KIND_STANCE = {"sponsors": "green", "sponsorship": "yellow", "f1": "red", "citizenship": "red",
               "clearance": "red", "hedged": "gray", "authorized": "gray"}
RED_KINDS = frozenset(k for k, s in KIND_STANCE.items() if s == "red")
# Most severe first: when two findings disagree, the earlier one decides.
STANCES = ("red", "yellow", "green", "gray")
STANCE_LABEL = {"green": "sponsors", "yellow": "no sponsorship", "red": "not eligible", "gray": "unclear"}

MAX_QUOTE = 260
MAX_EVIDENCE = 4


def stance_of(kind):
    """The stance a kind of finding means; gray for anything unknown (an empty kind from old data)."""
    return KIND_STANCE.get(kind or "", "gray")


def worst(stances):
    """The most severe of several stances ("gray" for none)."""
    have = set(stances)
    return next((s for s in STANCES if s in have), "gray")


# --------------------------------------------------------------------------
# text -> sentences

_BLOCK_TAG = re.compile(r"(?i)<br\s*/?>|</(?:p|div|li|ul|ol|tr|td|h[1-6]|table|section)\s*>")
_TAG = re.compile(r"<[^<>]{0,600}>")
# The dots a list is set with, and the typographic characters a page uses where a keyboard has a plain one
# (curly quotes, the no-break space, the dashes). Written as code points: half of them look like ASCII.
_BULLETS = "".join(chr(c) for c in (0x2022, 0x00B7, 0x25AA, 0x25CF, 0x25A0))
_BULLET = re.compile(r"[\r\n]+|\s[" + _BULLETS + r"]\s")
_PLAIN = {0x2019: "'", 0x2018: "'", 0x201C: '"', 0x201D: '"', 0x00A0: " ",
          0x2010: "-", 0x2011: "-", 0x2013: "-", 0x2014: "-"}
# A full stop that does not end a sentence: "U.S. citizen", "e.g. H-1B", "J. P. Morgan". The stops are
# swapped for a private character while splitting and put back afterwards, so a quoted sentence reads as
# it was written. A real sentence end after "U.S." is lost with them, which only makes a quote longer.
_ABBREV = re.compile(r"\b(?:U\.\s?S\.(?:\s?A\.)?|e\.g\.|i\.e\.|etc\.|[Ii]nc\.|[Ll]td\.|[Cc]orp\.|[Nn]o\.|[A-Z]\.)")
_DOT = chr(0x2024)
_END = re.compile(r"(?<=[.!?])[\"')\]*]*\s+(?=[\"'(\[*]*[A-Z0-9])")


def _sentences(text):
    t = html.unescape(_TAG.sub(" ", _BLOCK_TAG.sub("\n", text or ""))).translate(_PLAIN)
    t = t.replace("**", "")                         # markdown bold, which a verifier's quote may keep
    out = []
    for line in _BULLET.split(t):
        line = " ".join(line.split())
        if not line:
            continue
        line = _ABBREV.sub(lambda m: m.group(0).replace(".", _DOT), line)
        out.extend(s.replace(_DOT, ".") for s in _END.split(line) if s)
    return out


def _low(sentence):
    """The sentence as the patterns see it: lower case, "U.S." and "United States" both "us"."""
    s = sentence.lower()
    s = re.sub(r"\bu\.\s?s\.(?:\s?a\.)?(?=\W|$)|\bu\.s\b|\bunited states(?: of america)?\b|\busa\b", "us", s)
    return s.replace("not limited to", "including")


def _quote(sentence, limit=MAX_QUOTE):
    # The window puts its own quotation marks round this, so the ones a verifier wrapped it in come off.
    s = sentence.strip(" *-\"'" + _BULLETS)
    return s if len(s) <= limit else s[:limit - 1].rstrip() + chr(0x2026)


# --------------------------------------------------------------------------
# what is never a finding

_BOILERPLATE = re.compile(
    r"equal (?:employment )?opportunit|without regard to|regardless of|discriminat"
    r"|protected (?:by|characteristic|class|veteran|status)|affirmative action|on the basis of"
    r"|e-?verify|\bform i-?9\b|reasonable accommodation")
# A verifier sometimes adds its own remark to the words it quotes ("No mention of CPT or sponsorship").
_REMARK = re.compile(r"\bno (?:explicit )?(?:mention|statement|language)\b"
                     r"|\bdoes not (?:\w+ )?(?:state|say|specify|mention|address)\b"
                     r"|\bnot (?:\w+ )?(?:stated|mentioned|specified|addressed)\b")
_QUESTION = re.compile(r"\?\s*(?:\[[^\]]*\])?\s*$|^\W*(?:will|do|does|are|is|would|have|can|did) you\b")


# Some ATSs mail the applicant a copy of the form he filled in. "No, I will not require sponsorship" is his
# answer, not their rule.
_OWN_ANSWER = re.compile(r"\bi (?:will|do|am|would|did|have|can|cannot|need|require|don't|won't)\b")


def _skip(low):
    return bool(_BOILERPLATE.search(low) or _REMARK.search(low) or _QUESTION.search(low))


# --------------------------------------------------------------------------
# sponsorship: will not (yellow), will (green)

_NEG = r"\b(?:not|no|unable|cannot|can't|can not|won't|doesn't|don't|isn't|aren't|wouldn't|never|without|nor)\b"
# Between the "not" and the "sponsor": the same clause, and no turn of thought.
_GAP = r"(?:(?!\b(?:but|however|although|though|unless|except|while)\b)[^.;:!?,()]){0,90}?"
_SPONSOR = r"\bsponsor(?:ship|ed|ing|s)?\b"

_NO_SPONSOR = re.compile(_NEG + _GAP + _SPONSOR)
_SPONSOR_NOT = re.compile(
    _SPONSOR + r"[^.;!?()]{0,50}?(?:\b(?:is|are|will|would|can|may|shall)\s*(?:not|n't)(?:\s+be)?\s+"
    r"(?:available|offered|provided|considered|supported|possible|an option|given|extended|eligible)\b"
    r"|\bnot available\b|\bunavailable\b)")
# A structured field: "Visa Sponsorship Available: No", "Visa Sponsorship: No".
_SPONSOR_FIELD_NO = re.compile(_SPONSOR + r"(?:\s+(?:is\s+)?(?:available|offered|provided))?\s*:\s*no\b"
                               r"|" + _SPONSOR + r"\s+(?:is\s+)?(?:available|offered|provided)\s*-\s*no\b")
_SPONSOR_FIELD_YES = re.compile(_SPONSOR + r"(?:\s+(?:is\s+)?(?:available|offered|provided))?\s*:\s*yes\b")
# An authorization CPT cannot meet: "unrestricted work authorization", "authorized to work for any employer".
_UNRESTRICTED = re.compile(
    r"\b(?:unrestricted|permanent|indefinite)\b[^.;!?]{0,30}\b(?:work authori[sz]ation|authori[sz]ation to work"
    r"|right to work)\b"
    r"|\bauthori[sz]ed to work\b[^.;!?]{0,60}\b(?:without restrictions?|on a permanent basis|permanently"
    r"|indefinitely)\b"
    r"|\bpermanently authori[sz]ed\b"
    r"|\b(?:authori[sz]ed|eligible) to work (?:in the us )?for any employer\b")
# "Visa sponsorship is available", "we sponsor H-1B". "May be available" is hedged, not an offer.
_SPONSOR_YES = re.compile(_SPONSOR + r"\s+(?:is|are|will be|can be)\s+"
                          r"(?:available|offered|provided|possible|considered|supported)\b"
                          r"|\bwe (?:do |will |can )?sponsor\b(?! events)|\bwill sponsor\b|\boffers? (?:visa )?sponsorship\b"
                          r"|\b(?:h-?1b|visa) sponsorship (?:is )?(?:available|offered|provided)\b(?!\s*[:-]\s*no\b)")
_INTERNATIONAL_YES = re.compile(r"\binternational students?\b[^.;!?]{0,40}\b(?:welcome|encouraged|eligible|"
                                r"may apply|can apply|are invited)\b|\bopen to international students?\b")
_HEDGE = re.compile(r"\b(?:may|might|could)\b|\bin some cases\b|\bcase[- ]by[- ]case\b")
# "Sponsorship" also means the thing a sports team sells, and what an employer may do for a degree. It is
# the immigration kind when the sentence names immigration, or when it uses one of the frames that kind
# turns up in and does not say which other kind it means.
_IMMIGRATION = re.compile(
    r"\bvisas?\b|immigration|work authori[sz]|employment authori[sz]|authori[sz]ed to work"
    r"|authori[sz]ation to work|eligib(?:le|ility) to work|right to work|\bh-?1b\b|green card"
    r"|(?:for|of) employment")
_FRAME = re.compile(
    r"sponsor(?:ship)? (?:for|of) (?:(?:this|the|an?|any|our|these|all) )?"
    r"(?:positions?|roles?|jobs?|internships?|interns?|programs?|openings?)\b"
    r"|now or (?:at any time )?in the future"
    r"|\b(?:require|requires|requiring|need|needs|needing)\b(?: \w+){0,4} sponsor"
    r"|sponsor (?:candidates|applicants|employees|individuals|students|interns|workers)"
    r"|eligible for (?:\w+ )?sponsorship|\bsponsorship (?:is|are|will|would|can)\b"
    r"|\bsponsorship (?:not |un)?(?:available|offered|provided)\b"
    r"|\b(?:offer|offers|offering|provide|provides|providing)\b(?: \w+){0,3} sponsorship\b"
    r"|^\W*no sponsorship\W*$")
_OTHER_SPONSORSHIP = re.compile(
    r"\b(?:tuition|education(?:al)?|scholarship|certification|training|relocation|event|events|corporate"
    r"|brand|sports?|team|conference|club|charity|community|commercial|media|marketing)\s+sponsor")

# CPT, OPT, F-1 and J-1 are read in their own capitals: "opt out" is everywhere in mail footers.
_F1 = re.compile(r"\b(?:CPT|OPT|F-?1|J-?1)\b(?![ -]?(?:[Oo]ut|[Ii]n)\b)")
_F1_NOT = re.compile(r"\b(?:not|n't)\s+(?:be\s+)?(?:eligible|accepted|supported|considered|able|qualified|open)\b"
                     r"|\bineligible\b|\bcannot\b|\bunable\b|\bexcluded\b"
                     r"|\b(?:do|does|did)\s+not\s+(?:meet|qualify|satisfy)\b")
_F1_YES = re.compile(r"\b(?:accept(?:s|ed)?|welcome[sd]?|encourage[sd]?|eligible to apply|may apply|can apply"
                     r"|open to|is fine|are fine)\b")
# Where a thought turns, a "not" before it no longer governs what follows ("we cannot sponsor H-1B, but
# F-1 students are welcome").
_TURN = re.compile(r"\b(?:but|however|although|though|while|whereas|yet)\b")
# The sentence after a refusal that lists who it covers: "This includes F1-OPT, F1-CPT, H-1B, ..."
_INCLUDES = re.compile(r"^\W*(?:this|that|these|which)?\s*(?:includes?|including|e\.g\.|for example|such as"
                       r"|this applies to|applies to)\b")


_ABBREV_LOW = re.compile(r"\b(?:e\.g|i\.e|etc|vs|incl)\.")


def _clause_before(sentence, at):
    """The text before position `at` in the same clause, after the last turn of thought. The stops of
    "e.g." and "etc." do not end a clause."""
    before = re.split(r"[.;:!?]", _ABBREV_LOW.sub(" ", _low(sentence[:at])))[-1]
    return _TURN.split(before)[-1][-80:]


def _clause_after(sentence, at):
    after = re.split(r"[.;:!?]", _ABBREV_LOW.sub(" ", _low(sentence[at:])))[0]
    return _TURN.split(after)[0][:60]


def _f1_ruled_out(sentence):
    """True when a CPT / OPT / F-1 / J-1 mention in this sentence is refused, False when one is welcomed,
    None when the sentence does neither."""
    found = None
    for m in _F1.finditer(sentence):
        before, after = _clause_before(sentence, m.start()), _clause_after(sentence, m.end())
        if re.search(_NEG, before) or _F1_NOT.search(after):
            return True
        if _F1_YES.search(before) or _F1_YES.search(after):
            found = False
    return found


def _offer(low):
    """The words that offer sponsorship, unless a "not" in the same clause takes the offer back."""
    for m in list(_SPONSOR_YES.finditer(low)) + list(_SPONSOR_FIELD_YES.finditer(low)):
        # Only a "not" right before the offer takes it back ("does not offer sponsorship", "we are not able
        # to offer"); one two clauses earlier is about something else ("not a remote role and visa
        # sponsorship is available").
        if not re.search(_NEG + r"(?:\s+[\w'-]+){0,2}\s*$", low[:m.start()]):
            return m
    return None


def _no_sponsorship(sentence, low):
    """Does the sentence refuse sponsorship (in the immigration sense) or demand an authorization CPT cannot
    meet? A sentence that offers sponsorship is not a refusal, and neither is a hedged one ("may not")."""
    if _offer(low):
        return False
    if _UNRESTRICTED.search(low) and (_MUST.search(low) or "authorized" in low):
        return True
    said_no = _NO_SPONSOR.search(low) or _SPONSOR_NOT.search(low) or _SPONSOR_FIELD_NO.search(low)
    if not said_no:
        return False
    if _HEDGE.search(low[max(0, said_no.start() - 25): said_no.end()]):
        return False
    if _IMMIGRATION.search(low) or _F1.search(sentence):
        return True
    return bool(_FRAME.search(low)) and not _OTHER_SPONSORSHIP.search(low)


def _sponsors(sentence, low):
    """Does the sentence offer sponsorship, or welcome F-1 / CPT / OPT / international students?"""
    if _f1_ruled_out(sentence) is False or _INTERNATIONAL_YES.search(low):
        return True
    m = _offer(low)
    if not m or _OTHER_SPONSORSHIP.search(low) or _HEDGE.search(low[max(0, m.start() - 25): m.end()]):
        return False
    return bool(_IMMIGRATION.search(low) or _FRAME.search(low) or "visa" in m.group(0) or "h-1b" in m.group(0)
                or "h1b" in m.group(0))


# --------------------------------------------------------------------------
# citizenship, permanent residency, US persons

_MUST = re.compile(r"\b(?:must|require|requires|required|requirement|only|limited to|restricted to|mandatory"
                   r"|need to be|needs to be|needed|open to)\b")
_CITIZEN = re.compile(r"\b(?:us|american)\s+citizen(?:s|ship)?\b|\bcitizens?(?:hip)? of the us\b")
_RESIDENT = re.compile(r"\bpermanent residen(?:t|ts|ce|cy)\b|\bgreen card\b")
_US_PERSON = re.compile(
    r"\bmust be (?:an? )?us persons?\b|\bus persons? only\b|\b(?:limited|restricted|open)(?: only)? to us persons?\b"
    r"|\brequires? (?:an? )?us persons?\b|\bus persons?\b[^;!?]{0,60}\b(?:is|are) required\b"
    r"|\bus person status is required\b")
_ITAR = re.compile(r"\bitar\b|international traffic in arms")
_ITAR_BINDS = re.compile(r"\bmust\b|\bonly\b|\bsubject to\b|\brequires? (?:use|access)\b")
# "...or current authorization to work", "...or be eligible to obtain the required authorizations":
# citizenship is one way in, not the only one.
_ALTERNATIVE = re.compile(
    r"\bor\b[^.;!?]{0,110}\b(?:authori[sz]|eligible to (?:obtain|work)|work permit|work visa|valid visa)"
    r"|\band (?:those|anyone|candidates|individuals|applicants|others|students)\b[^.;!?]{0,60}authori[sz]")
# "Certain roles may require US citizenship" is not this role requiring it, and "a passport or permanent
# resident card" is the list of papers every new hire is asked for.
_HEDGED = re.compile(r"\b(?:may|might|could)\b|\bpassport\b|\bresident card\b|\bproof of\b|\bdocumentation\b"
                     r"|\bidentity\b")
_NOT_REQUIRED = re.compile(r"citizen(?:ship)?\b[^.;!?]{0,40}\b(?:is|are) not (?:a )?require"
                           r"|\bnot required to be\b"
                           r"|\bno\b(?: [\w-]+){0,3} (?:citizenship|permanent residen)")


def _citizenship(low):
    if _ALTERNATIVE.search(low) or _NOT_REQUIRED.search(low) or _HEDGED.search(low):
        return False
    if _US_PERSON.search(low):
        return True
    if (_CITIZEN.search(low) or _RESIDENT.search(low)) and _MUST.search(low):
        return True
    return bool(_ITAR.search(low) and _ITAR_BINDS.search(low))


def _hedged_citizenship(low):
    """"Certain roles may require US citizenship": a hedge worth showing, never a reason to block."""
    return bool((_CITIZEN.search(low) or _RESIDENT.search(low) or _US_PERSON.search(low))
                and re.search(r"\b(?:may|might|could)\b", low) and _MUST.search(low))


# --------------------------------------------------------------------------
# clearance

_CLEARANCE = re.compile(r"\b(?:security clearance|secret clearance|top secret|ts/sci|dod clearance)\b")
_CLEARANCE_BINDS = re.compile(r"\b(?:must|require|requires|required|obtain|maintain|hold|possess|active"
                              r"|eligible|eligibility|ability to)\b")
_NO_CLEARANCE = re.compile(r"\bno\b[^.;!?]{0,20}clearance|clearance\b[^.;!?]{0,25}\bnot (?:be )?required"
                           r"|(?:does not|doesn't|do not|don't) require[^.;!?]{0,30}clearance")


def _clearance(low):
    if _NO_CLEARANCE.search(low) or re.search(r"\b(?:may|might|could)\b", low):
        return False
    return bool(_CLEARANCE.search(low) and _CLEARANCE_BINDS.search(low))


# --------------------------------------------------------------------------
# a bare authorization line, and hedged sponsorship: gray, shown as evidence

_AUTHORIZED = re.compile(r"\b(?:authori[sz]ed to work|authori[sz]ation to work|eligible to work|legally (?:able|"
                         r"permitted|allowed) to work|work authori[sz]ation)\b")


def _hedged_sponsorship(low):
    return bool(re.search(_SPONSOR, low) and _HEDGE.search(low) and (_IMMIGRATION.search(low) or _FRAME.search(low))
                and not _OTHER_SPONSORSHIP.search(low))


# --------------------------------------------------------------------------
# the readings

def _kinds(sentence, low):
    """Every kind of finding one sentence makes, most severe first."""
    out = []
    f1 = _f1_ruled_out(sentence)
    refuses = _no_sponsorship(sentence, low)
    # A refusal that names F-1, CPT or OPT among the people it refuses excludes them by name, however far
    # apart the words are: "Individuals with temporary visas such as F-1 (including OPT or CPT) ... are not
    # eligible for hire."
    if f1 or (refuses and f1 is None and _F1.search(sentence)):
        out.append("f1")
    if _citizenship(low):
        out.append("citizenship")
    if _clearance(low):
        out.append("clearance")
    if not out and refuses:
        out.append("sponsorship")
    if _sponsors(sentence, low):
        out.append("sponsors")
    if not out:
        if _hedged_sponsorship(low) or _hedged_citizenship(low):
            out.append("hedged")
        elif _AUTHORIZED.search(low) and _MUST.search(low):
            out.append("authorized")
    return out


def _findings(text, strict=True):
    """[(kind, quote, sentence index)] over the whole text, in reading order. `strict` skips the applicant's
    own answers (posting text); a rejection is read without that filter."""
    out, prev = [], None
    for i, sentence in enumerate(_sentences(text)):
        low = _low(sentence)
        if _skip(low) or (strict and _OWN_ANSWER.search(low)):
            prev = None
            continue
        kinds = _kinds(sentence, low)
        # "We are not considering applicants that require sponsorship. This includes F1-OPT, F1-CPT, H-1B..."
        # The second sentence names F-1 students among the ones refused, so together they exclude them.
        if prev is not None and "f1" not in kinds and _INCLUDES.search(low) and _F1.search(sentence):
            out.append(("f1", _quote(prev) + " " + _quote(sentence, 200), i))
        for k in kinds:
            out.append((k, _quote(sentence), i))
        prev = sentence if "sponsorship" in kinds else None
    return out


def stance(text):
    """The stance posting text takes -> {"stance", "kind", "text", "evidence": [{"stance", "kind", "text"}]}.

    kind/text are the deciding finding (the first of the most severe stance); evidence lists every finding
    worth showing, most severe first, at most MAX_EVIDENCE. Nothing found: gray, kind None, text ""."""
    found = _findings(text)
    if not found:
        return {"stance": "gray", "kind": None, "text": "", "evidence": []}
    seen, evidence = set(), []
    for k, q, _ in sorted(found, key=lambda f: (STANCES.index(stance_of(f[0])), f[2])):
        if (k, q) in seen:
            continue
        seen.add((k, q))
        evidence.append({"stance": stance_of(k), "kind": k, "text": q})
    top = evidence[0]
    return {"stance": top["stance"], "kind": top["kind"], "text": top["text"], "evidence": evidence[:MAX_EVIDENCE]}


def restriction(text):
    """The sentence of posting text that closes the role to a candidate who needs work authorization:
    the most severe red finding, else the first yellow one -> {"kind", "text"} or None. A yellow sentence
    that welcomes CPT or OPT in the same breath does not close anything."""
    found = _findings(text)
    welcomed = {i for k, _, i in found if k == "sponsors"}
    reds = [(k, q) for k, q, _ in found if k in RED_KINDS]
    if reds:
        return {"kind": reds[0][0], "text": reds[0][1]}
    for k, q, i in found:
        if k == "sponsorship" and i not in welcomed:
            return {"kind": k, "text": q}
    return None


# In a rejection the subject alone is enough, as long as the sentence is deciding something.
_TOPICS = [
    ("sponsorship", re.compile(
        _SPONSOR + r"|work authori[sz]ation|employment authori[sz]ation|authori[sz]ed to work"
        r"|authori[sz]ation to work|eligib(?:le|ility) to work|right to work"
        r"|legally (?:able|permitted|allowed) to work|immigration"
        r"|\bvisa (?:status|sponsorship|requirements?|support|type)\b|\b(?:work|employment|student) visas?\b")),
    ("citizenship", re.compile(r"\bus citizens?(?:hip)?\b|\bcitizenship requirement|permanent residen"
                               r"|\bus persons?\b|\bitar\b|export control")),
    ("clearance", re.compile(r"security clearance")),
]
_DECIDES = re.compile(r"\b(?:unable|cannot|can't|can not|not|no longer|unfortunately|require|requires|required"
                      r"|requirement|requirements|must|only|due to|because|based on|since|as a result"
                      r"|ineligible|eligible|eligibility)\b")


def reason(text):
    """The sentence of a rejection email that gives work authorization as the reason.
    -> {"kind", "text"} or None. "f1" when it names F-1 / CPT / OPT students as the ones it cannot take."""
    for sentence in _sentences(text):
        low = _low(sentence)
        if _skip(low):
            continue
        kinds = [k for k in _kinds(sentence, low) if k in RED_KINDS or k == "sponsorship"]
        kind = kinds[0] if kinds else None
        if not kind and _DECIDES.search(low) and _f1_ruled_out(sentence) is not False:
            kind = next((k for k, pat in _TOPICS if pat.search(low)), None)
            if _F1.search(sentence) and kind in (None, "sponsorship"):
                kind = "f1"
        if kind:
            return {"kind": kind, "text": _quote(sentence)}
    return None

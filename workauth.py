# -*- coding: utf-8 -*-
"""Does a text close a job to someone who needs work authorization? Leaf module.

An F-1 student cannot take a role that will not sponsor, that wants a citizen or permanent resident, or
that needs a security clearance, and a company that turned him down for one of those will do it again.
This module only reads. What is done with the answer (the do-not-apply list) is decided by the tracker
and by jobs/.

Pure. Text in, a small dict or None out. Two readings, because the two kinds of text differ:

  restriction(text)   for posting text, wherever it turns up: a posting page, the evidence a verifier
                      quoted, a confirmation email that pastes the posting under the thank-you. Strict:
                      only a sentence that itself rules a candidate out counts. "Must be authorized to
                      work in the US" does not, because CPT and OPT are that authorization.
  reason(text)        for a rejection email. Everything restriction() finds, plus any sentence that ties
                      the decision to work authorization, because in a rejection a mention of it is the
                      reason being given.

Both return {"kind": "sponsorship" | "citizenship" | "clearance", "text": the sentence} or None.

What never counts, in either reading: equal-opportunity boilerplate (it lists citizenship among the things
nobody is judged on), E-Verify notices, a question on an application form ("Will you now or in the future
require sponsorship?"), a sentence that offers work authorization as an alternative to citizenship, and
"sponsorship" in its other sense (a team that sells sponsorships). In posting text the applicant's own
answers do not count either: some ATSs mail back a copy of the form he filled in.

The patterns are tuned against wording postings and ATS mail really use; those sentences are in
tests/test_unit_workauth.py. Change a pattern only together with the sentence that justifies it.
"""

import html
import re

__all__ = ["KIND_LABEL", "restriction", "reason"]

# The few words the window shows next to the quoted sentence.
KIND_LABEL = {
    "sponsorship": "no visa sponsorship",
    "citizenship": "citizens or permanent residents only",
    "clearance": "security clearance needed",
}

MAX_QUOTE = 260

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


def _quote(sentence):
    # The window puts its own quotation marks round this, so the ones a verifier wrapped it in come off.
    s = sentence.strip(" *-\"'" + _BULLETS)
    return s if len(s) <= MAX_QUOTE else s[:MAX_QUOTE - 1].rstrip() + chr(0x2026)


# --------------------------------------------------------------------------
# what is never a restriction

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
# sponsorship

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
# "Must have unrestricted work authorization": CPT and OPT are neither unrestricted nor permanent.
_UNRESTRICTED = re.compile(
    r"\b(?:unrestricted|permanent|indefinite)\b[^.;!?]{0,30}\b(?:work authori[sz]ation|authori[sz]ation to work"
    r"|right to work)\b"
    r"|\bauthori[sz]ed to work\b[^.;!?]{0,60}\b(?:without restrictions?|on a permanent basis|permanently"
    r"|indefinitely)\b")
_SPONSOR_YES = re.compile(_SPONSOR + r"\s+(?:is|are|will be|may be|can be)\s+"
                          r"(?:available|offered|provided|possible|considered|supported)\b")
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

# CPT, OPT and F-1 are read in their own capitals: "opt out" is everywhere in mail footers.
_F1 = re.compile(r"\b(?:CPT|OPT|F-?1)\b(?![ -]?(?:[Oo]ut|[Ii]n)\b)")
_F1_NOT = re.compile(r"\b(?:not|n't)\s+(?:be\s+)?(?:eligible|accepted|supported|considered|able)\b|\bineligible\b"
                     r"|\bcannot\b|\bunable\b")
_F1_YES = re.compile(r"\b(?:accept(?:s|ed)?|welcome[sd]?|encourage[sd]?|eligible to apply|may apply|can apply)\b")


def _f1_ruled_out(sentence):
    """True when a CPT / OPT / F-1 mention in this sentence is refused, False when one is welcomed,
    None when the sentence does neither."""
    found = None
    for m in _F1.finditer(sentence):
        before = re.split(r"[.;:!?]", _low(sentence[:m.start()]))[-1][-80:]
        after = re.split(r"[.;:!?]", _low(sentence[m.end():]))[0][:60]
        if re.search(_NEG, before) or _F1_NOT.search(after):
            return True
        if _F1_YES.search(before) or _F1_YES.search(after):
            found = False
    return found


def _sponsorship(sentence, low):
    f1 = _f1_ruled_out(sentence)
    if f1:
        return True
    if f1 is False:                     # the sentence itself says CPT or OPT is fine
        return False
    if _SPONSOR_YES.search(low):
        return False
    if _UNRESTRICTED.search(low) and _MUST.search(low):
        return True
    said_no = _NO_SPONSOR.search(low) or _SPONSOR_NOT.search(low) or _SPONSOR_FIELD_NO.search(low)
    if not said_no:
        return False
    if _IMMIGRATION.search(low) or _F1.search(sentence):
        return True
    return bool(_FRAME.search(low)) and not _OTHER_SPONSORSHIP.search(low)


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
# the two readings

def _strict(sentence, low):
    if _sponsorship(sentence, low):
        return "sponsorship"
    if _citizenship(low):
        return "citizenship"
    if _clearance(low):
        return "clearance"
    return None


def restriction(text):
    """The first sentence of posting text that rules out a candidate who needs work authorization.
    -> {"kind", "text"} or None."""
    for sentence in _sentences(text):
        low = _low(sentence)
        if _skip(low) or _OWN_ANSWER.search(low):
            continue
        kind = _strict(sentence, low)
        if kind:
            return {"kind": kind, "text": _quote(sentence)}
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
    -> {"kind", "text"} or None."""
    for sentence in _sentences(text):
        low = _low(sentence)
        if _skip(low):
            continue
        kind = _strict(sentence, low)
        if not kind and _DECIDES.search(low) and _f1_ruled_out(sentence) is not False:
            kind = next((k for k, pat in _TOPICS if pat.search(low)), None)
            if not kind and _F1.search(sentence):
                kind = "sponsorship"
        if kind:
            return {"kind": kind, "text": _quote(sentence)}
    return None

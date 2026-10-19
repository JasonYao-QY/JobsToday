# -*- coding: utf-8 -*-
"""Cover letters: one posting, plus the facts on his resumes, in his own voice.

Public: Writer, problems, load_profile, facts_for, backup_facts, do_not_cite, cited, PROFILE_NAME,
PROMPT_VERSION.

Two things make this different from asking a chat window for a cover letter.

It is grounded. The prompt carries the facts on the resume variant the ranker chose for this row first,
and his other variants' facts as backup, all verbatim from the file he keeps beside the exclusion seed
(jobs/resume.py builds it from his resume specs). Without the file there is nothing to ground on and the
writer refuses rather than inventing a career. The model is asked to pick the one or two experiences
closest to this posting before it writes, and to say why each relates; the picks travel with the draft.

It is checked. `problems()` is a plain function over the finished text that looks for the things he keeps
striking out of drafts: dashes standing in for clauses, stock phrases, rhetorical questions, colon
reveals, three sentences in a row that start with "I", a close that repeats the opening, and anything on
his do-not-cite list. A draft that trips it is sent back once with the list attached, and whatever comes
back is handed over either way, with the remaining problems named, because a draft he can edit beats a
spinner.

No key handling lives here: the caller passes one in, exactly as it does for verify.LLMVerifier.
"""

import json
import re
import urllib.error
import urllib.request

__all__ = ["Writer", "problems", "load_profile", "facts_for", "backup_facts", "do_not_cite", "cited",
           "PROFILE_NAME", "PROMPT_VERSION", "MODEL"]


PROFILE_NAME = "resume.json"
# 2 (2026-10-19): pick the closest experiences first, open with one as a short story, backup facts from
# the other variants, the longer list of tells, and a JSON answer that carries the picks.
PROMPT_VERSION = 2
# Checked 2026-10-19 against Anthropic's model status table: claude-opus-5 is still active (retirement not
# before July 2027), but claude-opus-5-5 is the current Opus, so letters use it.
MODEL = "claude-opus-5-5"

# The letter body (without the "Dear ...," line and the signature), in words.
MIN_WORDS, MAX_WORDS = 250, 350

# Phrases that announce a machine wrote it. Lowercase; matched as whole words, so "robust" does not
# catch "robustness" and "keen" does not catch "keener".
STOCK = (
    "i am excited to", "i'm excited to", "excited to apply", "thrilled to",
    "i am writing to express", "i am writing to apply", "writing to express my interest",
    "passionate about", "deeply passionate", "my passion for",
    "aligns perfectly", "align perfectly", "perfect fit", "ideal candidate",
    "i believe i would be", "i am confident that i", "proven track record",
    "leverage my", "delve into", "deep dive into", "wealth of experience",
    "cutting-edge", "state-of-the-art", "fast-paced environment",
    "i would welcome the opportunity", "thank you for your time and consideration",
    "it is worth noting", "needless to say", "last but not least",
    # added 2026-10-19
    "i'm drawn to", "i am drawn to", "drawn to", "resonates", "resonated", "resonate",
    "at the intersection of", "eager to", "honed", "showcase", "showcased", "showcasing",
    "spearheaded", "spearheading", "seamless", "seamlessly", "robust", "dynamic", "thrive", "thrived",
    "thriving", "invaluable", "testament", "keen",
)
_STOCK = [(p, re.compile(r"(?<![a-z'])%s(?![a-z])" % re.escape(p))) for p in STOCK]

_DASH = re.compile(r"[—–]|(?<!\w)--(?!\w)|\s--\s")
# "a, b, and c" inside one sentence: ordinary once, a tic when it keeps happening.
_TRIAD = re.compile(r"[^.;!?\n]+,[^.;!?\n]+,\s+and\s+[^.;!?\n]+[.;!?]")
_NOT_JUST = re.compile(r"\bnot (?:just|merely|simply)\b[^.!?\n]{0,80}?\bbut\b|\bnot only\b[^.!?\n]{0,100}?\bbut also\b",
                       re.I)
_CONNECTIVE = re.compile(r"^(?:moreover|furthermore|additionally)\b", re.I)
# A colon inside a sentence, setting up what follows ("The result: a 76% drop."). Not a time ("9:30").
_COLON = re.compile(r"(?<=[A-Za-z)\]\"'])\s?:\s+\S")
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]*")
_SIGN_OFF = re.compile(r"^(?:best|best regards|regards|sincerely|thank you|thanks|warmly|cheers)[,.!]?$", re.I)
_WORD = re.compile(r"[a-z][a-z']{3,}")
_COMMON = set("""that this with have from they their there them then than what when where which while your
about would could should into also just over more most such very been being were will them these those
team work role here because only each other both some many much even ever make made like well""".split())


def do_not_cite(profile):
    """The resume file's do-not-cite list -> [{"id", "claim", "why", "instead", "patterns": [compiled]}].

    Claims a letter must never make even though a resume line says them: a figure he has not confirmed, a
    library the project did not use. They stay in the resume file verbatim (the resumes still say them), and
    are kept out of letters here, twice: the prompt names them, and problems() checks the draft for them.
    An entry whose patterns do not compile is kept by name with no patterns rather than dropped silently.
    """
    out = []
    for e in (profile or {}).get("do_not_cite") or []:
        if not isinstance(e, dict) or not e.get("claim"):
            continue
        pats = []
        for p in e.get("patterns") or []:
            try:
                pats.append(re.compile(p, re.I))
            except (re.error, TypeError):
                pass
        out.append({"id": e.get("id") or e["claim"], "claim": e["claim"], "why": e.get("why") or "",
                    "instead": e.get("instead") or "", "patterns": pats})
    return out


def cited(text, avoid):
    """The do-not-cite entries (see do_not_cite) that `text` makes, in list order."""
    t = text or ""
    return [e for e in avoid or () if any(p.search(t) for p in e["patterns"])]


def _parts(text):
    """(salutation, body paragraphs, sign-off lines) of a letter. The salutation is a first line that starts
    "Dear"; the sign-off is the run of short closing lines at the end ("Best,", the name)."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", (text or "").strip()) if p.strip()]
    lines = [l.strip() for p in paras for l in p.split("\n") if l.strip()]
    salutation = lines[0] if lines and lines[0].lower().startswith("dear ") else ""
    if salutation:
        first = paras[0].split("\n", 1)
        paras[0:1] = [first[1].strip()] if len(first) > 1 and first[1].strip() else []
    sign = []
    while paras:
        tail = paras[-1].split("\n")
        if all(_SIGN_OFF.match(l.strip()) or (len(l.split()) <= 3 and not l.strip().endswith(".")) for l in tail):
            sign = [l.strip() for l in tail] + sign
            paras.pop()
            continue
        # A closing line run on the last paragraph: "...soon.\nBest,\nQingyuan Yao"
        keep = list(tail)
        while keep and (_SIGN_OFF.match(keep[-1].strip()) or (len(keep[-1].split()) <= 3
                                                               and not keep[-1].strip().endswith("."))):
            sign.insert(0, keep.pop().strip())
        if len(keep) != len(tail):
            paras[-1] = "\n".join(keep).strip()
            if not paras[-1]:
                paras.pop()
        break
    return salutation, paras, sign


def _sentences(paragraphs):
    out = []
    for p in paragraphs:
        out.extend(s.strip() for s in _SENTENCE.findall(p) if s.strip())
    return out


def _content(text):
    return {w for w in _WORD.findall(text.lower()) if w not in _COMMON}


def problems(text, avoid=()):
    """Everything about a draft that breaks his house style -> list of short strings; empty means clean.

    Deliberately mechanical. It cannot judge whether the letter is any good, only whether it carries the
    marks he always removes, which is the part a model will reproduce unless something checks.
    `avoid` is do_not_cite(profile): a draft that makes one of those claims is a problem too.
    """
    out = []
    t = text or ""
    low = t.lower().replace("’", "'")
    salutation, body, sign = _parts(t)
    sentences = _sentences(body)
    for e in cited(t, avoid):
        out.append("cites something on the do-not-cite list: %s" % e["claim"])
    if _DASH.search(t):
        out.append("em dash, en dash or double hyphen used instead of rewriting the clause")
    hits = [p for p, rx in _STOCK if rx.search(low)]
    hits = [h for h in hits if not any(h != o and h in o for o in hits)]     # "drawn to" inside "i'm drawn to"
    if hits:
        out.append("stock phrasing: " + ", ".join('"%s"' % h for h in hits[:5]))
    if len(_TRIAD.findall(t)) > 1:
        out.append("parallel three-item lists more than once; keep at most one")
    if _NOT_JUST.search(t):
        out.append('a "not just X but Y" / "not only X but also Y" construction')
    if any(_CONNECTIVE.match(s) for s in sentences):
        out.append("a sentence opening with Moreover, Furthermore or Additionally")
    if any(s.endswith("?") for s in sentences):
        out.append("a rhetorical question")
    if any(_COLON.search(s) for s in sentences):
        out.append("a colon setting up a reveal; say it in one plain sentence")
    run = 0
    for s in sentences:
        run = run + 1 if re.match(r"^[\"'(]*I(?:'m|'ve|'d|'ll|’m|’ve|’d|’ll)?\b", s) else 0
        if run >= 3:
            out.append('three or more sentences in a row starting with "I"')
            break
    if len(body) >= 3:
        opening, closing = _content(body[0]), _content(body[-1])
        shared = opening & closing
        if len(shared) >= 4 and len(shared) >= 0.4 * max(1, len(closing)):
            out.append("the closing restates the opening")
    if not salutation:
        out.append('no "Dear ...," line to open it')
    if not sign or sign[-1] != "Qingyuan Yao":
        out.append('not signed "Qingyuan Yao" on the last line')
    n = sum(len(p.split()) for p in body)
    if n < MIN_WORDS:
        out.append("too short at %d words; aim for 250 to 350" % n)
    elif n > MAX_WORDS:
        out.append("too long at %d words; aim for 250 to 350" % n)
    return out


def load_profile(path):
    """The resume facts -> dict, or None when the file is missing or unusable.

    Shape: {"name": str, "shared": [str], "variants": {"SWE": [str], ...}, "do_not_cite": [...]}. `shared` is
    what every variant carries (contact, education, the roles on every variant, availability); `variants` is
    each variant's own lines, verbatim (jobs/resume.py builds the file from the resume specs).
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("variants"), dict):
        return None
    return data


def facts_for(profile, variant):
    """The lines of the resume he is sending with the letter: the shared ones plus that variant's own,
    verbatim. An unknown variant gets the shared lines only."""
    shared = [s for s in (profile.get("shared") or []) if isinstance(s, str)]
    own = [s for s in (profile.get("variants", {}).get(variant) or []) if isinstance(s, str)]
    return shared + own


def backup_facts(profile, variant):
    """His other variants' lines that the one he is sending does not already carry word for word. They are
    his and true; the letter may use one when it is clearly closer to the posting (his rule, 2026-10-19)."""
    have = set(facts_for(profile, variant))
    out = []
    for name, lines in (profile.get("variants") or {}).items():
        if name == variant:
            continue
        for line in lines or []:
            if isinstance(line, str) and line not in have:
                have.add(line)
                out.append(line)
    return out


SYSTEM = """You draft a cover letter as Qingyuan Yao, in his own voice. You get the posting, the facts on
the resume he is sending with it, and, as backup, facts from his other resume variants. Every fact is his
and true; nothing else is.

Step 1, pick. Choose the one or two experiences most closely related to THIS posting and company: the
same domain, the same technology, or the same kind of problem. Prefer the facts on the resume he is
sending; use a backup fact only when it is clearly closer to the posting. For each pick, say in one
sentence why it relates.

Step 2, write.
- Open with the most related experience as a short story: the problem, what he did, and the result with
  the real number from the facts. Tie it to something specific in the posting: the team, the product or
  the problem it describes.
- Add a second experience paragraph only if it shows a different strength.
- If a central requirement of the posting is something the facts do not show, say so honestly in one
  plain line. Do not pretend, and do not apologise.
- Then his availability, from the facts, and a one-line close that does not repeat the opening.

Voice. Natural and plain, like an engineer writing to another engineer. Contractions are fine. Vary the
sentence length. Do not start three sentences in a row with "I". No rhetorical questions. No colon that
sets up a reveal. No "not just X but Y" and no "not only X but also Y". No sentence that opens with
Moreover, Furthermore or Additionally.

Hard rules.
- Every claim must come from the facts given. Never invent an employer, a project, a number, a technology
  or a date.
- No em dashes, en dashes or double hyphens anywhere. If a sentence wants one, rewrite the sentence.
- No stock phrasing. Not "excited to apply", "writing to express my interest", "passionate about",
  "aligns perfectly", "proven track record", "I would welcome the opportunity", "I'm drawn to",
  "resonates", "at the intersection of", "eager to", "honed", "showcase", "spearheaded", "seamless",
  "robust", "dynamic", "thrive", "invaluable", "testament" or "keen".
- At most one three-item list in the whole letter.
- 250 to 350 words between the greeting and the signature. "Dear Hiring Team," unless the posting names
  a person. Signed "Qingyuan Yao" on its own last line.
- Never cite anything on the do-not-cite list, even where a fact line says it.

Answer with JSON only, no markdown fence:
{"picks": [{"experience": "<which fact, in a few words>", "why": "<one sentence>"}],
 "letter": "<the whole letter, paragraphs separated by blank lines>"}"""


def parse_answer(text):
    """The model's answer -> (letter, picks). It is asked for JSON; an answer that is not JSON is taken to be
    the letter itself, so a model that ignores the format still yields a draft."""
    raw = (text or "").strip()
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    start, end = body.find("{"), body.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(body[start:end + 1])
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("letter"), str) and data["letter"].strip():
            picks = [{"experience": str(p.get("experience") or ""), "why": str(p.get("why") or "")}
                     for p in data.get("picks") or [] if isinstance(p, dict)]
            return data["letter"].strip(), picks
    return raw, []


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



class Writer(object):
    """Anthropic Messages API over urllib, like verify.LLMVerifier: no SDK, and the key is held here and
    never logged, stored or returned."""

    def __init__(self, api_key, model=MODEL, transport=None, max_chars=18000, timeout=180):
        if not api_key:
            raise ValueError("Writer needs an API key")
        self._key = api_key
        self.model = model
        self.max_chars = max_chars
        self.timeout = timeout
        self._transport = transport or self._post
        self.name = "llm/%s/l%d" % (model, PROMPT_VERSION)

    def __repr__(self):
        return "Writer(model=%r)" % self.model              # never the key

    def _post(self, payload):
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=json.dumps(payload).encode("utf-8"),
            headers={"x-api-key": self._key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def _ask(self, messages):
        # Opus 5.5 thinks before it writes (1,200 to 1,800 tokens on 2026-10-19), and the answer itself is
        # about 700. At 2,400 the first draft was cut off mid-letter, so the budget leaves room for both.
        payload = {"model": self.model, "max_tokens": 8000, "system": SYSTEM, "messages": messages}
        resp = self._transport(payload)
        parts = [b.get("text", "") for b in (resp.get("content") or []) if b.get("type") == "text"]
        return "\n".join(parts).strip()

    def write(self, entry, posting_text, profile, variant):
        """-> {"text", "picks", "variant", "words", "problems", "retried", "model", "prompt", "error"}

        picks  the experiences the model chose before writing, each with why it relates: [{"experience",
               "why"}]. Shown with the draft, so he can see the reasoning and disagree with it.

        A draft that trips `problems` is sent back once with the list attached. The second answer is kept
        whatever it looks like: its remaining problems travel with it so the tab can show them, and he can
        fix three words faster than a third round trip can.
        """
        out = {"text": "", "picks": [], "variant": variant, "words": 0, "problems": [], "retried": False,
               "model": self.model, "prompt": PROMPT_VERSION, "error": None}
        profile = profile or {}
        facts = facts_for(profile, variant)
        if not facts:
            out["error"] = "no resume facts for variant %r" % variant
            return out
        backup = backup_facts(profile, variant)
        avoid = do_not_cite(profile)

        posting = (posting_text or "").strip()
        # Job boards refuse a plain fetch often enough that this is the normal degraded case, not an edge
        # one. Without the posting the letter has the resume and the row and nothing else, and guessing at
        # the company's business from the name is the same ungrounded claim the resume rule forbids.
        tail = ("Posting text:\n" + posting[:self.max_chars]) if posting else (
            "The posting page could not be read, so you do not have it. Write from the resume facts, the "
            "company name and the role title only. Do not describe what the company does, what its "
            "product or scale is like, or what the posting says: say why this kind of role suits him "
            "instead. Nothing in the letter may claim to come from the posting.")
        never = "".join("\n- %s%s%s" % (e["claim"], " (%s)" % e["why"] if e["why"] else "",
                                         " %s" % e["instead"] if e["instead"] else "") for e in avoid)
        user = (
            "Company: %s\nRole: %s\nLocation: %s\nPosting URL: %s\n\n"
            "The resume he is sending (variant %s):\n%s\n\n%s%s%s"
            % (entry.get("company") or "", entry.get("title") or "", entry.get("city") or "",
               entry.get("url") or "", variant,
               "\n".join("- " + f for f in facts),
               ("Backup facts from his other resume variants:\n%s\n\n" % "\n".join("- " + f for f in backup))
               if backup else "",
               ("Do-not-cite list. Never cite any of these, even where a fact line above says them:%s\n\n"
                % never) if never else "",
               tail))
        messages = [{"role": "user", "content": user}]
        try:
            answer = self._ask(messages)
            text, picks = parse_answer(answer)
            bad = problems(text, avoid)
            if bad and text:
                out["retried"] = True
                messages += [
                    {"role": "assistant", "content": answer},
                    {"role": "user", "content":
                        "That letter breaks the rules in these ways:\n%s\n\nRewrite it. Keep what is "
                        "specific and true, fix only what is listed, and answer with the same JSON."
                        % "\n".join("- " + b for b in bad)}]
                again, again_picks = parse_answer(self._ask(messages))
                if again:
                    text, picks = again, again_picks or picks
        except urllib.error.HTTPError as e:
            out["error"] = api_error(e)                      # before URLError: HTTPError is a subclass
            return out
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
            out["error"] = "%s: %s" % (type(e).__name__, e)
            return out

        out["text"] = text
        out["picks"] = picks
        out["words"] = sum(len(p.split()) for p in _parts(text)[1])
        out["problems"] = problems(text, avoid)
        return out

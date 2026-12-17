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
Since version 4 the letter follows one he wrote and liked (2026-11-13; an invented one stands in for it in this repository): a proper
greeting, a plain opening line, his closest experience in concrete words, how he works, what he would
bring, and a courteous close.

It is checked. `problems()` is a plain function over the finished text that looks for the things he keeps
striking out of drafts: dashes standing in for clauses, stock phrases, rhetorical questions, colon
reveals, three sentences in a row that start with "I", a close that repeats the opening, anything on
his do-not-cite list, and the marks of a report rather than a letter: never saying what he wants before
the close, "the posting" in place of the company, "the work was" in place of what he did. A draft that trips it is sent back once with the list attached, and whatever comes
back is handed over either way, with the remaining problems named, because a draft he can edit beats a
spinner.

No key handling lives here: the caller passes one in, exactly as it does for verify.LLMVerifier.
"""

import json
import os
import re
import urllib.error
import urllib.request

__all__ = ["Writer", "problems", "load_profile", "facts_for", "backup_facts", "do_not_cite", "cited",
           "PROFILE_NAME", "PROMPT_VERSION", "MODEL", "read_about", "about_him", "ABOUT_NAME"]


PROFILE_NAME = "resume.json"
# Optional, beside it: a few lines in his own words about why he does this work.
ABOUT_NAME = "about-me.txt"
# 2 (2026-10-19): pick the closest experiences first, open with one as a short story, backup facts from
# the other variants, the longer list of tells, and a JSON answer that carries the picks.
# 3 (2026-11-08): a letter from him to the team, not a report on his resume. It speaks to the reader,
# says what he wants and why, tells one story with few figures, never forces a link to the role,
# and keeps its warmth through the rewrite; its reason may come from about-me.txt. Checks for
# the marks of a report (and for too many figures) added to problems().
# 4 (2026-11-13): he found version 3 read like a mechanical report and gave a letter he liked instead. The
# prompt now follows that letter's shape (Dear <Company> team, "I'm excited to apply for the <role> role.",
# three paragraphs, Sincerely) and carries it as the model. The checks lost what that letter breaks on
# purpose: the excited opener and "I would welcome the opportunity" are no longer stock, a letter need not
# say "you", the body runs 150 to 260 words, and the "I" run resets at each paragraph.
PROMPT_VERSION = 4
# Checked 2026-10-19 against Anthropic's model status table: claude-opus-5 is still active (retirement not
# before July 2027), but claude-opus-5-5 is the current Opus, so letters use it.
MODEL = "claude-opus-5-5"

# The letter body (without the "Dear ...," line and the signature), in words.
MIN_WORDS, MAX_WORDS = 150, 260

# Phrases that announce a machine wrote it. Lowercase; matched as whole words, so "robust" does not
# catch "robustness" and "keen" does not catch "keener".
STOCK = (
    "thrilled to",
    "i am writing to express", "i am writing to apply", "writing to express my interest",
    "passionate about", "deeply passionate", "my passion for",
    "aligns perfectly", "align perfectly", "perfect fit", "ideal candidate",
    "i believe i would be", "i am confident that i", "proven track record",
    "leverage my", "delve into", "deep dive into", "wealth of experience",
    "cutting-edge", "state-of-the-art", "fast-paced environment",
    "thank you for your time and consideration",
    "it is worth noting", "needless to say", "last but not least",
    # added 2026-10-19
    "i'm drawn to", "i am drawn to", "drawn to", "resonates", "resonated", "resonate",
    "at the intersection of", "eager to", "honed", "showcase", "showcased", "showcasing",
    "spearheaded", "spearheading", "seamless", "seamlessly", "robust", "dynamic", "thrive", "thrived",
    "thriving", "invaluable", "testament", "keen",
    # added 2026-11-08: a letter talking about itself, and the vocabulary of a report
    "i am writing mainly about", "i'm writing mainly about", "i bring it up because", "i mention this because",
    "in this letter", "the other piece i would point to", "relevant experience", "skill set", "skillset",
    "transferable skills", "directly applicable", "maps directly",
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
# The marks of a report rather than a letter (2026-11-08). A letter says what he wants before the closing
# paragraph, names the company rather than "the posting", and keeps him in his own sentences. (Speaking to
# the reader as "you" was required until 2026-11-13; the letter he liked never does, so it is not.)
_WANT = re.compile(
    r"\bI(?:'d|’d| would)\s+(?:really\s+)?(?:love|like|enjoy|want|be glad|be happy)\b"
    r"|\bI\s+(?:really\s+)?(?:want|hope|enjoy|enjoyed|love|loved|like|liked|care)\b"
    r"|\bI(?:'m|’m| am)\s+(?:really\s+)?(?:interested|hoping|looking forward|curious|excited)\b"
    r"|\b(?:interests|appeals to|excites) me\b|\b(?:liked|enjoyed) most\b", re.I)
_THE_POSTING = re.compile(r"\b(?:the|this)\s+(?:job\s+)?(?:posting|listing)s?\b"
                          r"|\bthe\s+(?:job|role)\s+description\b", re.I)
# A figure: a count, a percentage, a multiplier or a measurement. Numbers inside names ("AP28", "bop24", "A6")
# do not match, and years are skipped where it is counted.
_FIGURE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?:%|x|k|K|M|B)?\+?(?!\w)")
_IMPERSONAL = re.compile(r"\bthe\s+(?:work|task|job)\s+(?:was|involved|included|consisted)\b"
                         r"|\b(?:was|were)\s+(?:responsible\s+for|tasked\s+with)\b"
                         r"|\bresponsibilities\s+included\b", re.I)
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
    # Counted within a paragraph: a new paragraph starting with "I" after one that ended with it reads fine.
    for para in body:
        run = 0
        for s in _sentences([para]):
            run = run + 1 if re.match(r"^[\"'(]*I(?:'m|'ve|'d|'ll|’m|’ve|’d|’ll)?\b", s) else 0
            if run >= 3:
                break
        if run >= 3:
            out.append('three or more sentences in a row starting with "I"')
            break
    if len(body) >= 3:
        opening, closing = _content(body[0]), _content(body[-1])
        shared = opening & closing
        if len(shared) >= 4 and len(shared) >= 0.4 * max(1, len(closing)):
            out.append("the closing restates the opening")
    flat = [" ".join(p.split()) for p in body]
    if body and not any(_WANT.search(p) for p in (flat[:-1] or flat)):
        out.append("nothing before the closing paragraph says what he wants or why the work interests him, "
                   "so it reads as a report")
    if any(_THE_POSTING.search(p) for p in flat):
        out.append('talks about "the posting" as a document; name the company and its work instead')
    if any(_IMPERSONAL.search(p) for p in flat):
        out.append('describes "the work" from outside; say what he did')
    figures = [f for p in flat for f in _FIGURE.findall(p) if not re.match(r"^(?:19|20)\d\d$", f)]
    if len(figures) > 4:
        out.append("too many figures (%d); keep at most two" % len(figures))
    if not salutation:
        out.append('no "Dear ...," line to open it')
    if not sign or sign[-1] != "Qingyuan Yao":
        out.append('not signed "Qingyuan Yao" on the last line')
    n = sum(len(p.split()) for p in body)
    if n < MIN_WORDS:
        out.append("too short at %d words; aim for 170 to 230" % n)
    elif n > MAX_WORDS:
        out.append("too long at %d words; aim for 170 to 230" % n)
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
    if not data.get("about_him"):
        lines = read_about(os.path.join(os.path.dirname(os.path.abspath(path)), ABOUT_NAME))
        if lines:
            data["about_him"] = lines
    return data


def read_about(path):
    """about-me.txt -> its lines, one statement each; blank lines and "#" comments skipped, [] when absent.

    He writes these himself: where his work has been heading and why he wants the next step. They give a
    letter a true reason to want the role, so it never has to invent one. They live in their own file
    because jobs/resume.py rebuilds resume.json from the resume specs and would drop a key it does not know.
    """
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line.lstrip("-*• ").strip())
    return [l for l in out if l]


def about_him(profile):
    """The lines about him a letter may use for its reason -> [str]. Empty when he keeps none."""
    return [s.strip() for s in ((profile or {}).get("about_him") or []) if isinstance(s, str) and s.strip()]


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


# A letter in the shape of the one he wrote and liked (2026-11-13), carried in the prompt as the model for
# greeting, shape, length and tone. The company, the work and the school here are invented: his own letter
# stays in his install. Its colon and its second three-item list break his own rules, as his did; the
# prompt says not to copy them.
EXAMPLE = """Dear Northlake Health team,

I'm excited to apply for the AI Product Intern role. In my current work as a software engineering intern, I built a Python scheduling assistant using a hosted language-model API and open-source speech tools for a clinic's front desk. I also connected the system to caller identification, saved preferences, and appointment-data services, giving me hands-on experience translating AI capabilities into practical workflows while considering the needs of users in a healthcare context.

I enjoy moving from a problem to a working prototype, then testing the result carefully. My logistics research internship strengthened my approach to validation: I compared expected and actual outputs, investigated failure cases, and used evaluation metrics to assess reliability. I have also built web and mobile products with React, APIs, AWS, and SQL, and collaborated across technical and research teams. I'd bring that mix of AI experimentation, product-minded implementation, and careful evaluation to Northlake's work improving telehealth experiences.

I'm currently pursuing a master's in Computer Science at Analytical University and would welcome the opportunity to contribute to Northlake's product team. Thank you for your consideration.

Sincerely,
Qingyuan Yao"""


SYSTEM = """You write a cover letter as Qingyuan Yao, in his own voice. You get the posting, the facts on the
resume he is sending with it, facts from his other resume variants as backup, and sometimes a few lines
about him in his own words. Every fact and every line about him is true; nothing else is.

A cover letter is a short, polished letter from a candidate to a company's team. It should read the way
a thoughtful graduate student would write it himself: a proper greeting, a plain line saying why he is
writing, his most related experience in concrete words, how he works, what he would bring to this
company, and a courteous close. It must not read like a report that sets his resume beside the posting,
and it is not a story or an essay either.

Step 1, pick. Choose the experiences most closely related to THIS posting and company: the same domain,
the same technology, or the same kind of problem. Prefer the facts on the resume he is sending; use a
backup fact only when it is clearly closer to the posting. For each pick, say in one sentence why it
relates.

Step 2, write. Three paragraphs between the greeting and the sign-off.
- Greeting: "Dear <Company> team," with the company's name written the way the company writes it
  ("Dear Northlake Health team,"). Use "Dear <Name>," only if the posting names the person who will read it.
- Paragraph 1. Open with one plain sentence that names the role: "I'm excited to apply for the <role>
  role." Then describe the most related experience: his title or setting, what he built, with which
  tools, and who it was for. One more sentence on what else he did there and what it gave him that
  matters for this role, tied to the company's field.
- Paragraph 2. A sentence on how he likes to work, backed by a second experience that shows a different
  strength. A sentence on other things he has built or done that fit this team, if the facts have them.
  End with what he would bring to the company's own work, named from the posting ("to Northlake's work
  improving telehealth experiences").
- Paragraph 3. Two sentences. He is pursuing a master's in Computer Science at Analytical
  University and would welcome the opportunity to contribute to the company's team; then thank them for
  their consideration. Mention his availability here only if the posting asks about dates.
- Sign-off: "Sincerely," on its own line, then "Qingyuan Yao" on the last line.

Voice.
- Professional and warm, confident without selling. Contractions are fine (I'm, I'd). American spelling.
- Describe his work in plain, concrete words: what he built, with what, for whom. At most two figures in
  the whole letter, and none is fine. Years and numbers inside names do not count.
- Use "I" for work he did himself and "we" or "our" for work done with a team. Active voice. Never "the
  work was" or "a study showed".
- Mostly short, direct sentences. Join two with "and" or "so" rather than stacking "which" and "because"
  clauses. Within a paragraph, never start three sentences in a row with "I".
- Name the company and its work. Never discuss "the posting" or "the job description" as a document.
- Do not overclaim the fit. If the link between his work and the role is loose, describe his work
  honestly and say plainly what he would like to do there. No clever bridges or analogies, and no
  invented history with the company or its product.
- If a central requirement of the posting is something the facts do not show, leave it out rather than
  apologizing for it.

Hard rules.
- Every statement about what he did must come from the facts given. Never invent an employer, a project,
  a number, a technology, a date or a detail that the facts do not contain.
- No em dashes, en dashes or double hyphens anywhere. If a sentence wants one, rewrite the sentence.
- No colon inside a sentence that sets up a reveal or a list. No rhetorical questions. No "not just X but
  Y" and no "not only X but also Y". No sentence that opens with Moreover, Furthermore or Additionally.
- At most one three-item list in the whole letter.
- No stock phrasing beyond the plain opening line. Not "writing to express my interest", "passionate
  about", "aligns perfectly", "proven track record", "I'm drawn to", "resonates", "at the intersection
  of", "eager to", "honed", "showcase", "spearheaded", "seamless", "robust", "dynamic", "thrive",
  "invaluable", "testament", "keen", "leverage my", "skill set" or "relevant experience".
- 170 to 230 words between the greeting and the sign-off.
- Never cite anything on the do-not-cite list, even where a fact line says it.

Below is a letter he wrote and liked. It is the model for the greeting, the three-paragraph shape, the
length and the tone. Match how it reads, not what it says: write about the experiences that fit THIS
posting and THIS company. Its colon and its second three-item list are the two things not to copy.

<example>
""" + EXAMPLE + """
</example>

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
        about = about_him(profile)
        if about:
            # After the facts and the do-not-cite list, before the posting: the reasons he may give.
            block = ("About him, in his own words. These are true. Most letters should use none of them. Use one "
                     "only when it is plainly his reason for this particular role, never more than one, and never "
                     "list them:\n%s\n\n" % "\n".join("- " + a for a in about))
            cut = user.rfind(tail)
            user = (user[:cut] + block + user[cut:]) if cut >= 0 else (user + "\n\n" + block.rstrip())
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
                        "specific and true, and keep it a letter from him to them: fix only what is listed, "
                        "without making it colder, and answer with the same JSON."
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

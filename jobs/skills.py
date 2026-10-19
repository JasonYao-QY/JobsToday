# -*- coding: utf-8 -*-
"""Skills to enter on a Workday application: at most ten, every one from the resume.

Workday's form has a Skills box: type a skill, pick it from the list, repeat. This answers "which ones"
for one posting. The skills the posting names come first; the rest of the ten are filled from the resume
in the resume's own order. Nothing is suggested that the resume file does not name, for the same reason
a cover letter is written only from it: a skill on the form that no line of the resume backs is a claim
he would have to defend in an interview.

Pure. A URL, the posting's text and the resume profile in; a small dict out. No I/O, no network, no key.
batch.py fetches the page and loads the profile (jobs-data/resume.json, the file letter.py reads).

  is_workday(url)                      is this application on Workday?
  inventory(profile, variant)          the skills his resume names, the variant he is sending first
  recommend(text, profile, variant)    the dict a row carries

Whose skill. A skill is his when the resume file names it: as an item of a "Skills:" line, or, for the
names in KNOWN, anywhere in the resume's lines ("wrote an LLM helper" names LLM). KNOWN holds only
names that are safe to spot in a sentence.

In the posting. A skill is in the posting when the posting names it under any spelling KNOWN lists
("Postgres" for PostgreSQL, "JS" for JavaScript). Names that are also ordinary words are matched in
their own capitals ("Swift", not a swift reply; "REST", not the rest of the team), and Go only where a
language would stand: in a list, or after "in". A skill KNOWN has never heard of is matched as written.
"""

import re
import urllib.parse

__all__ = ["LIMIT", "KNOWN", "is_workday", "inventory", "recommend"]

# The most he wants to type into the form.
LIMIT = 10

_WORKDAY_HOSTS = ("myworkdayjobs.com", "myworkdaysite.com", "myworkday.com")


def is_workday(url):
    """True for a posting hosted on Workday, whatever the tenant or data centre in front of the host."""
    try:
        host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in _WORKDAY_HOSTS)


# --------------------------------------------------------------------------
# the names this module knows how to spot

# A skill name stops where letters, digits, "+" and "#" stop: SQL is not in MySQL, Java is not in
# JavaScript, C is not in C++ or C#.
_EDGE = r"(?<![A-Za-z0-9+#])(?:%s)(?![A-Za-z0-9+#])"

# Go, the language: "Python, Go and Java", "Java/Go", "experience in Go". Not "Go above and beyond".
_GO = (r"Golang|Go(?=\s*[,/)]|\s+(?:and|or)\s+[A-Z])|(?<=[,/(] )Go|(?<=[,/(])Go"
       r"|(?<=\bin )Go(?![a-z])|(?<=\band )Go(?![a-z])|(?<=\bor )Go(?![a-z])")

# (name, how a posting spells it, capitals matter, how a "Skills:" item spells it when that differs)
KNOWN = [
    # languages
    ("Python", r"Python(?:\s?3)?", False, None),
    ("SQL", r"SQL", False, None),
    ("TypeScript", r"TypeScript", False, None),
    ("JavaScript", r"JavaScript|(?<!\.)JS|ECMAScript|ES6", False, r"JavaScript|JS"),
    ("C++", r"C\+\+", False, None),
    ("C#", r"C#|C-Sharp", False, None),
    ("Java", r"Java", False, None),
    ("Go", _GO, True, r"Go(?:lang)?"),
    ("Rust", r"Rust", True, None),
    ("Swift", r"Swift(?:UI)?", True, None),
    ("Kotlin", r"Kotlin", False, None),
    ("Scala", r"Scala", True, None),
    ("MATLAB", r"MATLAB|Matlab", True, None),
    # web and backend
    ("React", r"React(?:\.?js|JS)?(?!\s+(?:Native|to)\b)", True, r"React(?:\.?js)?"),
    ("Node.js", r"Node\.?js", False, None),
    ("Flask", r"Flask", False, None),
    ("Django", r"Django", False, None),
    ("FastAPI", r"FastAPI", False, None),
    ("REST", r"REST(?:ful)?(?:\s+APIs?)?", True, None),
    ("GraphQL", r"GraphQL", False, None),
    ("SQLAlchemy", r"SQLAlchemy", False, None),
    ("Streamlit", r"Streamlit", False, None),
    ("ChakraUI", r"Chakra[\s-]?UI", False, None),
    # data
    ("Spark", r"(?:Apache\s+)?Spark(?:\s+SQL)?|PySpark", True, None),
    ("Hive", r"(?:Apache\s+)?Hive(?:\s?SQL|QL)?", True, None),
    ("Pandas", r"pandas", False, None),
    ("NumPy", r"NumPy", False, None),
    ("ETL", r"ETL", True, None),
    ("Kafka", r"Kafka", False, None),
    ("Airflow", r"Airflow", False, None),
    ("PostgreSQL", r"PostgreSQL|Postgres", False, None),
    ("MySQL", r"MySQL", False, None),
    ("MongoDB", r"MongoDB", False, None),
    ("Redis", r"Redis", False, None),
    # cloud and tooling
    ("AWS", r"AWS|Amazon Web Services", True, None),
    ("S3", r"(?:AWS\s+|Amazon\s+)?S3", True, None),
    ("Cognito", r"(?:AWS\s+|Amazon\s+)?Cognito", False, None),
    ("GCP", r"GCP|Google Cloud(?:\s+Platform)?", True, None),
    ("Azure", r"Azure", False, None),
    ("Docker", r"Docker", False, None),
    ("Kubernetes", r"Kubernetes|K8s", False, None),
    ("Linux", r"Linux", False, None),
    ("Git", r"Git", False, None),
    ("CI/CD", r"CI/CD", True, None),
    # machine learning
    ("PyTorch", r"PyTorch", False, None),
    ("TensorFlow", r"TensorFlow", False, None),
    ("scikit-learn", r"scikit[- ]learn|sklearn", False, None),
    ("Transformers", r"(?:Hugging\s?Face\s+)?Transformers|[Tt]ransformer (?:models?|architectures?|networks?)"
                     r"|Hugging\s?Face", True, r"Transformers?"),
    ("LangChain", r"LangChain", False, None),
    ("ChromaDB", r"Chroma(?:\s?DB)?", True, None),
    ("RAG", r"RAG|[Rr]etrieval[- ][Aa]ugmented(?:\s+[Gg]eneration)?", True, None),
    ("LLM", r"LLMs?|[Ll]arge [Ll]anguage [Mm]odels?", True, None),
    ("OpenCL", r"OpenCL", False, None),
    ("CUDA", r"CUDA", True, None),
    ("GPU", r"GPUs?", True, None),
    # mobile
    ("iOS", r"iOS", True, None),
]


def _compile(pattern, cased):
    return re.compile(_EDGE % pattern, 0 if cased else re.I)


_TEXT = [(name, _compile(text, cased)) for name, text, cased, _ in KNOWN]
_ITEM = [(name, re.compile(r"(?:%s)\Z" % (item or text), re.I)) for name, text, _, item in KNOWN]
_RX = dict(_TEXT)


def _literal(item):
    """A skill KNOWN does not list, matched as the resume writes it. "Chakra UI" also finds "ChakraUI";
    a short all-capitals name keeps its capitals, so an acronym is not found inside ordinary words."""
    parts = [re.escape(p) for p in re.findall(r"[^\s/-]+", item)]
    cased = len(item) <= 4 and item.upper() == item and item.isalpha()
    return _compile(r"[\s/-]*".join(parts) or re.escape(item), cased)


# --------------------------------------------------------------------------
# the resume -> his skills

_SKILLS_LINE = re.compile(r"^\s*(?:technical\s+)?skills\s*:\s*(.+)$", re.I | re.S)
_SEPARATOR = re.compile(r"[;,](?![^()]*\))")          # not inside "AWS (Cognito, S3)"
_GROUP = re.compile(r"^(.*?)\s*\(([^()]*)\)\s*$")


def _listed(line):
    """One "Skills: ..." line -> (items, sub-items). "AWS (Cognito, S3)" is the item AWS and the
    sub-items "AWS Cognito" and "AWS S3". A line that is not a skills list gives ([], [])."""
    m = _SKILLS_LINE.match(line or "")
    if not m:
        return [], []
    items, subs = [], []
    for part in _SEPARATOR.split(m.group(1)):
        part = " ".join(part.split()).strip(" .")
        if not part:
            continue
        g = _GROUP.match(part)
        if not g:
            items.append(part)
            continue
        head = g.group(1).strip()
        if head:
            items.append(head)
        for sub in re.split(r"[;,/]", g.group(2)):
            sub = sub.strip()
            if sub:
                subs.append(("%s %s" % (head, sub)).strip())
    return items, subs


def _resolve(item):
    """(key, pattern) for one listed skill: KNOWN's entry when it is a spelling of one, else itself."""
    for name, rx in _ITEM:
        if rx.match(item):
            return name, _RX[name]
    return item.casefold(), _literal(item)


def _named_in(lines):
    """KNOWN names found in running resume lines, in the order they first appear."""
    found = []
    for line in lines:
        hits = [(m.start(), name) for name, rx in _TEXT for m in [rx.search(line)] if m]
        found.extend(name for _, name in sorted(hits))
    return found


def _lines(profile, variant):
    """(the lines of the resume being sent, the lines of his other variants)."""
    variants = profile.get("variants") if isinstance(profile.get("variants"), dict) else {}
    text = lambda xs: [s for s in (xs or []) if isinstance(s, str)]
    own = text(profile.get("shared")) + text(variants.get(variant))
    other = [s for name in variants if name != variant for s in text(variants[name])]
    return own, other


def _inventory(profile, variant):
    """inventory(), with the pattern that finds each skill in a posting: [(name, key, own, pattern)]."""
    if not isinstance(profile, dict):
        return []
    out, seen = [], set()

    def add(key, name, rx, own):
        if key not in seen:
            seen.add(key)
            out.append((name, key, own, rx))

    for own, lines in zip((True, False), _lines(profile, variant)):
        items, subs = [], []
        for line in lines:
            a, b = _listed(line)
            items += a
            subs += b
        prose = [l for l in lines if not _SKILLS_LINE.match(l)]
        spelled = {}                                  # key -> the resume's own spelling, sub-items too
        for item in items + subs:
            spelled.setdefault(_resolve(item)[0], item)
        for item in items:
            key, rx = _resolve(item)
            add(key, item, rx, own)
        for name in _named_in(prose):
            add(name, spelled.get(name, name), _RX[name], own)
        for item in subs:
            key, rx = _resolve(item)
            add(key, item, rx, own)
    return out


def inventory(profile, variant):
    """Every skill the resume file names -> [{"name", "key", "own"}], best first.

    own   True for a skill on the variant he is sending (or in the lines every variant shares), False
          for one that only another variant carries. It is still his; it is just not on this page.

    Order: the variant's "Skills:" items as listed, then names its other lines mention, then the
    parenthesised sub-items ("AWS Cognito"), then the same three from his other variants. A skill is
    listed once, under the spelling it was first met in.
    """
    return [{"name": name, "key": key, "own": own} for name, key, own, _ in _inventory(profile, variant)]


# --------------------------------------------------------------------------
# the recommendation

def _note(chosen, matched, variant, read_from):
    """Where the list came from, in a sentence or two, and then by name any skill on it that the resume
    he is sending does not carry. `chosen` is the list as _inventory rows, the posting's first."""
    if not chosen:
        return "The resume file names no skills, so there is nothing to suggest."
    mine = "your %s resume" % variant if variant else "your resume"
    rest = chosen[matched:]
    # The fill only runs past the resume he is sending when that one names fewer skills than the limit.
    spills = bool(variant) and any(not own for _, _, own, _ in rest)
    source = "%s and then your other resumes, in their order" % mine if spills else "%s, in its order" % mine
    if read_from == "page" and matched:
        if not rest:
            note = "The posting names all %d." % matched if matched > 1 else "The posting names it."
        else:
            note = "The posting names the first%s. The rest are from %s." % (
                " %d" % matched if matched > 1 else "", source)
    else:
        lead = {"page": "The posting names none of the skills on your resume",
                "unreadable": "The posting could not be read"}.get(read_from, "The posting has not been read yet")
        note = "%s, so these are from %s." % (lead, source)
    others = [name for name, _, own, _ in chosen if not own]
    if variant and others:
        note += " Not on %s: %s." % (mine, ", ".join(others))
    return note


def recommend(text, profile, variant, limit=LIMIT, read_from=None):
    """The skills to enter for one posting.

    text       the posting's text; "" or None when it has not been read or could not be
    profile    the resume file as letter.load_profile returns it
    variant    the resume variant the ranker picked for the row ("SWE", "Data", ...)
    read_from  where `text` came from: "page", "unreadable" (a fetch that failed) or None (not tried).
               Stored so the caller knows what has been attempted, as pay.expected does.

    -> {"skills": [{"name", "posting", "own"}], "matched", "limit", "variant", "read", "note"}
       skills   at most `limit`. Those the posting names first, each group in the resume's order.
                posting: the posting names it. own: it is on the variant he is sending.
       matched  how many of `skills` the posting names
       note     where the list came from, and by name any skill on it that `variant` does not carry
    """
    limit = max(1, int(limit))
    inv = _inventory(profile, variant)
    body = text or ""
    named = [s for s in inv if body and s[3].search(body)]
    # Fill from the resume he is sending; his other variants only once that runs out.
    rest = [s for s in inv if s not in named]
    rest = [s for s in rest if s[2]] + [s for s in rest if not s[2]]
    chosen = (named + rest)[:limit]
    matched = min(len(named), limit)
    return {
        "skills": [{"name": name, "posting": i < matched, "own": own}
                   for i, (name, _, own, _) in enumerate(chosen)],
        "matched": matched, "limit": limit, "variant": variant or "", "read": read_from,
        "note": _note(chosen, matched, variant, read_from),
    }

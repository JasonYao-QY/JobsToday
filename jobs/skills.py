# -*- coding: utf-8 -*-
"""Skills to enter on an application form with a Skills box (Workday, Oracle Cloud): at most ten, every one
from his resumes.

The form has a Skills box: type a skill, pick it from the list, repeat. This answers "which ones" for one
posting. Nothing is suggested that no resume names, for the same reason a cover letter is written only from
them: a skill on the form that no line of a resume backs is a claim he would have to defend in an interview.

Which resumes. All five variants (his rule, 2026-10-19): he enters every experience on an application
whatever resume is attached, so a skill on any variant is his to enter. The attached variant only breaks
ties.

The order of the ten:
  1. the skills the posting names: those under a "preferred" / "nice to have" heading (or in a line that
     calls itself a plus) after all the others, and within each group the one named earlier first
  2. the skills the company's line of work asks for even when its posting does not name them (DOMAINS:
     a GPU or hardware firm gets C++, OpenCL and GPU), when a resume names them. These keep their places
     even when the posting alone names ten skills.
  3. the attached variant's skills in its own order
  4. the rest, from his other variants

Pure. A URL, the posting's text and the resume profile in; a small dict out. No I/O, no network, no key.
batch.py fetches the page and loads the profile (jobs-data/resume.json, the file letter.py reads).

  form_of(url)                         "Workday", "Oracle" or None: does this application have a Skills box?
  is_workday(url)                      is this application on Workday?
  inventory(profile, variant)          the skills his resumes name, the attached variant first
  recommend(text, profile, variant)    the dict a row carries

Whose skill. A skill is his when a resume names it: as an item of a "Skills:" line, or, for the names in
KNOWN, anywhere in a resume's lines ("wrote an LLM helper" names LLM). KNOWN holds only names that are
safe to spot in a sentence.

In the posting. A skill is in the posting when the posting names it under any spelling KNOWN lists
("Postgres" for PostgreSQL, "JS" for JavaScript). Names that are also ordinary words are matched in
their own capitals ("Swift", not a swift reply; "REST", not the rest of the team), and Go only where a
language would stand: in a list, or after "in". A skill KNOWN has never heard of is matched as written.
"""

import bisect
import re
import urllib.parse

__all__ = ["LIMIT", "KNOWN", "DOMAINS", "form_of", "is_workday", "inventory", "recommend"]

# The most he wants to type into the form.
LIMIT = 10

# Application sites whose form has a Skills box, by the host the posting link is on.
_FORMS = (("Workday", ("myworkdayjobs.com", "myworkdaysite.com", "myworkday.com")),
          ("Oracle", ("oraclecloud.com",)))


def form_of(url):
    """"Workday" or "Oracle" (Oracle Cloud's candidate site) for a posting whose application form has a
    Skills box, whatever tenant or data centre stands in front of the host; None for any other."""
    try:
        host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return None
    for name, hosts in _FORMS:
        if any(host == h or host.endswith("." + h) for h in hosts):
            return name
    return None


def is_workday(url):
    """True for a posting hosted on Workday, whatever the tenant or data centre in front of the host."""
    return form_of(url) == "Workday"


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
# How a "Skills:" item is recognised as one of KNOWN: its own item spelling, or any spelling a posting
# uses. Both, so "Hugging Face Transformers" on a Skills line is Transformers, the same skill a bullet's
# "Hugging Face Transformers" names, and is listed once.
_ITEM = [(name, re.compile(r"(?:%s)\Z" % "|".join(p for p in (item, text) if p), re.I))
         for name, text, _, item in KNOWN]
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
    """Every skill his resumes name, all variants -> [{"name", "key", "own"}], the attached one first.

    own   True for a skill on the variant he is sending (or in the lines every variant shares), False
          for one that only another variant carries. It is still his to enter; own only orders the list.

    Order: the variant's "Skills:" items as listed, then names its other lines mention, then the
    parenthesised sub-items ("AWS Cognito"), then the same three from his other variants. A skill is
    listed once, under the spelling it was first met in.
    """
    return [{"name": name, "key": key, "own": own} for name, key, own, _ in _inventory(profile, variant)]


# --------------------------------------------------------------------------
# the company's line of work

# Skills a company's line of work asks for whether or not its posting names them (his rule, 2026-10-19).
# (label, skills, companies); a company is matched by name, as the feed spells it. Only skills a resume
# names are ever offered from here.
DOMAINS = [
    ("GPU / hardware firm", ["C++", "OpenCL", "GPU"], [
        "NVIDIA", "AMD", "Intel", "Qualcomm", "Arm", "Micron", "Micron Technology", "Broadcom", "Marvell",
        "Texas Instruments", "Analog Devices", "Cerebras", "Cerebras Systems", "Groq", "SambaNova",
        "SambaNova Systems", "Tenstorrent", "Etched", "d-Matrix", "Lightmatter", "SiFive", "Synopsys",
        "Cadence", "Cadence Design Systems", "Apple Silicon", "Samsung Semiconductor", "Graphcore",
    ]),
    ("trading firm", ["Python", "C++", "SQL"], [
        "Citadel", "Citadel Securities", "Jane Street", "Two Sigma", "Hudson River Trading", "D. E. Shaw",
        "Jump Trading", "Optiver", "IMC Trading", "Susquehanna International Group (SIG)",
        "Susquehanna International Group", "DRW", "Tower Research Capital", "Five Rings", "Five Rings Capital",
        "Radix Trading", "XTX Markets", "PDT Partners", "Renaissance Technologies", "Millennium",
        "Millennium Management", "Point72", "AQR Capital Management", "Headlands Technologies",
        "Akuna Capital", "Virtu Financial", "Chicago Trading Company", "Old Mission", "Belvedere Trading",
        "DV Trading", "Voleon", "Arrowstreet Capital", "Squarepoint Capital", "Schonfeld", "Balyasny",
        "Walleye Capital", "Geneva Trading", "Flow Traders", "Wolverine Trading", "Peak6",
        "Garda Capital Partners", "Quantbot Technologies", "Brevan Howard", "Man Group", "Marshall Wace",
        "WorldQuant", "G-Research", "Maven Securities", "Capula", "TransMarket Group", "Bridgewater",
        "Bridgewater Associates", "Hudson Bay Capital", "Qube Research & Technologies",
    ]),
    ("AI lab", ["PyTorch", "Transformers"], [
        "OpenAI", "Anthropic", "Google DeepMind", "DeepMind", "xAI", "Mistral AI", "Cohere", "Hugging Face",
        "Perplexity", "Perplexity AI", "Together AI", "Character.AI", "Thinking Machines Lab",
        "Safe Superintelligence", "Reflection AI", "Runway", "Stability AI", "Midjourney", "Inflection AI",
        "Adept", "Reka", "Essential AI", "Magic", "Poolside",
    ]),
]


def _plain_key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").casefold())


def _domain(company, company_key=None):
    """(label, skills) of the company's line of work, or (None, [])."""
    key = company_key or _plain_key
    ck = key(company or "")
    if not ck:
        return None, []
    for label, names, companies in DOMAINS:
        if any(key(c) == ck for c in companies):
            return label, names
    return None, []


# --------------------------------------------------------------------------
# required before preferred

# A heading (or the start of a sentence) that opens the preferred part of a posting.
_PREFERRED = re.compile(
    r"^\W*(?:preferred|desired|bonus|nice[- ]to[- ]haves?|pluses|good[- ]to[- ]haves?|ways to stand out"
    r"|what (?:would|will|could) make you stand out|additional (?:preferred |desired )?(?:qualifications|skills)"
    r"|(?:it(?:'s| is| would be) )?(?:a )?(?:plus|bonus)(?: points)?\b|extra credit|we(?:'d| would) love"
    r"|even better|stand out)", re.I)
# A heading that opens any other part: the requirements, the duties, the team.
_OTHER = re.compile(
    r"^\W*(?:minimum|basic|required|key|must[- ]haves?|core|requirements|qualifications|responsibilities"
    r"|what you(?:'ll| will)? (?:need|bring|do|have|work on)|what we(?:'re| are) looking for|who you are"
    r"|you (?:have|bring|will|are)|about (?:the|this|us|you)|the role|the team|the opportunity|benefits"
    r"|compensation|pay|salary|why join|our team|job description|overview|duties|skills)\b", re.I)
# A line or sentence that marks only itself as a plus: "Experience with CUDA is a plus."
_A_PLUS = re.compile(r"\b(?:is|are|would be|a) (?:a )?(?:big |huge )?(?:plus|bonus)\b|\bpreferred\W*$"
                     r"|\bnice to have\b", re.I)
_SEGMENT = re.compile(r"[^\n.!?]*(?:[.!?]+|\n|$)")


def _preferred_spans(text):
    """[(start, end)] of the text that is preferred, not required: the segments (lines, sentences) under a
    preferred heading until the next heading, and any segment that calls itself a plus."""
    spans, preferred = [], False
    for m in _SEGMENT.finditer(text or ""):
        seg = m.group(0)
        if not seg.strip():
            continue
        head = seg.split(":", 1)[0] if ":" in seg[:60] else (seg if len(seg.strip()) <= 60 else "")
        if head and _PREFERRED.match(head):
            preferred = True
        elif head and _OTHER.match(head):
            preferred = False
        if preferred or _A_PLUS.search(seg):
            spans.append((m.start(), m.end()))
    return spans


def _named_in_posting(inv, body):
    """The inventory rows the posting names, ordered required before preferred and earlier first."""
    spans = _preferred_spans(body)
    starts = [a for a, _ in spans]

    def preferred(pos):
        i = bisect.bisect_right(starts, pos) - 1
        return i >= 0 and spans[i][0] <= pos < spans[i][1]

    found = []
    for row in inv:
        best = None
        for m in row[3].finditer(body):
            place = (1 if preferred(m.start()) else 0, m.start())
            best = place if best is None or place < best else best
            if place[0] == 0:
                break                               # the first required mention is the earliest one
        if best is not None:
            found.append((best, row))
    return [row for _, row in sorted(found, key=lambda x: x[0])]


# --------------------------------------------------------------------------
# the recommendation

def _note(matched, domain_used, domain_label, variant, read_from, chosen):
    """Where the list came from, in a sentence or two."""
    if not chosen:
        return "The resume file names no skills, so there is nothing to suggest."
    mine = "your %s resume" % variant if variant else "your resume"
    rest = len(chosen) - matched - len(domain_used)
    bits = []
    if read_from == "page" and matched:
        if matched == len(chosen):
            bits.append("The posting names all %d." % matched if matched > 1 else "The posting names it.")
        else:
            bits.append("The posting names the first %d, required before preferred." % matched if matched > 1
                        else "The posting names the first.")
    else:
        lead = {"page": "The posting names none of the skills on your resumes",
                "unreadable": "The posting could not be read"}.get(read_from, "The posting has not been read yet")
        bits.append("%s." % lead)
    if domain_used:
        bits.append("%s %s for a %s." % ("Then" if bits and matched else "First", _joined(domain_used),
                                         domain_label))
    if rest > 0:
        bits.append("The rest are from %s, then your other resumes." % mine)
    return " ".join(bits)


def _joined(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def recommend(text, profile, variant, limit=LIMIT, read_from=None, company="", company_key=None):
    """The skills to enter for one posting.

    text         the posting's text; "" or None when it has not been read or could not be
    profile      the resume file as letter.load_profile returns it
    variant      the resume variant the ranker picked for the row ("SWE", "Data", ...); it breaks ties
    read_from    where `text` came from: "page", "unreadable" (a fetch that failed) or None (not tried).
                 Stored so the caller knows what has been attempted, as pay.expected does.
    company      the posting's company, for DOMAINS; company_key how names are compared (batch.py passes
                 the tracker's)

    -> {"skills": [{"name", "posting", "domain", "own"}], "matched", "limit", "variant", "read", "domain",
        "note"}
       skills   at most `limit`, in the order the module docstring gives. posting: the posting names it.
                domain: it is there for the company's line of work. own: it is on the attached variant.
       matched  how many of `skills` the posting names
       domain   the company's line of work when DOMAINS knows it, else None
       note     where the list came from
    """
    limit = max(1, int(limit))
    inv = _inventory(profile, variant)
    body = text or ""
    named = _named_in_posting(inv, body) if body else []
    label, wanted = _domain(company, company_key)
    by_key = {row[1]: row for row in inv}
    domain = [by_key[k] for k in wanted if k in by_key and by_key[k] not in named]
    # A long posting can name ten of his skills by itself. The company's line of work still gets its
    # places (up to a third of the list): NVIDIA's posting names C++ and GPU but not OpenCL, and OpenCL is
    # the point of his GPU project.
    domain = domain[:limit // 3]
    named = named[:limit - len(domain)]
    rest = [row for row in inv if row not in named and row not in domain]
    rest = [row for row in rest if row[2]] + [row for row in rest if not row[2]]
    chosen = (named + domain + rest)[:limit]
    matched = len(named)
    domain_used = [row[0] for row in chosen[matched:matched + len(domain)] if row in domain]
    return {
        "skills": [{"name": name, "posting": i < matched, "domain": (name, key, own, rx) in domain, "own": own}
                   for i, (name, key, own, rx) in enumerate(chosen)],
        "matched": matched, "limit": limit, "variant": variant or "", "read": read_from,
        "domain": label, "note": _note(matched, domain_used, label, variant, read_from, chosen),
    }

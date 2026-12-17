"""Ranking: eligible verdicts -> ordered, explained, with a city and a resume.

Pure. Takes filters.check output (the eligible variants and locations
only) and returns entries whose score is a plain sum of named parts. The
parts are the explanation: he will disagree with an order and will want to
see why something placed where it did (proposal §7.4), so every point is
attached to a sentence, and nothing else moves the score.

Preferences, in his order (proposal §6; the firm part revised 2026-10-03):
  1. model-building work above evaluation / QA framing; "model risk
     validation" and similar rank low even at good firms
  2. the firm: top-tier trading firms and FAANG-level tech first, then
     strong firms, then other large employers, all of them above small
     robotics startups
  3. SWE roles in the Bay Area or Seattle; finance roles in NYC, Chicago
     or Boston; pick the preferred city of a multi-city req

The weights encode that order: the work-type part spans the widest range
(-6 to +6), the firm tier 0 to +6, city up to +3, then +-1 adjustments.

The firm part is a tier table, not a yes/no. It used to be one "large
firm" flag worth +3, which gave General Motors and Jane Street the same
credit and let a preferred city outweigh the difference between them: an
ML role at a carmaker's Bay Area office (6+3+3) outranked a software role
at any trading firm in New York (5+3+3). Three tiers (+6 / +4 / +2) are
what separate them now.

Work type still does not strictly dominate: a top-tier firm's analytics
role in a preferred city (-1+6+3) outranks an unknown firm's SWE role
elsewhere (+5).

AI in a title is not model building by itself (his call, 2026-11-17). Once
the big-firm roles ran out, batches filled with titles like "AI Business
Strategy & Operations Intern" and "AI Education Intern", which the word
"AI" alone had put level with machine-learning engineering (+6). A title
that names business or analytics work and no engineering or science role
now counts as an analytics role (-1).

Big firms first (his call, 2026-11-11: "make sure that I still fall largely
on big firms"). The score alone did not do that: new postings are mostly
firms on no tier list, and an unknown firm's ML role in the Bay Area
(6+3+1) outscores a large firm's SWE role elsewhere (5+2), so batch after
batch filled with unknown firms while big-firm roles waited. prioritize()
now puts every big-firm role (a firm on a tier list, a role that is not
analytics, evaluation or validation work, scoring 6 or more) ahead of the
rest, each group in score order, so a smaller firm only fills a batch once
the big-firm roles have run out. The scores do not
change; a row that a lower-scoring big-firm role now precedes gets a
zero-point part saying why.
"""

import re

__all__ = [
    "DEFAULT_PREFS",
    "is_finance",
    "firm_tier",
    "resume_for",
    "score",
    "rank",
    "big_firm_role",
    "prioritize",
]

_T = lambda p: re.compile(p, re.I)

# --------------------------------------------------------------------------
# preferences as data, so a disagreement is a one-line edit

DEFAULT_PREFS = {
    "work": [
        # (points, label, pattern) — first match wins, so order matters:
        # evaluation wording beats a model-building word in the same title
        # ("ML Model Validation Intern" is validation work).
        (-6, "model risk / validation framing",
         r"\bmodel risk\b|\bmodel validation\b|\bvalidation\b|\bverification\b"),
        (-4, "evaluation, QA or test framing",
         r"\bevaluation\b|\beval\b|\bqa\b|\bquality assurance\b|\btest(ing)?\b"
         r"|\blabel(l)?ing\b|\bannotation\b|\bbenchmark"),
        # AI wording on a business role (his call, 2026-11-17): "AI Business Strategy & Operations Intern",
        # "AI Education Intern" and "Data Analyst Intern - AI & Machine Learning Focus" are business or
        # analytics work, so they rank with the analytics roles below and not as model building. Not when
        # the title also names an engineering or science role ("AI Engineer Intern - Mission Innovation
        # Lab"). Operations research and ML operations are not business work.
        (-1, "analytics or business role that mentions AI",
         r"^(?!.*\b(?:engineer\w*|developer\w*|programmer\w*|scientist\w*|researcher\w*"
         r"|research\s+(?:engineer\w*|scientist\w*|intern\w*)|member of technical staff|quant\w*)\b)"
         r"(?=.*\b(?:machine learning|ml|deep learning|ai|artificial intelligence|llms?|generative|genai"
         r"|agentic|computer vision|nlp)\b)"
         r".*\b(?:analysts?|analytics|strateg\w*|(?<!ml )operations(?! research)|operators?|enablement"
         r"|transformation|education\w*|educators?|sales|marketing|product\s+manag\w*|project\s+manag\w*"
         r"|talent\s+(?:development|acquisition|management)|people\s+(?:development|operations|analytics)"
         r"|human\s+resources|audit\w*|consult\w*|business|innovation|design|designers?|economics"
         r"|tokenomics|policy|legal|communications|governance|compliance|finance|accounting|customers?"
         r"|partnerships?|digital\s+learning)\b"),
        (6, "model-building work",
         r"\bmachine learning\b|\bml\b|\bdeep learning\b|\bai\b|\bartificial intelligence\b"
         r"|\bapplied scientist\b|\bresearch engineer\b|\bperception\b|\bcomputer vision\b"
         r"|\bllm\b|\bgenerative\b|\bgenai\b|\bmultimodal\b|\bnlp\b|\brobot learning\b"
         r"|\bautonomy\b|\bmodel(ing|ling)?\b"),
        (5, "software engineering",
         r"\bsoftware\b|\bswe\b|\bdeveloper\b|\bbackend\b|\bback-end\b|\bfull[- ]?stack\b"
         r"|\binfrastructure\b|\bplatform\b|\bdistributed\b|\bcompiler\b"
         r"|\bmember of technical staff\b"),
        (5, "quant development / research",
         r"\bquant\w*\b|\btrading\b|\balgorithmic\b"),
        (3, "data science / data engineering",
         r"\bdata scien\w+\b|\bdata engineer\w*\b|\bdata platform\b"),
        (-1, "analytics / business role",
         r"\banalyst\b|\banalytics\b|\bbusiness intelligence\b|\bproduct\b|\boperations\b"
         r"|\binvestment banking\b|\bmarketing\b"),
    ],
    # (points, label, names) — first match wins. A name counts only when its
    # company key equals the listing's, so each firm is spelled the way the
    # feed spells it ("Five Rings Capital", "Akuna Capital University")
    # next to its usual name. Loose matching is not used here on purpose:
    # it files "Capital Group" under every firm with Capital in its name.
    # Which tier a firm sits in is his call; moving a name between the
    # lists is the whole edit.
    "tiers": [
        (6, "top-tier firm", [
            # FAANG-level tech and the frontier AI labs
            "Google", "Alphabet", "Google DeepMind", "Apple", "Microsoft", "Amazon",
            "Amazon Web Services", "Meta", "Meta Platforms", "NVIDIA", "Netflix", "OpenAI",
            "Anthropic", "xAI", "Databricks", "Stripe", "Waymo", "Uber", "Airbnb", "LinkedIn",
            # the trading firms and funds that recruit at that level
            "Citadel", "Citadel Securities", "Jane Street", "Jane Street Capital", "Two Sigma",
            "Hudson River Trading", "D. E. Shaw", "Jump Trading", "Optiver", "IMC Trading",
            "Susquehanna International Group (SIG)", "Susquehanna International Group", "DRW",
            "Tower Research Capital", "Five Rings", "Five Rings Capital", "Radix Trading",
            "XTX Markets", "PDT Partners", "Renaissance Technologies", "Bridgewater",
            "Bridgewater Associates", "Millennium", "Millennium Management", "Point72",
            "AQR Capital Management", "Headlands Technologies",
        ]),
        (4, "strong firm", [
            "Salesforce", "Adobe", "Snowflake", "Palantir", "Tesla", "SpaceX", "Lyft", "Snap",
            "Pinterest", "DoorDash", "Instacart", "Coinbase", "Robinhood", "Figma", "Notion",
            "Scale AI", "Roblox", "Datadog", "Cloudflare", "Rippling", "Ramp", "Brex", "Plaid",
            "Block", "Affirm", "Chime", "Shopify", "Spotify", "Reddit", "Duolingo", "Atlassian",
            "Dropbox", "Bloomberg", "Intuit", "ServiceNow", "Workday", "Qualcomm", "AMD", "Twilio",
            "Zoom", "Discord", "MongoDB", "Confluent", "Samsara", "Verkada", "Harvey", "Sierra",
            "Glean", "Decagon", "Perplexity", "Perplexity AI", "Cohere", "Together AI",
            "Applied Intuition", "Zoox", "Nuro", "Aurora", "Aurora Innovation", "Skydio",
            "TikTok", "ByteDance", "Epic Games", "Riot Games", "Electronic Arts", "Kensho",
            "Goldman Sachs", "Morgan Stanley", "JPMorgan Chase", "BlackRock", "Capital One",
            "Akuna Capital", "Akuna Capital University", "Virtu Financial",
            "Chicago Trading Company", "Old Mission", "Belvedere Trading", "DV Trading", "Voleon",
            "Arrowstreet Capital", "Squarepoint Capital", "Schonfeld", "Balyasny",
            "Walleye Capital", "Verition Fund Management", "Geneva Trading", "Flow Traders",
            "Wolverine Trading", "Peak6", "Garda Capital Partners", "Quantbot Technologies",
            "Brevan Howard", "Man Group", "Aquatic Capital Management", "Marshall Wace",
            "WorldQuant", "G-Research", "Maven Securities", "Viking Global", "Capula",
            "TransMarket Group",
        ]),
        (2, "large firm", [
            "Oracle", "IBM", "Intel", "Cisco", "Dell Technologies", "HP", "HP IQ",
            "Hewlett Packard (HP)", "Visa", "Mastercard", "PayPal", "Walmart", "Target", "Samsung",
            "Samsung Research America", "Samsung Semiconductor", "Sony", "Sony Interactive Entertainment", "Siemens",
            "Bosch", "Robert Bosch", "GE Vernova", "General Motors", "Ford", "Boeing", "Honeywell",
            "Motorola", "Motorola Solutions", "Nokia", "Marvell", "Micron", "Micron Technology", "Broadcom",
            "Texas Instruments", "Applied Materials", "Cadence", "Cadence Design Systems",
            "Synopsys", "Autodesk", "Palo Alto Networks", "CrowdStrike", "eBay", "Expedia",
            "Wayfair", "State Farm", "Allstate", "Allstate Insurance Company", "Progressive",
            "Liberty Mutual", "MetLife", "Prudential", "Prudential Financial",
            "Fidelity Investments", "Charles Schwab", "American Express", "Wells Fargo",
            "Bank of America", "Citi", "Citigroup", "Barclays", "Deutsche Bank", "UBS", "BNY",
            "Royal Bank of Canada", "Disney", "The Walt Disney Company", "Nike",
            "Johnson & Johnson", "Nasdaq", "CME Group", "Intercontinental Exchange",
            "S&P Global", "Moody's", "MSCI", "Splunk", "VMware", "Arm", "Lockheed Martin",
        ]),
    ],
    # Small robotics startups rank below the tiered firms (proposal §6). Only
    # applied when the company is in no tier.
    "robotics": r"\brobot\w*\b|\bautonom\w*\b|\bdrone\w*\b",
    # Self-driving and robotics companies. Their ML roles get the MLLM resume (his robotics
    # perception and world-model work) even when the title says nothing about robots ("Semantics
    # Intern"). A company whose name says robot/autonomous/drone counts without being listed here.
    "av_names": [
        "Waymo", "Zoox", "Nuro", "Aurora", "Aurora Innovation", "Cruise", "Motional", "Applied Intuition",
        "Kodiak Robotics", "Wayve", "May Mobility", "Pony.ai", "WeRide", "Gatik", "Waabi", "Stack AV",
        "Torc Robotics", "Plus", "Skydio", "Zipline", "Boston Dynamics", "Figure", "Figure AI",
        "Agility Robotics", "1X", "1X Technologies", "Physical Intelligence", "Skild AI", "Covariant",
        "Dexterity", "Intrinsic", "Apptronik", "Sanctuary AI", "Serve Robotics", "Symbotic",
        "Locus Robotics", "Shield AI", "Anduril", "Anduril Industries", "Bear Robotics",
    ],
    "finance_names": [
        "Citadel", "Citadel Securities", "Jane Street", "Two Sigma",
        "Hudson River Trading", "D. E. Shaw", "Susquehanna International Group (SIG)",
        "Optiver", "IMC Trading", "Akuna Capital", "DRW", "Jump Trading",
        "Tower Research Capital", "Virtu Financial", "Chicago Trading Company",
        "Five Rings", "Old Mission", "PDT Partners", "AQR Capital Management",
        "Bridgewater Associates", "Millennium", "Point72", "Balyasny",
        "Schonfeld", "Belvedere Trading", "Geneva Trading", "DV Trading", "Voleon",
        "Arrowstreet Capital", "Man Group", "Squarepoint Capital", "XTX Markets",
        "Radix Trading", "Headlands Technologies", "Flow Traders",
        "Wolverine Trading", "Peak6", "Garda Capital Partners", "Quantbot Technologies",
        "Brevan Howard", "Walleye Capital", "Verition Fund Management",
        "JPMorgan Chase", "Goldman Sachs", "Morgan Stanley", "Citi", "Citigroup",
        "Bank of America", "Wells Fargo", "Barclays", "Deutsche Bank", "UBS", "RBC",
        "State Street", "BNY", "Northern Trust", "BlackRock", "Fidelity Investments",
        "Charles Schwab", "Vanguard", "American Express", "Capital One", "Discover",
        "Visa", "Mastercard", "PayPal", "Stripe", "Block", "Coinbase", "Robinhood",
        "Plaid", "Affirm", "Chime", "Brex", "Ramp", "FIS", "Fiserv", "Nasdaq",
        "CME Group", "Intercontinental Exchange", "Cboe", "Tradeweb", "LSEG",
        "Bloomberg", "S&P Global", "Kensho", "Moody's", "MSCI", "Enova", "Ally",
        "Synchrony", "Lazard", "LPL Financial", "OCC", "Finastra", "Talos",
        "Kalshi", "Nubank", "SoFi", "Marqeta", "Adyen", "Lazard",
    ],
    "finance_words": r"\bcapital\b|\btrading\b|\bsecurities\b|\bfinancial\b|\bbank\w*\b"
                     r"|\bpayments?\b|\bfund\b|\binvestments?\b|\basset management\b"
                     r"|\bexchange\b|\bmarkets\b|\bcredit\b",
    "cities": {
        # track -> {metro: points}
        "swe": {"bay_area": 3, "seattle": 3, "nyc": 1, "boston": 1, "chicago": 1},
        "finance": {"nyc": 3, "chicago": 3, "boston": 3, "bay_area": 1, "seattle": 1},
    },
    # Big firms first (2026-11-11). A big-firm role is one at a firm on a tier list worth at least
    # min_firm_points (2: every tier), whose work type is worth at least min_work_points (0: anything
    # but analytics, evaluation and validation work, so "Research Intern" at a top-tier firm counts even
    # though the title names no work type) and whose whole score is at least min_score (6: a weak fit at
    # a big firm, such as an industrial-engineering role in a city he did not pick, does not jump the
    # queue). Those come first, best first; the rest follow, best first. None ranks on score alone.
    "big_first": {"min_firm_points": 2, "min_work_points": 0, "min_score": 6},
    "robotics_points": -1,
    "masters_points": 1,
    "bachelors_tag_points": -1,
    # term_unstated: SimplifyJobs gave no season and Summer 2027 is assumed (filters.py, 2026-11-17).
    "flag_points": {"texas": -1, "coop": -1, "multi_term": -1, "location_unknown": -1, "term_unstated": -1},
    "fresh_days": 3,
    "fresh_points": 0.5,
}


def _key(s):
    s = (s or "").casefold().replace("’", "'")
    s = re.sub(r"[^\w\s&'.-]", " ", s)
    return " ".join(s.split())


def _in(company, names, company_key=None):
    k = company_key or _key
    ck = k(company)
    return any(k(n) == ck for n in names)


def is_finance(listing_or_verdict, prefs=None, company_key=None):
    prefs = prefs or DEFAULT_PREFS
    company = listing_or_verdict.get("company") or ""
    cat = listing_or_verdict.get("category")
    if cat is None and listing_or_verdict.get("variants"):
        cat = listing_or_verdict["variants"][0].get("category")
    if cat == "Quant":
        return True
    if _in(company, prefs["finance_names"], company_key):
        return True
    return bool(_T(prefs["finance_words"]).search(company))


def firm_tier(company, prefs=None, company_key=None):
    """(points, label) of the first tier that names `company`, or None when
    no tier does. An untiered firm is not marked down: most of the feed is
    firms nobody has an opinion about, and they score 0 here."""
    prefs = prefs or DEFAULT_PREFS
    for points, label, names in prefs["tiers"]:
        if _in(company, names, company_key):
            return points, label
    return None


# --------------------------------------------------------------------------
# resume variant
#
# Five variants, one per kind of role (his rules, 2026-10-19), checked in this order; the first that
# applies picks:
#   MLLM     robotics, embodied AI, autonomy / AV, perception, planning, prediction; and an ML role at a
#            self-driving or robotics company whatever its title says. It leads with his robotics
#            perception and world-model work. Evaluation and multimodal wording stays here too: its
#            Methods line is ablations, seeded harnesses and metric calibration.
#   AIML     generative media, LLM post-training, alignment, foundation models, GenAI, RAG; then any
#            other machine-learning role. It leads with his generative-model and retrieval projects.
#   Data     data science, analytics, quant research
#   SWE-fin  quant development, trading systems, fintech infrastructure: software at a finance firm
#   SWE      the rest

# Unambiguous robotics / autonomy words: these pick MLLM on their own.
_R_ROBOT = _T(r"\brobot\w*|\bembodied\b|\bautonom\w*|\bself[- ]driving\b|\bAV\b|\bperception\b"
              r"|\bcomputer vision\b|\b3d vision\b|\bSLAM\b|\blidar\b|\bsensor fusion\b|\bworld models?\b"
              r"|\bmotion planning\b|\bbehaviou?r prediction\b|\bmanipulation\b|\bdrones?\b")
# Words that are robotics only beside ML wording ("Machine Learning Intern - Planning/Prediction"), not
# in "Product Planning Intern" or "Financial Planning".
_R_ROBOT_WEAK = _T(r"\bplann(?:ing|er)\b|\bprediction\b|\bsemantics?\b|\blocali[sz]ation\b|\bmapping\b"
                   r"|\bintent\b")
_R_GENAI = _T(r"\bgenerative\b|\bgen ?ai\b|\bpost[- ]training\b|\balignment\b|\brlhf\b|\bfine[- ]tun\w*"
              r"|\b(?:reinforcement learning|rl) for llms?\b"
              r"|\bfoundation(?:al)? models?\b|\bRAG\b|\bretrieval[- ]augmented\b|\bdiffusion\b")
_R_LLM = _T(r"\bllms?\b|\blarge language\b|\bmultimodal\b|\bvision[- ]language\b|\bevaluation\b"
            r"|\bbenchmark")
_R_ML = _T(r"\bmachine learning\b|\bml\b|\bdeep learning\b|\bai\b|\bartificial intelligence\b"
           r"|\bapplied scientist\b|\bresearch (engineer|scientist)\b|\bnlp\b")
_R_QUANT_DEV = _T(r"\bquant(?:itative)? (?:developer|development|engineer\w*)\b|\btrading (?:systems?|infrastructure"
                  r"|platform|technology)\b|\bfintech\b|\blow[- ]latency\b|\belectronic trading\b")
_R_QUANT_RESEARCH = _T(r"\bquant(?:itative)? (?:research\w*|analyst|strateg\w*|trader)\b")
_R_DATA_SCIENCE = _T(r"\bdata scien\w*\b|\bdata engineer\w*\b|\banalytics\b|\banalyst\b")
_R_DATA = _T(r"\bdata\b|\banalytics\b|\banalyst\b|\bbusiness intelligence\b"
             r"|\bquantitative research\b|\bquant(itative)? researcher\b|\bresearch\b|\bstatistic")
_R_FIN_RESEARCH = _T(r"\bresearch\b|\banalyst\b|\bquant\w*\b|\banalytics\b|\bmodel(l)?ing\b"
                     r"|\binvesting\b|\bportfolio\b")
_R_BUILD = _T(r"\bsoftware\b|\bswe\b|\bdeveloper\b|\bdevelopment\b|\bengineer\w*\b")
_R_SWE = _T(r"\bsoftware\b|\bswe\b|\bdeveloper\b|\bbackend\b|\bfull[- ]?stack\b"
            r"|\binfrastructure\b|\bplatform\b|\bengineer\b|\btechnology\b|\bdevelopment\b")


def _category(verdict):
    cat = verdict.get("category")
    if cat is None and verdict.get("variants"):
        cat = verdict["variants"][0].get("category")
    return cat or ""


def _av_company(company, prefs, company_key=None):
    """A self-driving or robotics company: listed in av_names, or its name says so."""
    return _in(company, prefs.get("av_names") or [], company_key) or bool(_T(prefs["robotics"]).search(company))


def resume_for(verdict, prefs=None, company_key=None):
    """(variant, why). One of SWE, SWE-fin, Data, AIML, MLLM; the rules are in the comment above.

    Quant *research* at a finance firm goes to Data (his correction of 2026-10-18), quant *development* to
    SWE-fin, which carries the payments/KYC-AML and regulatory bullets plain SWE does not.
    """
    prefs = prefs or DEFAULT_PREFS
    title, company = verdict.get("title") or "", verdict.get("company") or ""
    fin = is_finance(verdict, prefs, company_key)
    ml_words = bool(_R_ML.search(title) or _R_LLM.search(title) or _R_GENAI.search(title))
    if _R_ROBOT.search(title):
        return "MLLM", "robotics / autonomy / perception role"
    if _R_ROBOT_WEAK.search(title) and ml_words:
        return "MLLM", "planning / prediction ML role"
    if (_av_company(company, prefs, company_key) and not _R_DATA_SCIENCE.search(title)
            and (ml_words or _category(verdict) == "AI/ML/Data")):
        return "MLLM", "ML role at a self-driving or robotics company"
    if _R_GENAI.search(title):
        return "AIML", "generative AI / foundation-model role"
    if _R_LLM.search(title):
        return "MLLM", "LLM / multimodal / evaluation wording"
    if _R_ML.search(title):
        return "AIML", "machine-learning role"
    if _R_QUANT_RESEARCH.search(title) and not _R_BUILD.search(title):
        return "Data", "quant research"
    if _R_QUANT_DEV.search(title):
        return "SWE-fin", "quant development / trading systems / fintech infrastructure"
    if fin and _R_SWE.search(title) and not _R_FIN_RESEARCH.search(title):
        return "SWE-fin", "software role at a finance or payments firm"
    if fin and _R_FIN_RESEARCH.search(title) and not _R_BUILD.search(title):
        return "Data", "quant research / modeling at a finance firm"
    if _R_DATA.search(title):
        return "Data", ("quant research at a finance firm" if fin else "data / analytics role")
    if fin:
        return "SWE-fin", "finance or payments firm"
    return "SWE", "software role"


# --------------------------------------------------------------------------
# scoring

def _part(points, text, label):
    """One named piece of a score. `text` is the sentence for the expanded view, `label` the two or three
    words for the one-line summary."""
    return {"points": points, "text": text, "label": label}


_FLAG_LABEL = {"texas": "Texas: check citizenship", "coop": "co-op: check dates",
               "multi_term": "check the term", "location_unknown": "check the location",
               "term_unstated": "check the season"}


def _pick_city(locations, track, prefs):
    """(location, points, text, label). The preferred city of a multi-city req."""
    table = prefs["cities"][track]
    best, best_pts = None, None
    for loc in locations:
        pts = table.get(loc.get("metro"), 0)
        if best is None or pts > best_pts:
            best, best_pts = loc, pts
    if best is None:
        return None, 0, "No US location to pick.", "no location"
    where = best.get("raw") or best.get("city") or "?"
    if best_pts > 0:
        others = len(locations) - 1
        tail = " (chosen from %d cities)" % len(locations) if others else ""
        return best, best_pts, "%s is a preferred city for %s roles%s." % (
            where, "finance" if track == "finance" else "SWE", tail), where
    return best, 0, "%s is not one of the preferred cities." % where, where


def score(verdict, prefs=None, company_key=None, now=None):
    """One eligible verdict -> an entry with score, parts, city, resume."""
    prefs = prefs or DEFAULT_PREFS
    title, company = verdict.get("title") or "", verdict.get("company") or ""
    parts = []

    for pts, label, pat in prefs["work"]:
        if _T(pat).search(title):
            parts.append(_part(pts, "Work type: %s." % label, label))
            break
    else:
        parts.append(_part(0, "Work type: not recognised from the title.", "work type unclear"))

    tier = firm_tier(company, prefs, company_key)
    if tier:
        parts.append(_part(tier[0], tier[1].capitalize() + ".", tier[1]))
    elif _T(prefs["robotics"]).search(company + " " + title):
        parts.append(_part(prefs["robotics_points"], "Small robotics company.", "small robotics company"))

    fin = is_finance(verdict, prefs, company_key)
    track = "finance" if fin else "swe"
    loc, pts, text, where = _pick_city(verdict.get("locations") or [], track, prefs)
    parts.append(_part(pts, text, where))

    sig = verdict.get("signals") or {}
    if sig.get("masters_title"):
        parts.append(_part(prefs["masters_points"], "Title targets Master's students.", "Master's role"))
    for f in verdict.get("flags") or []:
        if f["code"] == "bachelors_tag":
            parts.append(_part(prefs["bachelors_tag_points"], "Tagged Bachelor's only.", "Bachelor's tag"))
        elif f["code"] in prefs["flag_points"]:
            parts.append(_part(prefs["flag_points"][f["code"]], "Needs a check: %s" % f["text"],
                               _FLAG_LABEL.get(f["code"], "needs a check")))

    posted = max([v.get("posted") or 0 for v in verdict.get("variants") or []] or [0])
    if now is not None and posted and now - posted <= prefs["fresh_days"] * 86400:
        parts.append(_part(prefs["fresh_points"], "Posted in the last %d days."
                           % prefs["fresh_days"], "new"))

    resume, why = resume_for(verdict, prefs, company_key)
    variant = None
    if loc is not None:
        variant = next((v for v in verdict.get("variants") or []
                        if v["id"] == loc.get("variant")), None)
    variant = variant or (verdict.get("variants") or [None])[0]
    return {
        "key": verdict.get("key"),
        "company": company,
        "title": title,
        "score": round(sum(p["points"] for p in parts), 2),
        "parts": parts,
        "work_points": parts[0]["points"],          # the work type is always the first part
        "firm_points": tier[0] if tier else 0,
        "track": track,
        "city": loc.get("raw") if loc else None,
        "location": loc,
        "variant_id": variant["id"] if variant else None,
        "url": (loc or {}).get("url") or (variant or {}).get("url") or "",
        "resume": resume,
        "resume_why": why,
        "posted": posted,
        "flags": verdict.get("flags") or [],
    }


def rank(verdicts, prefs=None, company_key=None, now=None):
    """Eligible verdicts -> entries, best first. Ties: newer first, then
    company and title, so the order is stable run to run."""
    entries = [score(v, prefs, company_key, now) for v in verdicts if v.get("ok", True)]
    entries.sort(key=lambda e: (-e["score"], -e["posted"], e["company"].casefold(),
                                e["title"].casefold()))
    return entries


def big_firm_role(entry, prefs=None):
    """True when a scored entry is a big-firm role under prefs["big_first"]: its firm is on a tier list worth
    at least min_firm_points, its work type is worth at least min_work_points and its score is at least
    min_score. Always False when the rule is off."""
    prefs = prefs or DEFAULT_PREFS
    rule = prefs.get("big_first")
    if not rule:
        return False
    return (entry.get("firm_points", 0) >= rule["min_firm_points"]
            and entry.get("work_points", 0) >= rule["min_work_points"]
            and entry.get("score", 0) >= rule.get("min_score", float("-inf")))


def prioritize(entries, prefs=None):
    """Ranked entries -> the order a batch takes them in: the big-firm roles first, then the rest, each group
    in the order it came in (best first, from rank()). With prefs["big_first"] off, the order is unchanged.

    The scores are not touched. A row that now sits below a big-firm role scoring less than it does gets a
    zero-point part saying why, so the score is still the sum of its parts and the order is still
    explained. The entries are copied, not changed."""
    prefs = prefs or DEFAULT_PREFS
    entries = list(entries)
    if not prefs.get("big_first"):
        return entries
    big = [e for e in entries if big_firm_role(e, prefs)]
    rest = [e for e in entries if not big_firm_role(e, prefs)]
    if not big:
        return rest
    lowest = min(e["score"] for e in big)
    moved = []
    for e in rest:
        if e["score"] > lowest:
            why = ("its firm is on no tier list" if not e.get("firm_points")
                   else "its kind of work or its score keeps it out of them")
            e = dict(e, parts=e["parts"] + [_part(0, "Placed after the big-firm roles: %s." % why,
                                                  "after big firms")])
        moved.append(e)
    return big + moved

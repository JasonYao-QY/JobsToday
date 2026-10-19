# -*- coding: utf-8 -*-
"""Build jobs-data/resume.json from the resume spec files, verbatim.

Each one-page resume is generated from a spec (Resume_<date>_<V>.spec.json): sections of items whose kind is
"row" (a heading line: role, employer, dates), "skill" (a labelled skills row) or "bullet". This turns the
five specs into the file letter.py and skills.py read, without rewording anything: a cover letter can only
be as specific as the facts it is given, and the old file's summaries ("Skills lead with...") are why
letters came out vague.

  shared     lines every variant carries: name and contact, education (never the GPA), the roles that are
             on every variant with their dates, and his availability line (his own words, not the resume's:
             carried over from the file being replaced, like do_not_cite)
  variants   per variant: one "Skills:" line made only of tool rows, one "Methods:" line for the method and
             concept rows, then the variant's own headings and bullets in the resume's order, each bullet
             prefixed with the employer or project it belongs to so it stands on its own
  do_not_cite  claims a letter must never make, carried over from the file being replaced (see letter.py)

Public: build, write, VARIANT_KEYS, METHOD_ROWS. Run as `python3 -m jobs.resume <specs folder>` to rebuild
the file in the data folder; the old file's do_not_cite list and availability line are kept.
"""

import datetime
import glob
import json
import os
import re
import sys
import tempfile

__all__ = ["build", "write", "VARIANT_KEYS", "METHOD_ROWS"]

# File name tag -> the variant key the ranker and the Jobs tab use.
VARIANT_KEYS = {"AIML": "AIML", "Data": "Data", "MLLM": "MLLM", "SWE": "SWE", "SWEFin": "SWE-fin"}

# Skills rows that name methods or concepts rather than tools. They go on the "Methods:" line, so the Workday
# skills box is offered tools only. A tool row can still hold one concept item, listed in METHOD_ITEMS.
METHOD_ROWS = ("generative modeling", "evaluation & benchmarking", "evaluation and benchmarking")
METHOD_ITEMS = ("generative modeling",)

_GPA = re.compile(r"\s*GPA:?\s*[0-9.]+(?:\s*/\s*[0-9.]+)?(?:\s*\([^)]*\))?\.?", re.I)
_DASH = re.compile(r"\s*[–—]\s*")          # en/em dash between dates or in a heading


def _plain(s):
    """A heading as a sentence fragment: no dashes (a letter must not inherit them), single spaces.
    "Initech - Robotics Lab" -> "Initech, Robotics Lab"."""
    s = re.sub(r"\s+-\s+", ", ", _DASH.sub(", ", s or ""))
    return " ".join(s.split()).strip(" ,")


def _dates(s):
    """"Jun. 2026 – Aug. 2026" -> "Jun. 2026 to Aug. 2026"."""
    return " ".join(_DASH.sub(" to ", s or "").split())


def _short_org(italic_left):
    """'Initech - Robotics Lab' -> 'Initech'; 'Acme.Com, Inc' -> 'Acme.com'; 'Globex Pte Ltd.' -> 'Globex'.
    ("Pre Ltd." is the same suffix, typed the way resumes often type it.)"""
    org = re.split(r"\s+[-–—]\s+|,", italic_left or "")[0].strip()
    org = re.sub(r"\s+(?:Pre|Pte)\.?\s+Ltd\.?$", "", org)
    return re.sub(r"\.Com$", ".com", org)


def _skill_items(text):
    """Split a skills row on commas outside parentheses."""
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _skills(items):
    """-> (tool rows, method rows), each a list of "a, b, c" strings, rows in the resume's order."""
    tools, methods = [], []
    for it in items:
        label = (it.get("label") or "").strip().rstrip(":").strip()
        parts = _skill_items(it.get("text") or "")
        if label.lower() in METHOD_ROWS:
            methods.append(", ".join(parts))
            continue
        keep = [p for p in parts if not p.lower().startswith(METHOD_ITEMS)]
        concept = [p for p in parts if p.lower().startswith(METHOD_ITEMS)]
        if keep:
            tools.append(", ".join(keep))
        if concept:
            methods.append(", ".join(concept))
    return tools, methods


def _entries(spec):
    """The spec as headed groups: [{"section", "head": (bold row, italic row), "bullets": [...]}]."""
    out = []
    for sec in spec.get("sections") or []:
        title = (sec.get("title") or "").upper()
        cur = None
        for it in sec.get("items") or []:
            kind = it.get("kind")
            if kind == "row" and it.get("lstyle") == "bold":
                cur = {"section": title, "bold": it, "italic": None, "bullets": []}
                out.append(cur)
            elif kind == "row":
                if cur is None or cur["italic"] is not None:
                    cur = {"section": title, "bold": None, "italic": it, "bullets": []}
                    out.append(cur)
                else:
                    cur["italic"] = it
            elif kind == "bullet":
                if cur is None:
                    cur = {"section": title, "bold": None, "italic": None, "bullets": []}
                    out.append(cur)
                cur["bullets"].append((it.get("text") or "").strip())
            elif kind == "skill":
                if cur is None or cur.get("skills") is None:
                    cur = {"section": title, "bold": None, "italic": None, "bullets": [], "skills": []}
                    out.append(cur)
                cur["skills"].append(it)
    return out


def _heading(e):
    """(context prefix for bullets, a heading line or None, a stable key for the role/project)."""
    b, i = e.get("bold") or {}, e.get("italic") or {}
    sec = e["section"]
    if sec == "EXPERIENCE":
        org = _short_org(i.get("left"))
        line = "Role: %s, %s, %s, %s" % (_plain(b.get("left")), _plain(i.get("left") or ""),
                                         (i.get("right") or "").strip(), _dates(b.get("right")))
        return org, line.replace(", ,", ","), ("role", org.lower())
    if sec == "PROJECTS":
        name = b.get("left", "").strip()
        who = (i.get("left") or "").strip()
        when = _dates(b.get("right")) if b.get("right") else ""
        when = re.sub(r"^(\w{3}\. \d{4}) to \1$", r"\1", when)     # "Apr. 2026 to Apr. 2026"
        line = "Project: %s%s%s" % (_plain(name), ", " + _plain(who) if who else "", ", " + when if when else "")
        return "Project " + _plain(name), line, ("project", name.lower())
    if sec.startswith("AWARD"):
        return "Award", None, ("award", "")
    return sec.title(), None, (sec.lower(), "")


def _education(spec):
    """One line per school, its italic row with the GPA taken out (see do_not_cite in letter.py)."""
    lines, cur = [], None
    rows = [it for sec in spec.get("sections") or [] if (sec.get("title") or "").upper() == "EDUCATION"
            for it in sec.get("items") or [] if it.get("kind") == "row"]
    for r in rows:
        if r.get("lstyle") == "bold":
            cur = [r.get("left", "").strip(), (r.get("right") or "").strip()]
        elif cur is not None:
            what = _GPA.sub("", r.get("left") or "").strip()
            lines.append("Education: %s, %s. %s %s" % (cur[0], cur[1], what if what.endswith(".") else what + ".",
                                                       (r.get("right") or "").strip()))
            cur = None
    return [" ".join(l.split()) for l in lines]


def _variant_lines(spec):
    """(variant lines, role keys this variant has, role lines by key)."""
    lines, roles = [], {}
    skills = [it for sec in spec.get("sections") or [] if (sec.get("title") or "").upper() == "SKILLS"
              for it in sec.get("items") or [] if it.get("kind") == "skill"]
    tools, methods = _skills(skills)
    if tools:
        lines.append("Skills: " + "; ".join(tools))
    if methods:
        lines.append("Methods: " + "; ".join(methods))
    body = []
    for e in _entries(spec):
        if e["section"] in ("EDUCATION", "SKILLS"):
            continue
        prefix, heading, key = _heading(e)
        if heading:
            roles[key] = heading
            body.append(("head", key, heading))
        for bullet in e["bullets"]:
            body.append(("bullet", key, "%s: %s" % (prefix, bullet)))
    return lines, body, roles


def build(specs, do_not_cite=(), taken=None, source="", availability=""):
    """specs: {variant key: spec dict}; availability: his "Availability: ..." line, or "". -> the resume.json
    dict."""
    names = {k: v for k, v in specs.items() if isinstance(v, dict)}
    if not names:
        raise ValueError("no resume specs")
    first = names[sorted(names)[0]]
    contact = (first.get("name", "") + " | " + first.get("email", "") + (first.get("contact_rest") or ""))
    parts = {k: _variant_lines(v) for k, v in names.items()}
    # A role or project heading every variant carries is shared; the rest stay with their variants.
    common = set.intersection(*[set(p[2]) for p in parts.values()])
    shared_roles = [h for k, h in parts[sorted(parts)[0]][2].items() if k in common and k[0] == "role"]
    shared = [" ".join(contact.split())] + _education(first) + shared_roles + ([availability] if availability else [])
    variants = {}
    for k, (lines, body, roles) in parts.items():
        out = list(lines)
        for what, key, text in body:
            if what == "head" and key in common and key[0] == "role":
                continue
            out.append(text)
        variants[k] = out
    return {
        "taken": taken or datetime.date.today().isoformat(),
        "source": source or "The resume spec files (verbatim text of each one-page resume).",
        "about": ("What a cover letter is allowed to claim and what the Workday skills box may offer. Personal: it "
                  "lives in the data folder (~/.config/today/jobs-data/) and never in the repository. `shared` is "
                  "on every variant; `variants` holds each variant's own lines, verbatim. `do_not_cite` lists "
                  "claims a letter must never make, whatever the resumes say."),
        "refresh": ("Rebuild with `python3 -m jobs.resume <folder of Resume_*_<V>.spec.json>` from ~/.config/today "
                    "whenever a resume changes; the do_not_cite list and the Availability line are carried over. "
                    "Read fresh on every draft."),
        "name": first.get("name", ""),
        "shared": shared,
        "variants": variants,
        "do_not_cite": list(do_not_cite),
    }


def load_specs(folder):
    """{variant key: spec} for every Resume_*_<V>.spec.json in `folder`."""
    out = {}
    for path in sorted(glob.glob(os.path.join(folder, "Resume_*.spec.json"))):
        tag = os.path.basename(path)[: -len(".spec.json")].split("_")[-1]
        if tag in VARIANT_KEYS:
            with open(path, encoding="utf-8") as f:
                out[VARIANT_KEYS[tag]] = json.load(f)
    return out


def write(path, profile):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".resume-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def main(argv):
    if len(argv) < 2:
        print("usage: python3 -m jobs.resume <specs folder> [out path]")
        return 2
    folder = argv[1]
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from store import APP_DIR
    out = argv[2] if len(argv) > 2 else os.path.join(APP_DIR, "jobs-data", "resume.json")
    keep, availability = [], ""
    try:
        with open(out, encoding="utf-8") as f:
            old = json.load(f)
        keep = old.get("do_not_cite") or []
        availability = next((l for l in old.get("shared") or [] if l.startswith("Availability:")), "")
    except (OSError, ValueError, AttributeError):
        pass
    specs = load_specs(folder)
    profile = build(specs, do_not_cite=keep, availability=availability,
                    source="Resume spec files in %s (%s)" % (os.path.basename(os.path.normpath(folder)),
                                                              ", ".join(sorted(specs))))
    write(out, profile)
    print("wrote %s: %d shared lines, variants %s" % (out, len(profile["shared"]), ", ".join(sorted(specs))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

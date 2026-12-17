# -*- coding: utf-8 -*-
"""Mail: reading Gmail over IMAP, classifying job mail, and the scan that feeds the inbox and the application
tracker. The only module that handles mail credentials (app passwords in the macOS Keychain) and message bodies.

The phrase tables, classify(), company_from() and extract_due() are tuned against real mail; change them only
with a fixture test that shows why (tests/fixtures/mail_samples.json).

Public: scan_all, add_account, has_password, remove_account, LoginFailed, load_config, save_config,
classify, company_from, extract_due, extract_minutes, clean_subject, read_work_auth, lookup_mail,
lookup_query, KEYCHAIN_SERVICE (and CONFIG_FILE).
Passwords never leave this module: callers add, check and remove accounts through the functions above.

A message body does not leave it either. What the rest of the app gets is what was read out of it: a
kind, a company, a deadline, and (read_work_auth) the one sentence, if there is one, that says the job is
closed to someone who needs a visa.
"""

import datetime as dt
import html as htmlmod
import os
import re
import shutil
import ssl
import subprocess
import urllib.parse

import tracker
import icsparse
import workauth
from inbox import load_inbox, merge_inbox, save_inbox
from store import APP_DIR, load_json, new_id, save_json
from textutil import clip
from timeutil import MON3, fmt_minutes, fmt_when, now, short_date, to_date, today_str


CONFIG_FILE = os.path.join(APP_DIR, "config.json")


KEYCHAIN_SERVICE = "today-mail"


def load_config():
    c = load_json(CONFIG_FILE, {}) or {}
    c.setdefault("accounts", [])
    c.setdefault("hosts", {})
    c.setdefault("scan_days", 30)
    c.setdefault("history_since", "2026-06-01")
    return c


def save_config(c):
    save_json(CONFIG_FILE, c)
    try:
        os.chmod(CONFIG_FILE, 0o600)
    except OSError:
        pass


def _security(args):
    try:
        r = subprocess.run(["security"] + args, capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired):
        return None, "", ""


def password_get(account, cfg):
    rc, out, _ = _security(["find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"])
    if rc == 0 and out.strip():
        return out.strip()
    return (cfg.get("passwords") or {}).get(account)


def password_set(account, pw, cfg):
    rc, _, _ = _security(["add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", account, "-w", pw])
    if rc == 0:
        return "keychain"
    cfg.setdefault("passwords", {})[account] = pw
    save_config(cfg)
    return "config"


def password_del(account, cfg):
    _security(["delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account])
    if (cfg.get("passwords") or {}).pop(account, None) is not None:
        save_config(cfg)


class LoginFailed(Exception):
    """Gmail refused the IMAP login; str(e) is the server's reason on one line."""


def add_account(email, app_password):
    """Test an app password over IMAP, then store it (Keychain, else config.json with mode 600) and add the
    account. -> "keychain" | "config". Raises ValueError for unusable input, LoginFailed if Gmail says no."""
    acct = (email or "").strip().lower()
    if "@" not in acct:
        raise ValueError("enter an email address")
    pw = (app_password or "").replace(" ", "").strip()
    if not pw:
        raise ValueError("paste the app password")
    cfg = load_config()
    import imaplib
    host = cfg["hosts"].get(acct, "imap.gmail.com")
    try:
        M = imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context(), timeout=30)
        M.login(acct, pw)
        M.logout()
    except Exception as e:
        raise LoginFailed(re.sub(r"\s+", " ", str(e)))
    where = password_set(acct, pw, cfg)
    if acct not in cfg["accounts"]:
        cfg["accounts"].append(acct)
    save_config(cfg)
    return where


def has_password(account):
    return bool(password_get(account, load_config()))


def remove_account(email):
    cfg = load_config()
    acct = (email or "").strip().lower()
    password_del(acct, cfg)
    cfg["accounts"] = [a for a in cfg["accounts"] if a != acct]
    save_config(cfg)
    return acct


SKIP_DOMAINS = ("linkedin.com", "indeed.com", "glassdoor", "simplify.jobs", "levels.fyi", "wellfound", "angel.co",
                "github.com", "piazza.com", "instructure.com", "medium.com", "substack", "ziprecruiter", "monster.com",
                "dice.com", "builtin.com", "hired.com", "ripplematch", "wayup.com", "jobright", "joinhandshake",
                "candidate.fyi", "devlog.to", "codedrill.com", "rentcafe", "calendar-notification",
                "venmo", "youtube", "facebookmail", "instagram", "twitter", "steampowered")

# Companies he applies to that also send him everyday mail (receipts, newsletters, game news). Their mail is
# read, but only a job event counts: an "Action required" about a subscription is not his to-do. One of them
# was skipped outright until 2026-11-17, which also dropped the confirmations its careers address sent.
CONSUMER_DOMAINS = ("uber.com", "doordash", "spotify", "netflix", "discord", "epicgames", "riotgames", "paypal.com")


PLATFORM_DOMAINS = {"hackerrank": "HackerRank", "codesignal": "CodeSignal", "codility": "Codility",
                    "criteriacorp": "Criteria", "ondemandassessment": "Criteria", "canditech": "Canditech",
                    "hirevue": "HireVue", "modernhire": "HireVue", "hvue": "HireVue", "karat": "Karat",
                    "coderpad": "CoderPad", "testgorilla": "TestGorilla", "pymetrics": "pymetrics",
                    "codingame": "CodinGame", "byteboard": "Byteboard", "glider.ai": "Glider", "harver": "Harver",
                    "woventeams": "Woven", "codeinterview": "CodeInterview", "hackerearth": "HackerEarth",
                    "coderbyte": "Coderbyte", "alooba": "Alooba", "vervoe": "Vervoe", "plum.io": "Plum",
                    "shl.com": "SHL"}


PLATFORM_WORDS = {"hackerrank": "HackerRank", "codesignal": "CodeSignal", "codility": "Codility",
                  "hirevue": "HireVue", "canditech": "Canditech", "karat": "Karat", "coderpad": "CoderPad",
                  "criteria assessment": "Criteria", "ccat": "Criteria", "pymetrics": "pymetrics",
                  "hackerearth": "HackerEarth", "testgorilla": "TestGorilla", "byteboard": "Byteboard"}


ATS_WORDS = ("workday", "greenhouse", "lever", "icims", "ashby", "smartrecruiters", "jobvite", "taleo", "gem",
             "oracle", "successfactors", "phenom", "eightfold", "rippling", "workable", "bamboohr", "breezy",
             "recruitee", "jazzhr", "ultipro", "avature", "paylocity", "brassring", "dover", "canditech",
             "hackerrank", "criteria", "hirevue", "modernhire", "codesignal", "codility", "karat")


REJECT_STRONG = ["not moving forward", "not be moving forward", "won't be moving forward", "will not be moving forward",
                 "not to move forward", "decided not to move forward", "not move forward with your",
                 "move forward with other", "moving forward with other", "pursue other candidates", "other candidates",
                 "another candidate", "not selected", "not been selected", "weren't selected", "were not selected",
                 "regret to inform", "we regret", "unable to move you forward", "unable to offer", "not able to offer",
                 "not be proceeding", "not proceed to next steps", "not to proceed", "position has been filled",
                 "no longer under consideration", "not a match", "not the right fit", "will not be progressing",
                 "not progressing", "unsuccessful", "not successful", "not chosen", "didn't work out",
                 "did not work out", "not be able to move forward", "closed the position", "filled the position",
                 "not selected for further", "no longer being considered", "decided not to proceed",
                 "role has been filled", "has been recently filled", "position was filled", "not to progress",
                 "no longer looking for candidates", "not a sufficient match", "was not a sufficient match",
                 "there was a sufficient match", "pursue other applicants", "other applicants who",
                 "other applicants whose", "not to move you forward", "decided to pursue other",
                 "pursuing candidates whose", "pursue candidates whose", "more closely match", "more closely matches",
                 "more closely align", "more closely aligns", "does not provide the location",
                 "not be considering you", "no longer considering you",
                 # Microsoft's: "Unfortunately, you haven't met the requirements for this position" (2026-11-17)
                 "haven't met the requirements", "have not met the requirements", "not met the minimum requirements",
                 "not meet the minimum requirements"]


REJECT_WEAK = ["unfortunately", "after careful consideration", "after careful review", "after carefully reviewing",
               "after careful evaluation", "after much consideration", "after thoughtful consideration",
               "difficult decision", "never easy news", "not what you wanted to hear", "wish you the best",
               "wish you continued success", "wish you success", "keep your resume on file",
               "keep your information on file", "future opportunities", "other positions that match",
               "encourage you to apply", "continue to visit our careers"]


OFFER_PHRASES = ["offer letter", "pleased to offer", "excited to offer", "delighted to offer", "extend an offer",
                 "extend you an offer", "offer of employment", "formal offer", "would like to offer you",
                 "thrilled to offer", "happy to offer you"]


# Matched as whole phrases (word boundaries at both ends), so "speak with you" is not found in "speak with
# your recruiter", and "Co-Op - On-site" in a role title is not an onsite interview.
INTERVIEW_PHRASES = ["interview invitation", "invitation to interview", "invite you to interview",
                     "invite you to an interview", "invited to interview", "schedule your interview",
                     "schedule an interview", "schedule a time", "schedule time", "schedule a call", "phone screen",
                     "phone interview", "video interview", "virtual interview", "technical interview",
                     "technical screen", "first round", "next round", "final round", "onsite interview",
                     "on-site interview", "virtual onsite", "superday", "super day", "your availability",
                     "calendly.com", "book a time", "pick a time", "meet with", "chat with you", "speak with you",
                     "talk with you", "love to connect", "set up a time", "recruiter screen", "coffee chat",
                     "hiring manager would like", "conversation with", "you are scheduled", "you're scheduled",
                     "interview confirmation", "interview is scheduled", "interview has been scheduled",
                     "screening questions", "pre-screen", "prescreen", "please reply with your answers",
                     "select a time"]

# An interview nobody is on the other end of is an assessment (the labeling guide: HireVue, one-way video,
# an AI interviewer). Checked before the interview phrases.
ONE_WAY_INTERVIEW = ["ai interview", "ai interviewer", "one-way video", "one way video", "one-way interview",
                     "on-demand interview", "on demand interview", "record your answers", "record your responses",
                     "recorded interview", "asynchronous interview", "video assessment", "pre-recorded"]


INTERVIEW_NOT = ("assessment", "feedback", "tips", "prep", "guide", "survey", "how to", "questions to ask",
                 "newsletter", "webinar", "recording")


OA_WORDS = ["assessment", "coding challenge", "coding test", "online test", "take-home", "take home",
            "technical challenge", "hackerrank", "codesignal", "codility", "hirevue", "coding exercise",
            "coding assignment", "aptitude test", "online evaluation", "pre-interview", "video response"]


OA_DONE = ["thanks for taking", "thank you for completing", "thanks for completing", "submission confirmation",
           "successfully submitted", "we've received your submission", "we have received your submission",
           "has been submitted", "you have completed", "you've completed", "completed the assessment",
           "assessment completed", "assessments completed", "received everything successfully",
           "test has been submitted", "sent your submission", "your submission has been", "finished the assessment",
           "taking the time to complete", "assessment completion", "your completed assessment",
           "received your completed", "providing your completed"]

# An assessment link that ran out. It closes the assessment it belongs to; it is not a new one.
OA_EXPIRED = re.compile(r"(?:request|invitation|invite|assessment|test|link|challenge)\b[^.\n]{0,60}\bhas expired"
                        r"|\bhas expired\b[^.\n]{0,40}\b(?:assessment|test|challenge)"
                        r"|\bexpired (?:assessment|test|invitation)")

# Mail about job hunting that is none of the events: a reminder to finish an application never sent, a check
# that the address is his, a survey, a job alert, an event, a cap on applications.
NOT_AN_EVENT = ["saved as a draft", "not quite finished", "is still incomplete", "incomplete job application",
                "incomplete application", "hasn't been submitted", "has not been submitted", "not been submitted yet",
                "finish your application", "complete your application", "complete your submission",
                "partial application", "verify your email", "email verification", "verify your identity",
                "confirm your email address", "verification code", "activate your account",
                "verify your candidate account", "verify your account", "account has been created",
                "account was created",
                "candidate experience", "take two minutes to tell us", "this survey", "a short survey",
                "reached the maximum number of applications", "job alert", "is a match!", "this job is a match",
                "jobs you may", "recommended jobs", "equal employment opportunity form", "eeo survey",
                "consent form", "we're hosting", "we are hosting", "register here", "code-a-thon", "hackathon"]

# What a subject says the mail is, when it is not an event whatever the body goes on to say: a reminder that
# links to the application (Amazon sends one with every application, finished or not), a new candidate login,
# a recruiting event. "Log into your candidate account" is in most Workday confirmations, so an account is
# only a notice when the subject says that is all it is.
NOT_A_JOB = ("rental application", "lease application", "apartment application", "credit card application",
             "card application", "loan application", "mortgage application")

NOT_AN_EVENT_SUBJECT = ["keep track of your application", "thanks for creating", "thank you for creating",
                        "creating account", "creating an account", "account created", "meet and greet", "lobby day",
                        "info session", "information session", "coffee chat"]


APPLIED_PHRASES = ["thank you for applying", "thanks for applying", "thank you for your application",
                   "thanks for your application", "application received", "we have received your application",
                   "we've received your application", "received your application", "application has been received",
                   "application has been submitted", "successfully submitted your application", "we've got it",
                   "application is underway", "confirm your application", "application confirmation",
                   "still reviewing applications", "thanks for completing your application",
                   "thank you for your interest in", "thanks for your interest in", "thanks again for your interest",
                   "for applying", "time to apply", "officially applied", "submitting your application",
                   "submitted your application", "received your submission", "received your resume",
                   "your application to", "your application for", "application is in", "expressing interest",
                   "expressing your interest", "business process: job application",
                   "excited to review your application", "application is still under consideration",
                   "submitted successfully"]


# Confirmations the phrase list cannot hold: a word between "your" and "application" ("we've received your
# Initech application", "your recent job application for"), a status note while the review goes on, and a
# thank-you that names the position applied for.
APPLIED_PATTERNS = re.compile(
    r"(?<!not )(?<!n't )(?<!yet )received your (?:[\w'\-]+ ){1,3}application"
    r"|\byour (?:recent |job |online )+application (?:for|to)\b"
    r"|\bstill (?:actively )?reviewing (?:all )?applications"
    r"|\b(?:application|candidacy) is still (?:very much )?under consideration"
    r"|\bapplication review has begun"
    r"|\breview(?:ing)? your application"
    r"|\beffort you put into your application"
    r"|\binterest in (?:the |our )?[^.!?\n]{2,80}? (?:position|role|internship|opening)\b")


APPLIED_WEAK = ("thank you for your interest in", "thanks for your interest in", "thanks again for your interest",
                "expressing interest", "expressing your interest", "your application to", "your application for")


# an application confirmation has to look like a job (not a credit card, lease or school application)
JOB_EVIDENCE = ("position", "role", "intern", " job", "career", "recruit", "hiring", "candida", "opening", "talent",
                "resume", " cv", "applying to", "apply to", "program")

# Applicant-tracking services. Mail they send for an employer is about a job, so a confirmation from one needs
# no job word ("Thank you so much for applying! Your application will be taken into careful consideration").
ATS_SENDER_DOMAINS = ("myworkday.com", "greenhouse-mail.io", "greenhouse.io", "lever.co", "icims.com",
                      "ashbyhq.com", "smartrecruiters.com", "jobvite.com", "taleo.net", "successfactors.com",
                      "successfactors.eu", "brassring.com", "avature.net", "eightfold.ai", "workablemail.com",
                      "phenompeople.com", "yello.co", "recruitee.com", "breezy.hr", "applytojob.com")


IMPORTANT_SUBJECT = ["action required", "action needed", "action requested", "urgent", "deadline", "due today",
                     "due tomorrow", "final reminder", "final notice", "past due", "overdue", "expires", "expiring",
                     "time sensitive", "time-sensitive", "immediate attention", "response required",
                     "response requested", "reply needed", "please confirm", "confirmation required", "rsvp",
                     "last day to", "reminder:", "important:"]


CODE_WORDS = ("login code", "verification code", "security code", "one-time", "one time code", "passcode", "otp")


JOB_WORDS = ("applicat", "applying", "applied", "candida", "position", "role", "interview", "recruit", "hiring",
             "internship", "job", "career", "opportunit", "talent", "assessment")


def job_context(text):
    return any(w in text for w in JOB_WORDS)


def platform_of(dom, from_name, subj, body=""):
    hay = dom + " " + from_name
    for k, v in PLATFORM_DOMAINS.items():
        if k in hay:
            return v
    for k, v in PLATFORM_WORDS.items():
        if k in subj:
            return v
    return ""


def platform_words(text):
    for k, v in PLATFORM_WORDS.items():
        if k in text:
            return v
    return ""


def _phrase_re(phrases):
    return re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(re.escape(p) for p in phrases))


_INTERVIEW_RE = _phrase_re(INTERVIEW_PHRASES)
_ONE_WAY_RE = _phrase_re(ONE_WAY_INTERVIEW)


def is_interview(subj, head):
    if "interview" in subj and not any(w in subj for w in INTERVIEW_NOT):
        return True
    return any(_INTERVIEW_RE.search(s) for s in _live_sentences(subj + "\n" + head))


CONDITIONAL = ("if ", "should ", "unless ", "whether ", "in case ", "when ", "once ")
# A sentence that opens with one of these is a condition however long it runs before the phrase: Microsoft's
# confirmation says "If you see the job moved to an inactive state, that means the position is either no
# longer open, you withdrew from consideration, or you were not selected for the role." ("When" opens real
# rejections too: "When we reviewed your application...", so it is not here.)
CONDITIONAL_SENTENCE = ("if ", "should ", "unless ", "in case ", "in the event ")


def _in_conditional_sentence(text, k):
    start = max(text.rfind(c, 0, k) for c in ".!?\n") + 1
    if k - start > 320:
        return False
    return text[start:k].lstrip(" \t|*->\u2022\ufeff").startswith(CONDITIONAL_SENTENCE)


def phrase_hits(phrases, text):
    """Count phrase occurrences that are not inside a conditional clause ("if you're not selected…"), near
    the phrase or opening its sentence."""
    n = 0
    for p in phrases:
        start = 0
        while True:
            k = text.find(p, start)
            if k < 0:
                break
            before = text[max(0, k - 40): k]
            if not any(c in before for c in CONDITIONAL) and not _in_conditional_sentence(text, k):
                n += 1
            start = k + len(p)
    return n


# A sentence about what may happen later rather than what is asked of him now: "If your resume passes the
# review, the next step will be a HackerRank assessment", "You will receive a separate email", "candidates who
# move forward". An application confirmation is full of these, and they are not invitations.
_FUTURE = re.compile(r"\b(?:if|once|unless|whether|should you|in case|may|might|candidates who|those who|"
                     r"applicants who|will receive|you'll receive|can expect|expect to|will be sent|will be notified|"
                     r"will be in touch|will reach out|would include|could include|will include|typically|"
                     r"after you|upon completion|when you)\b")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_BULLET = re.compile(r"^\s*(?:[*\-\u2022\u25cf]|\d{1,2}[.)])\s*")


def _live_sentences(text):
    """The sentences of `text` that ask or tell him something now: not conditional or future ones, and not
    the bullet lines under a conditional lead-in ("If you are selected, here is what to expect:")."""
    out, under_condition = [], False
    for sentence in _SENTENCE_SPLIT.split(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if _BULLET.match(sentence):
            if under_condition:
                continue
        else:
            under_condition = False
        if _FUTURE.search(sentence):
            under_condition = sentence.rstrip().endswith(":")
            continue
        out.append(sentence)
    return out


_OA_ASK = re.compile(r"\b(?:invite|invites|invited|invitation|complete|take|start|begin|link|within|deadline|expires?|"
                     r"please|click|next step|next stage|first step|submit)\b")


def is_assessment(text):
    """True when a live sentence (see _live_sentences) asks him to take an assessment."""
    for sentence in _live_sentences(text):
        if any(w in sentence for w in OA_WORDS) and _OA_ASK.search(sentence):
            return True
    return False


def _norm(text):
    text = (text or "").lower().replace("\u2019", "'").replace("\u2018", "'").replace("\xa0", " ")
    return re.sub(r"[ \t]{2,}", " ", text)          # "Thank  you for applying!"


_URL = re.compile(r"(?i)\bhttps?://([^/\s\]\)>\"'<|]+)[^\s\]\)>\"'<|]*")


def readable(body):
    """The body as the event rules read it: a link is the name of its site. A tracking link runs to hundreds
    of characters, and a few of them pushed the whole of Tesla's message past the part the rules read. The
    site stays ("calendly.com", "hackerrank.com"): it says something."""
    return _URL.sub(lambda m: m.group(1), body or "")


_REPLY = re.compile(r"^\s*(?:re|aw|sv)\s*:", re.I)


def is_reply(raw_subject):
    """Does a subject, as it arrived (before clean_subject), make the message a reply in a thread?"""
    return bool(_REPLY.match(raw_subject or ""))


# Where a reply's quoted history starts: Gmail's and Apple Mail's "On <date>, <name> wrote:", Outlook's
# "-----Original Message-----" or its "From: ... Sent: ..." block, or the rule Outlook draws above it.
_QUOTE_START = re.compile(r"(?im)^[ \t]*(?:On\s[^\n]{0,200}(?:\n[^\n]{0,120})?\bwrote:[ \t]*$"
                          r"|-{2,}[ \t]*Original Message[ \t]*-{2,}"
                          r"|_{8,}[ \t]*$"
                          r"|From:[ \t]+[^\n]+\n(?:[^\n]*\n){0,2}?[ \t]*(?:Sent|Date):[ \t])")


def strip_quoted(text):
    """A reply without the messages it quotes. The quote is the mail he answered: an interview invitation
    quoted under "Thanks, see you then" is not a new invitation, and its deadline is not a new deadline."""
    m = _QUOTE_START.search(text or "")
    if m and m.start() > 0:
        text = text[:m.start()]
    return "\n".join(l for l in (text or "").split("\n") if not l.lstrip().startswith(">")).strip()


def classify(hd, body):
    """-> (kind or None, platform). kind: applied, oa, oa_done, oa_expired, interview, rejection, offer or
    important; None for mail that is none of them.

    The order matters and is the point of the function: a rejection beats everything; an assessment that
    is done beats one that is open; an assessment with nobody on the other end (one-way video, an AI
    interviewer) is an assessment, not an interview. Invitations count only in sentences that ask him
    something now, so an application confirmation that describes the steps that may follow is still a
    confirmation."""
    subj = _norm(hd["subject"])
    text = readable(body)
    head = _norm(text[:900])
    lead = _norm(text[:3000])
    dom = hd["from_addr"].split("@")[-1]
    name = hd["from_name"].lower()
    if any(d in dom for d in SKIP_DOMAINS):
        return None, ""
    if any(w in subj for w in CODE_WORDS):
        return None, ""
    platform = platform_of(dom, name, subj)
    # A reply's subject is the thread's ("Re: Re: Interview Confirmation"), not what this message says: its
    # events are read from its own words, and the subject only tells that it is job mail.
    topic = subj
    reply = bool(hd.get("reply"))
    if reply:
        subj = ""
    both = subj + " \n " + head
    # His school's mail (a teaching-assessment memo, an "exclusive meeting" with a professor, an exam) is full of
    # job words without being about a job he applied to. From a .edu sender, only mail about his application or
    # candidacy is read for a job event; the rest can still be important mail.
    school = dom.endswith(".edu") and not _about_his_candidacy(topic + " \n " + head)
    # An application for a flat, a loan or a card is not a job application, whatever it says about a decision.
    if any(p in topic or p in head[:300] for p in NOT_A_JOB):
        return None, ""
    if OA_EXPIRED.search(subj) or OA_EXPIRED.search(head):
        return "oa_expired", platform or platform_words(both)
    if platform and any(k in dom or k in name for k in PLATFORM_DOMAINS):
        if phrase_hits(OA_DONE, both):
            return "oa_done", platform
        return "oa", platform
    if job_context(topic + " \n " + head) and not school:
        if phrase_hits(REJECT_STRONG, both) or _weak_rejection(head):
            return "rejection", ""
        if any(p in both for p in OFFER_PHRASES):
            return "offer", ""
        if any(p in topic for p in NOT_AN_EVENT) or any(p in topic for p in NOT_AN_EVENT_SUBJECT):
            return None, ""
        if _ONE_WAY_RE.search(both):
            return "oa", platform or platform_words(both)
        # An interview request beats a "thanks for completing the assessment" in the same mail: the
        # thank-you is how the invitation to the next round opens. A reply in an interview thread is an
        # interview when it offers or confirms a time ("let me know if any of these times will work: 9:00 -
        # 9:45 AM"); a reply that only says thanks is not a new interview.
        if is_interview(subj, head) or (reply and _offers_a_time(topic, head)):
            return "interview", ""
        if phrase_hits(OA_DONE, both) and any(w in both for w in OA_WORDS):
            return "oa_done", platform or platform_words(both)
        if any(w in subj for w in OA_WORDS) \
                and ("reminder" in subj or not _application_ack(subj, head) or is_assessment(lead)):
            return "oa", platform or platform_words(both)
        if is_assessment(subj + "\n" + lead):
            return "oa", platform or platform_words(both)
        # What the mail is about is said at the top. A survey or a job alert mentioned in the footer of an
        # application confirmation does not make the confirmation a survey.
        if any(p in head[:500] for p in NOT_AN_EVENT):
            return None, ""
        hits = [p for p in APPLIED_PHRASES if p in both]
        hits += [m.group(0) for m in APPLIED_PATTERNS.finditer(both)]
        ats = any(dom == d or dom.endswith("." + d) for d in ATS_SENDER_DOMAINS)
        if hits and (ats or any(w in both for w in JOB_EVIDENCE)) \
                and not (hd.get("unsub") and all(p in APPLIED_WEAK for p in hits)):
            return "applied", ""
    if not reply and not hd.get("unsub") and any(p in subj for p in IMPORTANT_SUBJECT) \
            and not any(d in dom for d in CONSUMER_DOMAINS):
        return "important", ""
    return None, ""


# A soft rejection names the decision; the goodbyes alone ("we wish you the best of luck in your job search",
# "be notified of future opportunities") close many confirmations as well (Workday's, for one employer, every time).
REJECT_DECISION = ("unfortunately", "after careful consideration", "after careful review", "after carefully reviewing",
                   "after careful evaluation", "after much consideration", "after thoughtful consideration",
                   "difficult decision", "never easy news", "not what you wanted to hear")


_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*[ap]\.?m\.?(?![a-z])")


def _offers_a_time(topic, head):
    """Is this, in a thread whose subject is an interview, a message that offers or confirms a time?"""
    return "interview" in topic and not any(w in topic for w in INTERVIEW_NOT) and bool(_CLOCK.search(head))


def _weak_rejection(head):
    """Two of the soft rejection phrases, one of them a decision, counted only in sentences that say something
    now. A confirmation's "If we don't have the right role for you, we'll keep your information on file for
    future opportunities" is what may happen, not what did."""
    live = "\n".join(_live_sentences(head))
    return phrase_hits(REJECT_WEAK, live) >= 2 and phrase_hits(REJECT_DECISION, live) >= 1


_CANDIDACY = ("your application", "your candidacy", "you applied", "you have applied", "you've applied",
              "applied for the", "applied to the", "for the position of", "as a candidate", "next round",
              "offer of employment")


def _about_his_candidacy(text):
    """Does the mail speak about an application or candidacy of his (not just about jobs, roles or teaching)?"""
    return any(p in text for p in list(APPLIED_PHRASES) + list(_CANDIDACY)) or phrase_hits(REJECT_STRONG, text) > 0 \
        or any(p in text for p in OFFER_PHRASES)


def _application_ack(subj, head):
    """Does this read as an application confirmation? Then an assessment named in it is one that may
    follow, unless a live sentence asks him to take it."""
    return any(p in subj or p in head[:400] for p in ("thank you for applying", "thanks for applying",
                                                       "thank you for your application", "application received",
                                                       "received your application", "for applying to"))


GENERIC_NAME_WORDS = {"sr", "jr", "senior", "coordinator", "manager", "specialist", "partner", "director", "head",
                      "video", "phone", "virtual", "zoom", "call",
                      "recruiting", "recruitment", "recruiter", "recruiters", "careers", "career", "talent",
                      "acquisition", "team", "hr", "people", "hiring", "jobs", "campus", "university", "notifications",
                      "notification", "noreply", "no-reply", "do-not-reply", "donotreply", "support", "info", "admin",
                      "via", "global", "north", "america", "americas", "early", "early-careers", "assessments",
                      "assessment", "event", "events", "applications", "application", "talentteam", "human",
                      "resources", "network", "community", "panel", "final", "onsite", "superday", "behavioral",
                      "round"}


CONNECTOR_WORDS = {"the", "of", "and", "&", "at", "for", "to", "in", "on", "a", "an"}


ROLE_WORDS = {"qr", "qs", "qd", "qst", "qrst", "software", "engineer", "engineers", "engineering", "intern", "interns",
              "internship", "internships",
              "summer", "quant", "quantitative", "coding", "assessment", "assessments", "data", "product", "program",
              "programme", "your", "my", "this", "please", "thank", "thanks", "hi", "hello", "dear", "online",
              "technical", "master", "master's", "masters", "bachelor", "bachelor's", "bachelors", "phd", "mba",
              "programmer",
              "interview", "application", "applications", "position", "role", "team", "candidate", "recruiting",
              "campus", "university", "machine", "learning", "analyst", "developer", "development", "research",
              "scientist", "we", "our", "us", "you", "it", "if", "next", "step", "steps", "update", "invitation",
              "invite", "reminder", "action", "required", "phd", "masters", "remote", "test", "challenge", "digital",
              "cloud", "ai", "ml", "sde", "swe", "risk", "technology", "welcome", "congratulations", "important",
              "hackerrank", "hirevue", "criteria", "canditech", "workday", "greenhouse", "pre-interview", "prescreen",
              "complete", "completing", "taking", "re", "fwd", "fw", "full-time", "full", "time", "part-time",
              "graduate", "students", "student", "job", "jobs", "beginner", "advanced", "event", "events",
              "coding", "quantitative", "associate", "analytics", "modeling", "system", "systems", "platform",
              "backend", "frontend", "infrastructure", "security", "mobile", "web", "embedded", "robotics", "2026",
              "2027", "2026-2027", "us", "usa", "uk", "york", "chicago", "san", "francisco", "seattle", "austin",
              "boston", "nyc", "ny", "ca", "tx", "il", "wa", "ma", "nc", "your", "you're", "we're", "thanks!"}


PLACE_WORDS = {"york", "chicago", "san", "francisco", "seattle", "austin", "boston", "nyc", "ny", "ca", "tx", "il",
               "wa", "ma", "nc", "us", "usa", "uk"}


def tidy_company(s):
    s = re.split(r"(?<=[a-z]{2})[.!?]\s", s)[0]       # "Initech. As part of..." is "Initech"; "N.W. Bank" stays
    # "Careers at Initech", "Talent Acquisition @ Initech": the team is not the name, the employer after it is
    s = re.sub(r"^(?:(?:university|campus|early|global|talent|people|human|recruiting|recruitment|careers?|jobs|hiring|"
               r"acquisition|resources|team|hr)\s+)+(?:at|@|from|with)\s+", "", s.strip(), flags=re.I)
    s = re.sub(r"^(?i:careers?|recruiting|recruitment|talent acquisition)\s+(?=[A-Z0-9])", "", s)   # "Careers Initech"
    s = re.sub(r"[^\w&'’.\- ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -–—|:,.!")
    s = re.sub(r"^(?:the)\s+", "", s, flags=re.I)
    s = re.sub(r"(?:'s|’s)$", "", s)
    words = []
    for w in s.split():
        lw = w.lower().strip("!.,")
        if words and (lw in ROLE_WORDS or lw in GENERIC_NAME_WORDS):
            break
        words.append(w)
    while words and words[-1].lower().strip("!.,") in (GENERIC_NAME_WORDS | CONNECTOR_WORDS):
        words.pop()
    out = " ".join(words).strip(" -–—|:,.!")
    out = re.sub(r"(?:'s|’s)$", "", out)               # "Amazon’s Assessment Team" is Amazon
    return out[:32]


# Words that make a display name a company or a team rather than a person ("Morgan Stanley Campus Recruiting").
_COMPANYISH = {"inc", "llc", "ltd", "corp", "corporation", "company", "co", "group", "capital", "trading", "partners",
               "technologies", "technology", "tech", "labs", "lab", "systems", "bank", "holdings", "financial",
               "securities", "management", "international", "solutions", "software", "insurance", "health",
               "motors", "energy", "consulting", "investments", "advisors", "markets", "foundation", "institute",
               "university", "college", "school", "academy", "studio", "studios", "games", "media", "network",
               "networks", "robotics", "analytics", "ai", "llp", "lp", "plc", "gmbh", "sa", "ag"}
_NAME_WORD = re.compile(r"^(?:[A-Z][a-z]+(?:['’\-][A-Za-z][a-z]+)?|[A-Z]\.?)$")   # "Jordan", "O'Neil", "Mary-Ann", "V"


def _person_name(raw, addr):
    """Is a sender's display name a person ("Jordan Lee", "Lee, Jordan", "V Tolliver EXT-Globex") rather
    than a company or a team? Recruiters write under their own names, and the name read as the employer filed
    one firm's interview under "Lee Jordan" and another's under "Rivera Sam". A name counts as a person when
    the mailbox is built from it (jordan.lee@, jlee@, riveras@) or it is written Last, First, and the
    domain is not that name (a company that signs as "Harbor Street" from harborstreet.example is a company)."""
    s = re.sub(r"\bEXT\b[-\s]*\S*|\([^)]*\)|\[[^\]]*\]", " ", raw or "")
    s = re.split(r"\s+(?:at|from|@|\||-|–|—|via)\s+", s.strip())[0]
    words = [w for w in re.split(r"[\s,]+", s) if w]
    if not 2 <= len(words) <= 4:
        return False
    if any(w.lower().strip(".") in _COMPANYISH or w.lower() in GENERIC_NAME_WORDS or w.lower() in ROLE_WORDS
           for w in words):
        return False
    if not all(_NAME_WORD.match(w) for w in words):
        return False
    toks = [re.sub(r"[^a-z]", "", w.lower()) for w in words]
    longs = [t for t in toks if len(t) >= 3]
    raw_local, _, dom = (addr or "").lower().partition("@")
    local = re.sub(r"[^a-z]", "", raw_local)
    root = re.sub(r"[^a-z]", "", ".".join(dom.split(".")[:-1]))
    if any(t in root for t in longs):
        return False                                   # "Harbor Street" <recruiting@harborstreet.example>
    if local == "".join(toks) and not re.search(r"[._\-]", raw_local):
        return False                                   # one name run together as the mailbox: a company account
    if "," in (raw or "") and len(words) in (2, 3):
        return True                                    # a directory's "Lee, Jordan"
    initials = {toks[0][:1] + toks[-1], toks[-1] + toks[0][:1], toks[-1][:1] + toks[0]}
    if any(t in local for t in longs) or any(i in local for i in initials if len(i) >= 4):
        return True
    # A recruiter's name over a shared mailbox or a hiring service's ("Jordan Lee" <initech+email+x@talent.icims...>,
    # <noreply@mail.hiring-service...>): a company does not write its name like a person's and mail from a
    # mailbox that is neither its name nor its own domain.
    return bool(_SHARED_LOCAL.match(raw_local)) or any(dom == d or dom.endswith("." + d)
                                                         for d in SERVICE_DOMAINS + ATS_SENDER_DOMAINS) \
        or any(k in dom for k in PLATFORM_DOMAINS)


_SHARED_LOCAL = re.compile(r"^(?:no-?reply|do-?not-?reply|donotreply|careers?|recruit\w*|jobs?|talent\w*|hr|"
                           r"notifications?|info|team|hiring|university\w*|campus\w*|apply|applications?|"
                           r"candidates?|mail|email|hello|contact|people)\d*(?:[+._\-].*)?$")


def _employer_in_name(raw):
    """The employer a person's display name carries, if it carries one: "V Tolliver EXT-Globex" -> "Globex",
    "Jordan Lee at Initech" -> "Initech", "Jordan Lee | Initech" -> "Initech"; else ""."""
    m = re.search(r"\bEXT[-\s]+([A-Z][\w&.\-]*)", raw or "") or \
        re.search(r"\s(?:at|from|@|\||–|—)\s+([A-Z][\w&'’.\-]*(?:\s+[A-Z][\w&'’.\-]*){0,2})\s*$", raw or "")
    return tidy_company(m.group(1)) if m else ""


# Words that are never a company: a requisition number, a mail-system word, one of the platform names.
_NOT_A_COMPANY = re.compile(r"^(?:[A-Z]{1,4}-?\d{4,}|R\d{4,}|\d+|oa|completed?|screening|subject|applied|update|"
                            r"artificial intelligence|supply chain|co-op|coop|internship program|early careers?|"
                            r"hiring team|next steps?|"
                            r"january|february|march|april|may|june|july|august|september|october|november|december|"
                            r"(?:f|h|j|l|o)-?1b?|opt|cpt|stem opt|green card|"
                            r"\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?(?:\s+[a-z]{1,4})?|noon|midnight|"
                            r"new|spring|summer|fall|autumn|winter)$", re.I)


def plausible_company(s, me=()):
    if not s or len(s) < 2:
        return False
    w = [x.lower().strip("!.,") for x in s.split()]
    if (w[0] in ROLE_WORDS and not (w[0] in PLACE_WORDS and len(w) > 1)) or w[0] in CONNECTOR_WORDS:
        return False  # ("Chicago Trading Company" is a company; "Chicago SWE" isn't)
    if all(x in ROLE_WORDS or x in GENERIC_NAME_WORDS or x in CONNECTOR_WORDS for x in w):
        return False
    if "@" in s or "http" in s.lower() or re.fullmatch(r"[\d\W]+", s) or _NOT_A_COMPANY.match(s.strip()):
        return False
    if _DOMAIN_IN_NAME.search(s) and " " in s.strip():
        return False                  # "recruitment initechcapital.com": an address written out, not a name
    parts = set(re.split(r"[\s\-.]+", s.lower()))
    if any(k in parts or (" " in k and k in s.lower()) for k in PLATFORM_NAMES):
        return False  # the platform that sent it, not the employer
    if me and w[0] in me:
        return False  # his own name ("Ada Lovelace - Data Scientist Intern", were he Ada)
    return True


# A word that can start a company name: a capital ("Acme"), a digit inside a name ("23andMe", "3M"), or a
# lower-case letter before a capital or a hyphen ("eBay", "x-Labs").
CAP = r"(?:[A-Z]|[0-9](?=[\w\-]*[A-Za-z])|[a-z](?=-?[A-Z]))[\w&'’.\-]*"


COMPANY_SUBJECT_PATTERNS = [
    r"(?:\bat|@)\s+(?:the\s+)?((?:[A-Z]|\d(?=[\w\-]*[A-Z]))[\w&'’.\-]*(?:\s+(?:" + CAP + r"|of|and|&)){0,3})"
    r"\s*[!.]?\s*$",
    r"\b[Yy]our\s+(" + CAP + r"(?:\s+" + CAP + r"){0,2})\s+(?:[Ss]kills?\s+[Aa]ssessment|[Aa]pplication|"
    r"[Cc]andidacy)\b",
    r"^(.+?)\s+invites? you",
    r"^(.+?)\s+invited you",
    r"[Rr]equest from\s+(.+?)\s+has expired",
    r"\|\s*(" + CAP + r"(?:\s+" + CAP + r"){0,3})\s*$",
    r"(?:[Aa]ssessment|[Cc]hallenge|[Tt]est) for\s+(?:the\s+)?(" + CAP + r"(?:\s+(?:" + CAP + r"|of|and|&)){0,3})\s*$",
    r"^(" + CAP + r"(?:\s+" + CAP + r"){0,2})\s+(?:[Ss]ubmission|[Ii]nteractive|[Ii]nvitation)",
    r"(?:[Aa]ssessment [Cc]ompleted|[Cc]ompleted)\s*:\s*(.+?)\s+[Aa]ssessment",
    r"[Tt]hanks? for taking the (?:\d{4}(?:-\d{4})? )?(?:US |U\.S\. )?(" + CAP + r"(?:\s+" + CAP + r"){0,2})\s+"
    r"(?:Quant\w*|Coding|Online|Technical|Software|Assessment)",
    r"[Nn]ext [Ss]teps?\s+(?:with|at|for)\s+([^:|–\-]+?)(?:\s*[:|–\-]|$)",
    r"[Uu]pdate from\s+(.+)$",
    r"[Tt]hank you from\s+(.+)$",
    r"^(" + CAP + r"(?:\s+" + CAP + r"){0,3})\s*[|:]",
    r"(?:[Aa]pplying (?:to|at)|[Aa]pplication (?:to|at|with)|[Ii]nterest in|[Jj]oining|[Pp]osition at|"
    r"[Rr]ole at|[Ii]ntern(?:ship)? at|[Ii]nvit(?:e|ation) to(?: take| complete)?|\bat|\bwith)\s+(?:the\s+|your\s+)?"
    r"(" + CAP + r"(?:\s+(?:" + CAP + r"|of|and|&)){0,3})",
    r"^(" + CAP + r"(?:\s+" + CAP + r"){0,2})\s+(?:[Aa]pplication|[Cc]oding|[Oo]nline|[Ee]vent|[Aa]ssessments?|"
    r"[Ii]nterview|[Cc]areers|[Rr]ecruiting|[Tt]alent)",
]


# Words in a company name are separated by spaces on one line ([ \t]), never by a line break: "Jordan Lee" on
# one line and "Sr. Recruiting Coordinator" on the next is a person.
_W = r"[ \t]+"
COMPANY_BODY_PATTERNS = [
    r"(?:interest in|interest with|applying to|applying for|application (?:to|with|at|for)|invited by|on behalf of|"
    r"joining|join|position (?:at|with|here at)|role (?:at|with|here at)|team at|here at|career with|careers at|"
    r"opportunity at|opportunities at|internship at|considering|submission to|submitted to|sent your submission to|"
    r"candidacy (?:at|with)|process with|(?i:programs? at|talent at|recruiting at)|from|for)" + _W +
    r"(?:a" + _W + r"(?:career|role|position)" + _W + r"(?:with|at)" + _W + r")?(?:the" + _W + r")?(" + CAP +
    r"(?:" + _W + r"(?:" + CAP + r"|of|and|&)){0,3})",
    r"\b(" + CAP + r"(?:" + _W + CAP + r"){0,2})'s" + _W + r"(?:[\w.\-]+" + _W + r"){0,3}"
    r"(?:assessment|challenge|test|interview|internship|team|program)",
    r"(?:^|[,.] ?)[ \t]*(" + CAP + r"(?:" + _W + CAP + r"){0,2})" + _W +
    r"(?:Talent (?:Team|Acquisition)|Recruiting(?: Team)?|Recruitment(?: Team)?|Campus Recruiting|"
    r"University (?:Recruiting|Programs|Talent)|Early Careers?(?: Team)?)",
    # "part 2 of your Initech application - a skills assessment hosted by SHL": last, as the weakest. (The one
    # before it reads a signature's team, "Initech Campus Recruiting": _TEAM_PATTERN.)
    r"\b[Yy]our" + _W + r"(" + CAP + r"(?:" + _W + CAP + r"){0,2})" + _W +
    r"(?:application|candidacy|skills?" + _W + r"assessment)\b",
]
_TEAM_PATTERN = 2


ADDRESS_LIKE = re.compile(r"\S@\S+\.\w")

# Platform and ATS names, as they appear in display names, subjects and domains. Never the employer.
PLATFORM_NAMES = ("hackerrank", "codesignal", "codility", "criteria", "criteriacorp", "canditech", "hirevue",
                  "modernhire", "karat", "coderpad", "testgorilla", "pymetrics", "codingame", "byteboard", "glider",
                  "harver", "hackerearth", "coderbyte", "alooba", "vervoe", "amplifyme", "speak_", "outpost",
                  "greenhouse", "workday", "myworkday", "icims", "ashby", "lever", "smartrecruiters", "jobvite",
                  "taleo", "workable", "workablemail", "successfactors", "avature", "eightfold", "phenom",
                  "oracle cloud", "hrsurveys", "qualtrics", "shl")

# Mail services and platforms whose domain says nothing about the employer.
SERVICE_DOMAINS = ("greenhouse-mail.io", "greenhouse.io", "hackerrankforwork.com", "hackerrank.com", "codesignal.com",
                   "criteriacorp.com", "ondemandassessment.com", "amplifyme.com", "glider.ai", "canditech.io",
                   "ashbyhq.com", "lever.co", "hire.lever.co", "icims.com", "smartrecruiters.com",
                   "workablemail.com", "myworkday.com", "workday.com", "oracle.com", "oraclecloud.com", "avature.net",
                   "successfactors.com", "eightfold.ai", "service-now.com", "servicenow.com", "jobvite.com",
                   "hirevue.com", "modernhire.com", "qualtrics.com", "feishu.cn", "speak.com", "outpost.co",
                   "sendgrid.net", "mailgun.org", "amazonses.com", "shl.com", "brassring.com")

# An employer whose mail comes from a domain or short name that is not its name.
DOMAIN_COMPANY = {"mlp.com": "Millennium Management", "gm.com": "General Motors", "sig.com":
                  "Susquehanna International Group", "fisglobal.com": "FIS", "spglobal.com": "S&P Global"}


# The words that make what comes before them the start of a job title rather than a company.
TITLE_WORDS = {"engineer", "engineering", "intern", "interns", "internship", "internships", "developer", "programmer",
               "analyst", "scientist", "researcher", "co-op", "coop", "trader"}


def _heads_a_title(candidate, text, start):
    """Is `candidate`, found at text[start:], the first words of a job title ("Performance" in "Performance
    Engineer Intern - Summer 2027")? Then it is not the employer."""
    words = re.findall(r"[\w&'’.\-]+", text[start:start + 160])
    if words and words[0].lower() == "the" and not candidate.lower().startswith("the "):
        words = words[1:]                              # tidy_company took "The" off ("The Initech")
    n = len(candidate.split())
    return len(words) > n and words[n].lower().strip(".,!") in TITLE_WORDS


# A display name with a domain in it ("recruitment initechcapital.com") is an address written out.
_DOMAIN_IN_NAME = re.compile(r"\b[\w\-]+\.(?:com|net|org|io|co|ai|us|jobs)\b", re.I)

# What "application for" or "applying for" is followed by is the role ("for the Data Engineer Intern
# position"); the employer comes after "to", "at" or "with".
_APPLIED_FOR = re.compile(r"\b(?:application|applying|apply|applied)\s+for\s+(?:the\s+)?$", re.I)


def _sender_keys(hd):
    """The names the sender's address gives the employer, as company keys: the domain's own name ("theinitech"
    from careers@theinitech.example) and a Workday or iCIMS tenant ("globexautomation@myworkday.com").
    A mail service's domain says nothing (SERVICE_DOMAINS), and neither does a mailbox provider's."""
    addr = hd.get("from_addr") or ""
    local, _, dom = addr.partition("@")
    keys = []
    if ("workday" in dom or "icims.com" in dom) and local:
        keys.append(re.sub(r"[^a-z0-9]", "", _tenant(local).lower()))
    if dom and not any(dom == d or dom.endswith("." + d) for d in SERVICE_DOMAINS):
        parts = dom.split(".")
        rt = parts[-2] if len(parts) >= 2 else dom
        if len(parts) >= 3 and parts[-2] in ("co", "com", "ac", "edu", "org"):
            rt = parts[-3]
        if rt not in ("gmail", "googlemail", "outlook", "hotmail", "yahoo", "icloud", "mail", "email", "careers",
                      "jobs", "notifications", "example"):
            keys.append(re.sub(r"[^a-z0-9]", "", rt))
    return [k for k in keys if len(k) >= 3]


def _agrees(candidate, keys):
    """Does a company read out of the words agree with the sender's own address ("The Initech" with
    theinitech.example, "Globex Automation" with the globexautomation tenant)?"""
    k = tracker.company_key(tracker.canonical_company(candidate))

    def part(short, long_):            # a whole end of the other name, not any few letters inside it
        return short == long_ or (len(short) >= 5 and (long_.startswith(short) or long_.endswith(short)))
    return bool(k) and any(part(k, s) or part(s, k) for s in keys)


def _greeted(body):
    """The first name the mail greets him by ("Hi Ada,", "Hello Ada Lovelace,"), lowercased, or ""."""
    m = re.search(r"^\W*(?i:hi|hello|dear|hey)\W+([A-Z][a-z]+)", body or "", re.M)
    return m.group(1).lower() if m else ""


def _tenant(local):
    """A Workday or iCIMS tenant name as an employer: "myinitechhr" -> "Initech", "acme" -> "ACME"."""
    c = re.split(r"[.+_]", local)[0]
    c = re.sub(r"^my(?=\w{3})", "", c)
    c = re.sub(r"(?<=\w{3})(?:hr|careers|jobs|talent|recruiting)$", "", c)
    return c.upper() if len(c) <= 4 else c.capitalize()


def _company_how(hd, body, platform=""):
    """(company, how) for one message. how: "name" (the sender's display name), "subject", "body",
    "workday" (the tenant in a Workday sender address), "domain" (the sender's domain: weak), "platform"
    (nothing better than the platform's own name: weak)."""
    import env
    me = tuple(t for t in [_greeted(body)] + list(env.name_tokens()) if t)
    # Some senders put the address in the display name. tidy_company drops the "@" and what is left reads
    # like a company ("recruitment initechcapital.com"), so it would win over the subject, the body and the
    # domain -- and then match nothing else that names the same company.
    raw_name = hd["from_name"] or ""
    person = not ADDRESS_LIKE.search(raw_name) and _person_name(raw_name, hd["from_addr"])
    # A name in lower case with no space ("initechwd", "initechwd Notifications", "donotreply.initech") is a
    # mailbox's name, not how the employer writes its own; so is one with a domain in it ("recruitment
    # initechcapital.com"), whose domain is kept as a weak hint (name_root).
    tidied = tidy_company(raw_name) if raw_name else ""
    mailbox = bool(re.fullmatch(r"[a-z0-9._+\-]+", raw_name.strip())) or bool(re.fullmatch(r"[a-z0-9._+\-]+", tidied))
    in_name = _DOMAIN_IN_NAME.search(raw_name)
    name_root = re.sub(r"[^a-z0-9]", "", in_name.group(0).lower().rsplit(".", 1)[0]) if in_name else ""
    name = "" if ADDRESS_LIKE.search(raw_name) or person or mailbox or in_name else tidied
    if person:
        carried = _employer_in_name(raw_name)
        if carried and plausible_company(carried, ()):
            return tracker.canonical_company(carried), "name"
    dom = hd["from_addr"].split("@")[-1]
    local = hd["from_addr"].split("@")[0]
    flat = re.sub(r"[\W_]+", "", raw_name.lower())  # "HRSS Do_Not_Reply_Automated" is a mailbox too
    if any(k in flat for k in ("noreply", "donotreply", "notification", "automated")):
        name = ""
    if name and plausible_company(name, me) and not any(k in name.lower() for k in ATS_WORDS):
        return tracker.canonical_company(name), "name"

    def all_from_subject():
        for pat in COMPANY_SUBJECT_PATTERNS:
            for m in re.finditer(pat, hd["subject"]):
                c = tidy_company(m.group(1))
                if plausible_company(c, me) and not _heads_a_title(c, hd["subject"], m.start(1)):
                    yield c

    head = (body or "")[:1500].replace("**", "")      # "We've sent your submission to **Initech**."
    # The signature often names the team ("Early Talent Programs at Initech", "Regards, Initech Campus
    # Recruiting Team") when nothing above it names the employer; it is read only after the top.
    tail = (body or "")[1500:][-800:].replace("**", "")

    def all_from_body():
        for text in (head, tail):
            for k, pat in enumerate(COMPANY_BODY_PATTERNS):
                for m in re.finditer(pat, text, re.M):
                    c = tidy_company(m.group(1))
                    if not plausible_company(c, me) or _heads_a_title(c, text, m.start(1)):
                        continue
                    if _APPLIED_FOR.search(text[max(0, m.start(1) - 40):m.start(1)]):
                        continue               # "your job application for AI-Agent Development Co-op": a role
                    if k == _TEAM_PATTERN and c.split()[0].lower() in GENERIC_NAME_WORDS:
                        continue               # "Global Enterprise Recruiting" signs a team, not the employer
                    yield c

    # platform mail (HackerRank, Criteria…) names the company in the body more reliably than in the subject
    order = ((("body", all_from_body), ("subject", all_from_subject)) if platform
             else (("subject", all_from_subject), ("body", all_from_body)))
    found = [(how, c) for how, fn in order for c in fn()]
    # The first name the words give, unless a later one is the sender's own: "interest in the Tech & Data
    # Program ... position here at The Initech", from theinitech.example, is The Initech's mail.
    keys = _sender_keys(hd) + ([name_root] if len(name_root) >= 3 else [])
    for how, c in found:
        if _agrees(c, keys):
            return tracker.canonical_company(c), how
    if found:
        return tracker.canonical_company(found[0][1]), found[0][0]
    if len(name_root) >= 3 and not any(k in name_root for k in PLATFORM_NAMES):
        return tracker.canonical_company(name_root.upper() if len(name_root) <= 4 else name_root.capitalize()), "domain"
    m = re.search(r"https?://([a-z0-9][a-z0-9\-]{1,40})\.hirevue(?:-app)?\.com", body or "", re.I)
    if m and m.group(1).lower() not in ("app", "www", "sus", "cdn", "assets", "help", "router", "static"):
        return tracker.canonical_company("-".join(p.capitalize() for p in m.group(1).split("-"))), "link"
    if "workday" in dom or "icims.com" in dom:        # "myinitechhr@myworkday.com", "acme+email+...@talent.icims.com"
        c = _tenant(local)
        if c and c.lower() not in ("noreply", "no", "donotreply", "workday", "do-not-reply"):
            return tracker.canonical_company(c), "workday"
    if name and plausible_company(name, me):
        return tracker.canonical_company(name), "name"
    for d, c in DOMAIN_COMPANY.items():
        if dom == d or dom.endswith("." + d):
            return c, "domain"
    parts = dom.split(".")
    root = parts[-2] if len(parts) >= 2 else dom
    if len(parts) >= 3 and parts[-2] in ("co", "com", "ac", "edu", "org"):
        root = parts[-3]
    guess = root.upper() if len(root) <= 4 else root.capitalize()
    if any(dom == d or dom.endswith("." + d) for d in SERVICE_DOMAINS):
        # Nothing names the employer: say which service sent it ("Greenhouse", not "Greenhouse-mail"), and
        # mark it weak so a second reading is asked for.
        return (platform or re.sub(r"[-_]?mail$", "", root).capitalize()), "platform"
    return tracker.canonical_company(guess), "domain"


def company_from(hd, body, platform=""):
    """The employer a message is from (see _company_how for where it is read)."""
    return _company_how(hd, body, platform)[0]


MONTH_PAT = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"


DATE_PATS = [
    ("dmy", re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+" + MONTH_PAT + r",?\s*(\d{4})?", re.I)),
    ("mdy", re.compile(r"\b" + MONTH_PAT + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})?", re.I)),
    ("iso", re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")),
    ("num", re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")),
]


# A clock time: "11:59 PM EST", "9:00 - 9:45 AM ET" (the start of a range takes the range's am/pm),
# "07:04:19 UTC", "00:04, 18 October 2026 (PDT)". Minutes or am/pm are required, so a bare "18" is a day.
TIME_PAT = re.compile(
    r"(?<![\d:])(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*(?:([ap])\.?m\.?\b)?"
    r"(?:\s*(?:-|–|to)\s*\d{1,2}(?::\d{2})?(?::\d{2})?\s*(?:([ap])\.?m\.?\b)?)?"
    r"(?:\s*\(?\s*([a-z]{1,4}|pacific|eastern|central|mountain)\b(?:\s+(?:daylight |standard )?time)?\)?)?",
    re.I)


# Words that put a date on what he has to do. "by" is the weakest and is tried last.
DUE_ANCHORS = [
    r"end login date/?time:?", r"deadline(?: is| to complete)?:?", r"must be completed (?:by|before)",
    r"should be completed (?:by|before)", r"to be completed (?:by|before)",
    r"completed? (?:it|them|this|the [\w ]{1,30}?)? ?(?:by|before|no later than)",
    r"submit(?:ted)? (?:it |them |this )?(?:by|before|no later than)", r"no later than",
    r"expires? in \d{1,3} (?:hours?|days?) at", r"(?:will )?expires? (?:on|at)",
    r"expiration(?: date)?:?", r"closes? (?:on|at)", r"due (?:on|by|date:?)", r"valid (?:until|through)",
    r"until the following time to (?:start|complete|take|begin) (?:your |the )?(?:assessment|test|challenge)?:?",
    r"until", r"available (?:until|through)", r"before", r"(?:you are|you're|you have been) scheduled for",
    r"scheduled for", r"\bby",
]
# A phrase may wrap onto the next line ("assessments expire\n in 24 hours"), so a space in these patterns
# matches any run of whitespace.
_ANCHORS = [re.compile(a.replace(" ", r"\s+")) for a in DUE_ANCHORS]


TZ_FIXED = {"utc": 0, "gmt": 0, "z": 0, "est": -5, "edt": -4, "cst": -6, "cdt": -5, "mst": -7, "mdt": -6,
            "pst": -8, "pdt": -7, "hst": -10, "akst": -9, "akdt": -8, "bst": 1, "cet": 1, "cest": 2, "ist": 5.5,
            "hkt": 8, "sgt": 8, "jst": 9, "kst": 9, "aest": 10, "aedt": 11}


TZ_ZONE = {"et": (-5, -4), "ct": (-6, -5), "mt": (-7, -6), "pt": (-8, -7),
           "eastern": (-5, -4), "central": (-6, -5), "mountain": (-7, -6), "pacific": (-8, -7)}

# "11:59 PM EST" written in October means Eastern time as it is on that day, which is EDT: senders write
# the standard-time name all year. Read as the zone, not as the fixed offset.
_STANDARD_NAMES = {"est": "et", "cst": "ct", "mst": "mt", "pst": "pt"}


WORD_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fourteen": 14, "fifteen": 15,
            "twenty": 20, "thirty": 30, "forty-eight": 48, "seventy-two": 72}


def _us_dst(d):
    return (3 < d.month < 11) or (d.month == 3 and d.day >= 14) or (d.month == 11 and d.day <= 1)


def _offset(naive, tz):
    """The UTC offset in hours that `tz` (as a mail writes it) has on that day, or None when unknown."""
    tz = (tz or "").lower()
    if tz in _STANDARD_NAMES and _us_dst(naive):
        tz = _STANDARD_NAMES[tz]
    if tz in TZ_FIXED:
        return TZ_FIXED[tz]
    if tz in TZ_ZONE:
        return TZ_ZONE[tz][1 if _us_dst(naive) else 0]
    return None


def _aware(naive, tz):
    """A wall-clock time in the mail's zone -> aware datetime. No zone (or one this does not know): his own
    clock, which is how the mail would be read on his Mac."""
    off = _offset(naive, tz)
    if off is None:
        return naive.astimezone()
    return naive.replace(tzinfo=dt.timezone(dt.timedelta(hours=off)))


def _to_local(naive, tz):
    return _aware(naive, tz).astimezone().replace(tzinfo=None)


def _parse_date_at(text, ref, within=45):
    """Find a date near the start of text -> (date, start, end) or (None, 0, 0)."""
    best = None
    for kind, pat in DATE_PATS:
        m = pat.search(text[:within + 30])
        if not m or m.start() > within:
            continue
        try:
            if kind == "dmy":
                day, mon, year = int(m.group(1)), MON3.index(m.group(2)[:3].capitalize()) + 1, m.group(3)
            elif kind == "mdy":
                mon, day, year = MON3.index(m.group(1)[:3].capitalize()) + 1, int(m.group(2)), m.group(3)
            elif kind == "iso":
                year, mon, day = m.group(1), int(m.group(2)), int(m.group(3))
            else:
                mon, day, year = int(m.group(1)), int(m.group(2)), m.group(3)
                if year and len(year) == 2:
                    year = "20" + year
            y = int(year) if year else ref.year
            d = dt.date(y, mon, day)
            if not year and d < ref - dt.timedelta(days=45):
                d = dt.date(y + 1, mon, day)
        except (ValueError, IndexError):
            continue
        if best is None or m.start() < best[1]:
            best = (d, m.start(), m.end())
    return best if best else (None, 0, 0)


def _time_in(text):
    """The first clock time in text -> (time, tz, start, end) or None."""
    for m in TIME_PAT.finditer(text):
        h, mi, ap, ap2, tz = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        if mi is None and not (ap or ap2):
            continue
        h, mi = int(h), int(mi or 0)
        ap = (ap or ap2 or "").lower()
        if ap == "p" and h < 12:
            h += 12
        if ap == "a" and h == 12:
            h = 0
        if h > 23 or mi > 59:
            continue
        tz = (tz or "").lower()
        if tz and tz not in TZ_FIXED and tz not in TZ_ZONE:
            tz = ""
        return dt.time(h, mi), tz, m.start(), m.end()
    return None


def _parse_time_at(text):
    """A clock time at the start of text (within a few characters) -> (time, tz) or (None, None)."""
    got = _time_in(text[:40])
    if not got or got[2] > 12:
        return None, None
    return got[0], got[1] or None


# Relative windows. The number may be a word or carry markdown stars ("within *5 days*").
_NUM = r"\*{0,2}(\d{1,3}|" + "|".join(sorted(WORD_NUM, key=len, reverse=True)) + r")\*{0,2}"
_UNIT = r"[- ]?(business days?|working days?|calendar days?|days?|hours?|hrs?|weeks?)\*{0,2}\b"
_RELATIVE = [re.compile(p.replace(" ", r"\s+")) for p in (
    r"within (?:the next |the |a period of )?" + _NUM + _UNIT,
    r"(?:expire|expires|expiring|close|closes|closing|due) in " + _NUM + _UNIT,
    r"(?:open|available|valid|active) for (?:the next )?" + _NUM + _UNIT,
    r"(?:you will have|you'll have|you have) " + _NUM + _UNIT + r" (?:to|in which to)\b",
    r"\b" + _NUM + _UNIT + r" (?:from|after|of) (?:receipt|receiving|the date|today|now|this email|the time|applying"
    r"|your application|application)",
    r"\b" + _NUM + _UNIT + r" (?:prior to|before) (?:your |the )?[\w ]{0,60}?(?:expir|deadline|clos)",
    r"no later than " + _NUM + _UNIT + r" from now",
)]
# A window counts only in a sentence about doing the thing, not one about hearing back or a reminder coming.
_REL_DOING = re.compile(r"complet|finish|submit|\btake\b|taken|\bstart|begin|expir|\bopen\b|valid|deadline|\bdue\b"
                        r"|window|timeline|access|available")
_REL_NOT = re.compile(r"if you don't receive|if you do not receive|you will receive|you'll receive|we will\b|we'll\b"
                      r"|hear back|hear from|get back to you|reach out|in touch|contact you|notify you|be notified"
                      r"|respond to you|results|\bif not\b|^if\b|once you (?:begin|start)|after you (?:begin|start)"
                      r"|once started|once you've started|time limit|timer")
# "within 24 hours of the HackerRank": a window counted from something other than this mail or the application.
_REL_OTHER_START = re.compile(r"^\s*of (?!receiv|this|the date|the time|applying|your application|application)")
_FROM_APPLICATION = re.compile(r"(?:of|from) (?:the (?:time|date) of )?(?:applying|your application|application)")
_NO_DEADLINE = re.compile(r"no (?:firm|hard|set|strict) deadline|there is no deadline|no deadline")


# Where a clause ends: a sentence stop, a bracket or semicolon, a blank line, or the next bullet. A single
# line break is not one: mail wraps sentences.
_CLAUSE_END = re.compile(r"[(;)]|[.!?](?:\s|$|(?=[a-z]))|\n\s*\n|\n\s*[*\-\u2022]\s")


def _sentence_at(text, i):
    """The clause of `text` that position i is in."""
    a = 0
    for m in _CLAUSE_END.finditer(text, 0, i):
        a = m.end()
    m = _CLAUSE_END.search(text, i)
    return text[a: m.start() + 1 if m else len(text)]


def _add_window(start, n, unit):
    """start + n units; business or working days skip Saturdays and Sundays."""
    unit = unit.lower()
    if unit.startswith(("business", "working")):
        d = start
        while n > 0:
            d += dt.timedelta(days=1)
            if d.weekday() < 5:
                n -= 1
        return d
    if unit.startswith(("hour", "hr")):
        return start + dt.timedelta(hours=n)
    if unit.startswith("week"):
        return start + dt.timedelta(days=7 * n)
    return start + dt.timedelta(days=n)


def _sent_at(msg_date, sent):
    """The mail's send time as an aware datetime: the full Date header when the caller has it, else noon on
    its day on his clock (an old caller that only knows the day)."""
    if sent:
        try:
            d = dt.datetime.fromisoformat(str(sent).replace("Z", "+00:00"))
            return d if d.tzinfo else d.astimezone()
        except ValueError:
            pass
    try:
        day = to_date(msg_date)
    except (ValueError, TypeError):
        day = dt.date.today()
    return dt.datetime.combine(day, dt.time(12, 0)).astimezone()


def read_due(text, msg_date, sent=None):
    """The deadline one job mail sets -> {"due", "text", "from", "window"}.

    due     his local time, "YYYY-MM-DD HH:MM", or "YYYY-MM-DD" for a day with no time; "" when the mail
            states none
    text    the words it came from
    from    "mail" or "application": what a relative window ("within 7 days of applying") counts from. The
            inbox recounts one counted from the application once it knows when that was
            (inbox.resolve_windows); here it counts from this mail.
    window  (n, unit) for a relative deadline, else None

    The rules (his, 2026-10-19). Never the send time. A relative window counts from when the mail was sent,
    to the minute, in the zone the mail names. When a mail gives several, the earliest one wins: the link
    may stay open until the 29th, but "complete it within 7 days" is the deadline he has to meet.
    """
    sent_at = _sent_at(msg_date, sent)
    has_clock = bool(sent)
    ref = sent_at.astimezone().date()
    low = _norm(text)
    found = []                                     # (aware datetime, due string, raw text, from, window)

    for rx in _RELATIVE:
        for m in rx.finditer(low):
            sentence = _sentence_at(low, m.start())
            if not _REL_DOING.search(sentence) or _REL_NOT.search(sentence.strip()):
                continue
            if not re.search(r"\b(?:from|of|after|prior|before)\b", m.group(0)) \
                    and _REL_OTHER_START.match(low[m.end(): m.end() + 30]):
                continue
            n = WORD_NUM.get(m.group(1).replace("*", ""), None)
            n = int(m.group(1)) if n is None else n
            unit = m.group(2).replace("*", "")
            after = low[m.start(): m.end() + 45]
            frm = "application" if _FROM_APPLICATION.search(after) else "mail"
            at = _add_window(sent_at, n, unit)
            due = at.astimezone().strftime("%Y-%m-%d %H:%M") if has_clock else at.astimezone().date().isoformat()
            found.append((at, due, m.group(0), frm, (n, unit)))
    if _NO_DEADLINE.search(low):
        found = []                                 # "we recommend within 7 days, although there is no firm deadline"

    for rx in _ANCHORS:
        for am in rx.finditer(low):
            line_start = low.rfind("\n", 0, am.start()) + 1
            if re.match(r"\s*(?:sent|date|from|to|subject)\s*:", low[line_start:am.start() + 1]):
                continue                           # a forwarded header's date is when it was sent
            window = low[am.end(): am.end() + 160].lstrip(" :*\n-")
            offset = len(low[am.end(): am.end() + 160]) - len(window)
            if window.startswith(("the ", "your ")):
                window = window.split(" ", 1)[1]
            d, ds, de = _parse_date_at(window, ref)
            if d is None:
                continue
            after = _time_in(window[de: de + 45])
            if after and after[2] <= 12:
                t, tz = after[0], after[1]
            else:
                before = _time_in(window[max(0, ds - 30): ds])
                t, tz = (before[0], before[1]) if before else (None, "")
                if before and not tz:
                    m = re.match(r"\s*\(?([a-z]{2,4})\)?", window[de: de + 12])
                    tz = m.group(1) if m and (m.group(1) in TZ_FIXED or m.group(1) in TZ_ZONE) else ""
            raw = text[am.start(): am.end() + offset + de + 30].split("\n")[0].strip()
            if t is None:
                at = dt.datetime.combine(d, dt.time(23, 59)).astimezone()
                found.append((at, d.isoformat(), raw, "mail", None))
            else:
                at = _aware(dt.datetime.combine(d, t), tz)
                found.append((at, at.astimezone().strftime("%Y-%m-%d %H:%M"), raw, "mail", None))

    # Never the send time, and nothing in the past: a date at or before the moment the mail was sent is
    # about something else (when he applied, a forwarded header).
    floor = sent_at + dt.timedelta(minutes=2) if has_clock else dt.datetime.combine(ref, dt.time(0, 0)).astimezone()
    found = sorted((f for f in found if f[0] > floor), key=lambda f: f[0])
    if not found:
        return {"due": "", "text": "", "from": "mail", "window": None}
    at, due, raw, frm, window = found[0]
    if window is not None:
        # "will expire in 7 days at 11:00pm PT on Thursday, October 01": the date is the same deadline said
        # exactly, so it beats the rounder window it explains.
        exact = [f for f in found if f[4] is None and abs((f[0] - at).total_seconds()) <= 36 * 3600]
        if exact:
            at, due, raw, frm, window = exact[0]
    return {"due": due, "text": raw, "from": frm, "window": window}


def extract_due(text, msg_date, sent=None):
    """-> (local 'YYYY-MM-DD HH:MM' / 'YYYY-MM-DD' or '', raw text or ''). See read_due."""
    got = read_due(text, msg_date, sent)
    return got["due"], got["text"]


def extract_minutes(text):
    low = text.lower()
    pats = [r"duration:\s*(\d{1,3})\s*min", r"(\d)\s*hours?\s*(?:and\s*)?(\d{1,2})\s*min",
            r"(\d{1,3})\s*min(?:ute)?s?\s+(?:in total|total)", r"(?:approximately|about|roughly|around|takes?|up to)\s+(\d{1,3})\s*min",
            r"(\d{1,3})[- ]min(?:ute)?s?\s+(?:timed|coding|assessment|test|challenge)", r"(\d{1,3})\s*minutes?\b"]
    for p in pats:
        m = re.search(p, low)
        if not m:
            continue
        if m.re.pattern.startswith(r"(\d)\s*hours?"):
            n = int(m.group(1)) * 60 + int(m.group(2))
        else:
            n = int(m.group(1))
        if 5 <= n <= 600:
            return n
    m = re.search(r"(?:approximately|about|roughly|up to|takes?)\s+(\d)\s*hours?", low)
    if m:
        return int(m.group(1)) * 60
    return None


GMAIL_TERMS = ["interview", "assessment", "hackerrank", "codesignal", "codility", "hirevue", '"coding challenge"',
               '"online test"', '"take-home"', "unfortunately", '"moving forward"', '"other candidates"',
               '"not selected"', "regret", '"offer letter"', '"next steps"', '"next step"', '"action required"',
               "deadline", '"phone screen"', "recruiter", "recruiting", '"your application"',
               '"thank you for applying"', "expires", "candidacy", "interest", "application", "applying", "applied",
               "submission"]

# Retrieval for events. A calendar invitation is matched by its attachment rather than by wording, which
# costs nothing in false positives: filename:ics finds real invites and little else. Announcements that
# only describe an event in prose are a separate problem — the classifier has no rule for them yet, so
# fetching them would just mean reading more mail to discard it.
EVENT_TERMS = ["filename:ics"]

# Mail from an applicant-tracking or assessment service is read whatever its wording: a rejection that only says
# the position "does not provide the location you shared", or an assessment's "Test Recovery Link", uses none of
# the words above.
SENDER_TERMS = ["from:" + d for d in ("myworkday.com", "icims.com", "greenhouse-mail.io", "ashbyhq.com", "lever.co",
                                      "smartrecruiters.com", "hackerrankforwork.com", "codesignal.com", "canditech.io",
                                      "shl.com", "hirevue.com", "modernhire.com")]


def imap_quote(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def decode_hdr(raw):
    from email.header import decode_header, make_header
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw)))
    except Exception:
        return str(raw)


def clean_subject(s):
    s = re.sub(r"\s+", " ", s or "").strip()
    s = re.sub(r"^(?:(?:re|fwd?|fw|aw)\s*:\s*)+", "", s, flags=re.I)
    return s


def msg_sent(raw):
    """The Date header as an ISO time with its offset ("2026-09-25T16:00:54+00:00"), or "" when it cannot be
    read. Relative deadlines ("within 72 hours") count from this, to the minute."""
    from email.utils import parsedate_to_datetime
    try:
        d = parsedate_to_datetime(raw)
    except Exception:
        return ""
    if d is None:
        return ""
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.isoformat()


def msg_date(raw):
    from email.utils import parsedate_to_datetime
    try:
        d = parsedate_to_datetime(raw)
        if d.tzinfo is not None:
            d = d.astimezone().replace(tzinfo=None)
        return d.date().isoformat()
    except Exception:
        return today_str()


def html_to_text(h):
    """The text of an HTML part as a mail client shows it. A line break in the HTML source is only where the
    sender's tool wrapped the source: it is a space, as in a browser, and only the end of a block (br, p, div,
    a table row, a list item, a heading) starts a new line. Keeping the source breaks cut sentences in two, and
    "...providing further instructions to complete the coding" / "assessment." read as an invitation on its
    own: every General Motors application confirmation was filed as an assessment."""
    h = re.sub(r"(?is)<(style|script|head)\b.*?</\1\s*>", " ", h)
    h = re.sub(r"(?s)<!--.*?-->", " ", h)
    h = re.sub(r"\s+", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h[1-6]>|</table>|</ul>|</ol>", "\n", h)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    return htmlmod.unescape(h)


# A line the sender's mail program wrapped: it does not end a sentence, and the next line goes on in lower case.
_SOFT_WRAP = re.compile(r"(?<![.!?:;])[ \t]*\n[ \t]*(?=[a-z])")


def tidy_text(text):
    """Whitespace the way the rules read it: runs of spaces collapsed, wrapped lines joined back into their
    sentence (see html_to_text for why a sentence must stay whole), blank lines dropped. body_text ends with
    this, and mail_eval reads its corpus through it."""
    text = re.sub(r"[ \t\r\f\v]+", " ", text or "")
    text = _SOFT_WRAP.sub(" ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def body_text(msg):
    plain = html = None
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        ct = part.get_content_type()
        if ct not in ("text/plain", "text/html"):
            continue
        try:
            payload = part.get_payload(decode=True)
        except Exception:
            payload = None
        if not payload:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            text = payload.decode(charset, "replace")
        except LookupError:
            text = payload.decode("utf-8", "replace")
        if ct == "text/plain" and plain is None:
            plain = text
        elif ct == "text/html" and html is None:
            html = text
    text = plain if plain and plain.strip() else (html_to_text(html) if html else "")
    return tidy_text(text)


def calendar_text(msg):
    """The text/calendar part of a message, or "". Invitations arrive as text/calendar, as application/ics,
    or as an attachment named *.ics depending on who sent them, so all three are accepted."""
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        ct = part.get_content_type()
        name = (part.get_filename() or "").lower()
        if ct not in ("text/calendar", "application/ics") and not name.endswith(".ics"):
            continue
        try:
            payload = part.get_payload(decode=True)
        except Exception:
            payload = None
        if not payload:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            return payload.decode(charset, "replace")
        except LookupError:
            return payload.decode("utf-8", "replace")
    return ""


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def imap_search(M, days, since=None):
    when = ("after:%s" % since.replace("-", "/")) if since else ("newer_than:%dd" % days)
    q = "%s (%s)" % (when, " OR ".join(GMAIL_TERMS + EVENT_TERMS + SENDER_TERMS))
    try:
        typ, data = M.uid("SEARCH", "X-GM-RAW", imap_quote(q))
        if typ == "OK" and data and data[0] is not None:
            return data[0].split()
    except Exception:
        pass
    start = to_date(since) if since else (dt.date.today() - dt.timedelta(days=days))
    typ, data = M.uid("SEARCH", "SINCE", "%d-%s-%d" % (start.day, MON3[start.month - 1], start.year))
    if typ != "OK" or not data or not data[0]:
        return []
    return data[0].split()


def fetch_headers(M, uids):
    import email
    from email.utils import parseaddr
    out = []
    for chunk in _chunks(uids, 100):
        typ, data = M.uid("FETCH", b",".join(chunk),
                          "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID LIST-UNSUBSCRIBE)])")
        if typ != "OK":
            continue
        for part in data:
            if not isinstance(part, tuple) or len(part) < 2:
                continue
            m = re.search(rb"UID (\d+)", part[0])
            if not m:
                continue
            msg = email.message_from_bytes(part[1])
            name, addr = parseaddr(decode_hdr(msg.get("From", "")))
            raw_subject = decode_hdr(msg.get("Subject", ""))
            out.append({"uid": m.group(1), "subject": clean_subject(raw_subject), "reply": is_reply(raw_subject),
                        "from_name": name.strip(), "from_addr": addr.lower(), "date": msg_date(msg.get("Date")),
                        "sent": msg_sent(msg.get("Date")),
                        "msgid": (msg.get("Message-ID") or "").strip(), "unsub": bool(msg.get("List-Unsubscribe"))})
    return out


# How much of a message a scan reads, and how much of a long job email it reads when that much said nothing
# about work authorization (read_work_auth_of). Counted in bytes of the raw message, headers included.
BODY_WINDOW = 24000
LONG_WINDOW = 100000


def fetch_bodies(M, uids, progress=None, window=BODY_WINDOW):
    """-> {uid: {"text", "ics", "cut"}}; cut is True for a message longer than the window. The window is
    24 KB rather than 12: a calendar part sits after the text parts in a multipart message, so a smaller
    read often cuts it off."""
    import email
    out = {}
    for n, chunk in enumerate(_chunks(uids, 25)):
        if progress and n and n % 8 == 0:
            progress(n * 25, len(uids))
        typ, data = M.uid("FETCH", b",".join(chunk), "(BODY.PEEK[]<0.%d>)" % window)
        if typ != "OK":
            continue
        for part in data:
            if not isinstance(part, tuple) or len(part) < 2:
                continue
            m = re.search(rb"UID (\d+)", part[0])
            if not m:
                continue
            cut = len(part[1]) >= window
            try:
                msg = email.message_from_bytes(part[1])
                out[m.group(1)] = {"text": body_text(msg), "ics": calendar_text(msg), "cut": cut}
            except Exception:
                out[m.group(1)] = {"text": "", "ics": "", "cut": cut}
    return out


def first_event(ics):
    """The first usable, uncancelled event in a calendar part, or None. A cancellation is not an event to
    put on the schedule, and a reply (METHOD:REPLY) is somebody answering yours."""
    for e in icsparse.parse(ics):
        if e["start"] and not e["cancelled"] and e.get("method") != "REPLY":
            return e
    return None


def read_work_auth(kind, subject, body):
    """What one job email says about work authorization -> {"kind", "text"} or None.

    A rejection is read for a reason given ("we are unable to sponsor"). Any other job mail is read the
    strict way a posting is, because some confirmations paste the whole posting under the thank-you and
    its sponsorship line with it; the tracker holds that against a later rejection that names no reason.
    """
    text = (subject or "") + "\n" + (body or "")
    return workauth.reason(text) if kind == "rejection" else workauth.restriction(text)


def read_work_auth_of(M, messages):
    """read_work_auth for several fetched job emails, reading the long ones further.

    messages  [(id, kind, subject, uid, part)]: part is the message's entry from fetch_bodies; id is
              whatever the caller knows the message by
    -> {id: {"kind", "text"} or None}

    Each is read as far as the scan's window went. One that was cut off there, is not a rejection and
    has said nothing so far is fetched again up to LONG_WINDOW and read once more: a confirmation that
    pastes the whole posting runs to tens of kilobytes, and the sponsorship paragraph is near the
    posting's end. A rejection gives its reason at the top, so it is never fetched twice. A message
    whose longer read could not be fetched is left out of the answer: nothing can be said about it yet.
    """
    out, longer = {}, []
    for ident, kind, subject, uid, part in messages:
        found = read_work_auth(kind, subject, part.get("text", ""))
        if found is None and kind != "rejection" and part.get("cut"):
            longer.append((ident, kind, subject, uid))
        else:
            out[ident] = found
    if longer:
        try:
            more = fetch_bodies(M, [uid for _, _, _, uid in longer], window=LONG_WINDOW)
        except Exception:               # imaplib, ssl, socket: these wait for the next scan
            more = {}
        for ident, kind, subject, uid in longer:
            if uid in more:
                out[ident] = read_work_auth(kind, subject, more[uid].get("text", ""))
    return out


_READ_IT = object()                     # make_item's auth, when the caller has not read the message for it


def make_item(acct, hd, body, kind, platform, event=None, auth=_READ_IT):
    """event is a parsed invitation (icsparse) when the message carried one. For kind "event" it is the
    item; for a job kind its start replaces the date extract_due guessed out of the prose, because an
    invitation states the time rather than implying it. auth is what the message says about work
    authorization when the caller has read it already (the scan reads a long message further than
    `body` goes); left out, `body` is read for it."""
    company = (event.get("organizer") or "") if kind == "event" else company_from(hd, body, platform)
    due, due_text, due_from, due_window = "", "", "mail", None
    mins = None
    if kind == "event":
        due = event["start"]
    elif kind in ("oa", "interview", "important"):
        got = read_due(hd["subject"] + "\n" + body, hd["date"], hd.get("sent"))
        due, due_text, due_from, due_window = got["due"], got["text"], got["from"], got["window"]
        mins = extract_minutes(body) if kind == "oa" else None
        if event and event.get("start"):
            due, due_text, due_from, due_window = event["start"], "", "mail", None
    if due and due[:10] < hd["date"]:
        due, due_text = "", ""
    parts = []
    if kind == "event":
        if event.get("location"):
            parts.append(clip(event["location"], 48))
        if event.get("all_day"):
            parts.append("all day")
    if mins:
        parts.append(fmt_minutes(mins))
    if due and kind != "event":
        parts.append("closes " + fmt_when(due))
    elif due and kind == "event":
        parts.append(fmt_when(due))
    elif due_text:
        parts.append(clip(due_text, 40))
    elif kind == "oa":
        parts.append("no deadline found")
    if kind not in tracker.EVENT_KINDS:
        auth = None
    elif auth is _READ_IT:
        auth = read_work_auth(kind, hd["subject"], body)
    if auth and kind == "rejection":
        parts.append("gives the reason: " + workauth.KIND_LABEL.get(auth["kind"], auth["kind"]))
    msgid = hd["msgid"].strip("<>")
    link = ""
    if msgid:
        link = "https://mail.google.com/mail/?authuser=%s#search/rfc822msgid:%s" % (acct, urllib.parse.quote(msgid, safe=""))
    item = {"id": new_id(), "key": acct + ":" + (msgid or hd["uid"].decode()), "account": acct, "date": hd["date"],
            "sent": hd.get("sent") or "", "company": company, "kind": kind, "platform": platform,
            "title": clip((event.get("summary") or hd["subject"]) if kind == "event" else hd["subject"], 110),
            "role": tracker.extract_role(hd["subject"], body, company) if kind in tracker.EVENT_KINDS else "",
            "detail": " · ".join(parts), "due": due, "due_text": due_text, "mins": mins,
            "status": "done" if kind == "oa_done" else "open", "link": link}
    if due_window and due_from == "application":
        # "within 7 days from the time of application": counted from this mail for now; the inbox recounts
        # it from the application once it sees the other mail (inbox.resolve_windows).
        item["due_from"], item["due_window"] = due_from, list(due_window)
    raw_name = hd.get("from_name") or ""
    if kind in tracker.EVENT_KINDS and raw_name and not ADDRESS_LIKE.search(raw_name) \
            and _person_name(raw_name, hd["from_addr"]):
        # The name older rules took for the employer; a re-read takes the application filed under it apart
        # (scan_all, tracker.reread).
        item["sender_person"] = tidy_company(raw_name)
    if kind in tracker.EVENT_KINDS:
        # Always set, even when empty: "read, and it says nothing" is not "never read" (see reread_work_auth).
        item["work_auth"] = auth["text"] if auth else ""
        item["work_auth_kind"] = auth["kind"] if auth else ""
    return item


def read_one(acct, hd, body, event=None, auth=_READ_IT, ai=None):
    """What a scan makes of one fetched message: its inbox item, or None for mail that is neither job mail
    nor an invitation. The rules decide; `ai` (a mailai.Reader, when there is a key) is asked only about
    the mail the rules find ambiguous, and only fields it can quote the mail for change. mail_eval.py
    measures exactly this function."""
    if hd.get("reply"):
        body = strip_quoted(body)
    kind, platform = classify(hd, body)
    if not kind and event is not None:
        kind, platform = "event", ""
    item = make_item(acct, hd, body, kind, platform, event, auth) if kind else None
    if ai is not None:
        item = ai.review(acct, hd, body, item, make=lambda k, p: make_item(acct, hd, body, k, p, event, auth))
    return item


def kind_signals(hd, body):
    """Every event the mail's words point at, whatever classify chose -> set of kinds. Two or more (beside
    "applied", which nearly every job mail mentions) is a conflict worth a second reading."""
    text = readable(body)
    subj, head, lead = _norm(hd["subject"]), _norm(text[:900]), _norm(text[:3000])
    if hd.get("reply"):
        subj = ""
    both = subj + " \n " + head
    out = set()
    if phrase_hits(REJECT_STRONG, both) or _weak_rejection(head):
        out.add("rejection")
    if any(p in both for p in OFFER_PHRASES):
        out.add("offer")
    if is_interview(subj, head) and not _ONE_WAY_RE.search(both):
        out.add("interview")
    if phrase_hits(OA_DONE, both) and any(w in both for w in OA_WORDS):
        out.add("oa_done")
    if any(w in subj for w in OA_WORDS) or is_assessment(subj + "\n" + lead) or _ONE_WAY_RE.search(both):
        out.add("oa")
    if any(p in both for p in APPLIED_PHRASES) or APPLIED_PATTERNS.search(both):
        out.add("applied")
    return out


def ambiguity(hd, body, item):
    """Why a second reading (mailai.py) is worth asking for one message -> list of reasons, empty when the
    rules' reading stands. Only job mail ever qualifies."""
    subj, head = _norm(hd["subject"]), _norm(readable(body)[:900])
    both = subj + " \n " + head
    dom = hd["from_addr"].split("@")[-1]
    if any(d in dom for d in SKIP_DOMAINS) or any(w in subj for w in CODE_WORDS):
        return []
    if any(p in subj for p in NOT_AN_EVENT_SUBJECT):
        return []
    if hd.get("reply") and item is None and len((body or "").split()) < 60:
        return []                     # "Great, thank you!" under "Re: Interview Confirmation": nothing new
    if item is None and not job_context(both):
        return []                      # mail the rules found an event in is job mail, whatever its words
    if any(p in subj or p in head[:500] for p in NOT_AN_EVENT):
        return []
    why = []
    signals = kind_signals(hd, body) - {"applied"}
    if item is None:
        if signals or not hd.get("unsub"):
            why.append("no event")
        return why
    if item["kind"] not in tracker.EVENT_KINDS and item["kind"] != "oa_expired":
        return why
    if len(signals) >= 2 or (signals and item["kind"] not in signals and item["kind"] != "applied"):
        why.append("conflict")
    if item["kind"] == "oa" and not item.get("due"):
        why.append("no deadline")
    if _company_how(hd, body, item.get("platform") or "")[1] in ("domain", "platform"):
        why.append("weak company")
    return why


def msg_key(acct, hd):
    return acct + ":" + (hd["msgid"].strip("<>") or hd["uid"].decode())


# Mail read before the scan looked for a work-authorization line is read again, this many at a scan.
REREAD_LIMIT = 600

# The version of the reading rules (what an email is, its deadline, employer and role). Records read under
# an older version get one more read of the account's mail from history_since, and tracker.reread gives
# them the new reading without undoing anything done by hand. Bump it with a rule change that should reach
# mail already read, not only new mail.
RULES_VERSION = "2026-11-17.1"


def reread_work_auth(M, acct, heads, wanted, days):
    """Read again job mail the tracker already holds, for what it says about work authorization.

    A body is never kept, so the only way to ask an old message a new question is to fetch it again.
    This happens once per message: whatever is found, or that nothing was, is recorded on its event.

    wanted   {message key: (kind, date)}, from tracker.work_auth_unread
    heads    the headers this scan already fetched; a wanted message among them needs no second search
    -> {key: {"kind", "text"} or None}
       None for a message that says nothing, and for one no longer in the mailbox (so it is not looked
       for again). A message whose body could not be fetched is left out, and tried at the next scan.
       Long messages are read further than a scan reads (read_work_auth_of).
    """
    at = {}
    for h in heads:
        k = msg_key(acct, h)
        if k in wanted:
            at[k] = h
    dates = [wanted[k][1] for k in wanted if k not in at and wanted[k][1]]
    if dates:
        # Older than this scan's window: one more search, from the day before the oldest of them.
        start = (to_date(min(dates)) - dt.timedelta(days=1)).isoformat()
        for h in fetch_headers(M, imap_search(M, days, start)):
            k = msg_key(acct, h)
            if k in wanted and k not in at:
                at[k] = h
    bodies = fetch_bodies(M, [h["uid"] for h in at.values()])
    out = read_work_auth_of(M, [(k, wanted[k][0], h["subject"], h["uid"], bodies[h["uid"]])
                                for k, h in at.items() if h["uid"] in bodies])
    for k in wanted:
        if k not in at:
            out[k] = None
    return out


# ----------------------------------------------------------------------------
# looking in Gmail for one application at a time
# ----------------------------------------------------------------------------

# How many messages one application's search reads at most. The search is narrow (the employer's name,
# job words, a few weeks around the report), so this is far more than a real one returns.
LOOKUP_CAP = 60


def lookup_query(target):
    """The Gmail search for one application no email backs yet (confirm.lookup_targets): its employer's
    names, any of the words the scan searches by, from a week before you reported it to six weeks after."""
    return "after:%s before:%s (%s) (%s)" % (target["since"].replace("-", "/"), target["until"].replace("-", "/"),
                                            " OR ".join(target["terms"]), " OR ".join(GMAIL_TERMS + SENDER_TERMS))


def lookup_mail(M, acct, targets, skip=(), own=(), read=None, progress=None):
    """Look in the mailbox for the applications nothing backs yet, one search each, and read what turns up
    the way a scan does.

    targets  confirm.lookup_targets: an id, the employer's names and the words to search for, a window
    skip     message keys not to read again: filed already, read by an earlier scan, or by this one
    read     {key: date}: what is read here is added, so the next scan does not read it again
    -> (looked, items)
       looked {app id: {"on", "since", "until", "searched", "found"}}. An application whose search failed
              is left out, so the next Check mail looks for it again.
       items  the job mail found about those employers, as scan items, marked found_by "lookup". The
              tracker files them like any mail, and confirm.reconcile then puts each under its application
              (several applications at one employer share one search's mail)."""
    import confirm                      # here, not at the top: confirm reads the tracker's records only
    done, items, looked = set(skip), [], {}
    for n, t in enumerate(targets, 1):
        if progress and n % 10 == 0:
            progress("%s: looked for %d of %d applications…" % (acct, n, len(targets)))
        try:
            typ, data = M.uid("SEARCH", "X-GM-RAW", imap_quote(lookup_query(t)))
        except Exception:               # imaplib, ssl, socket: this one is looked for again next time
            continue
        uids = data[0].split() if typ == "OK" and data and data[0] else []
        uids = uids[-LOOKUP_CAP:]
        heads = []
        for h in (fetch_headers(M, uids) if uids else []):
            k = msg_key(acct, h)
            if k in done or h["from_addr"] in own or any(x in h["from_addr"].split("@")[-1] for x in SKIP_DOMAINS):
                continue
            done.add(k)
            heads.append(h)
        bodies = fetch_bodies(M, [h["uid"] for h in heads]) if heads else {}
        for h in heads:
            part = bodies.get(h["uid"])
            if part is None:
                done.discard(msg_key(acct, h))
                continue
            if read is not None:
                read[msg_key(acct, h)] = h["date"]
            item = read_one(acct, h, part.get("text") or "", first_event(part.get("ics", "")))
            if item is not None and item["kind"] in tracker.EVENT_KINDS and confirm.found_for(t, item):
                item["found_by"] = "lookup"
                items.append(item)
        looked[t["id"]] = {"on": today_str(), "since": t["since"], "until": t["until"], "searched": len(uids)}
    for t in targets:
        if t["id"] in looked:
            looked[t["id"]]["found"] = sum(1 for i in items if confirm.found_for(t, i))
    return looked, items


def scan_account(acct, pw, cfg, days, progress, since=None, known=(), read=None, reread=None, reread_out=None,
                 ai=None, lookup=None, lookup_out=None):
    """since='YYYY-MM-DD' reads everything from that date (history); known = message keys already processed,
    which are skipped so a scan only reads new mail. reread = older job mail to ask about work
    authorization (see reread_work_auth); the answers are put into the dict reread_out. ai = a
    mailai.Reader for the mail the rules find ambiguous, or None. lookup = applications no email backs
    (confirm.lookup_targets), looked for one by one after the scan (lookup_mail); what was looked for goes
    into lookup_out and the mail found joins the items. A history read has read everything, so it looks
    for nothing."""
    import imaplib
    host = (cfg.get("hosts") or {}).get(acct, "imap.gmail.com")
    M = imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context(), timeout=90)
    try:
        M.login(acct, pw)
        typ, _ = M.select('"[Gmail]/All Mail"', readonly=True)
        if typ != "OK":
            M.select("INBOX", readonly=True)
        uids = imap_search(M, days, since)
        if not since:
            uids = uids[-1500:]
        progress("%s: %d messages match, reading headers…" % (acct, len(uids)))
        heads = fetch_headers(M, uids)
        own = {a.lower() for a in cfg.get("accounts", [])}
        cands = [h for h in heads if h["from_addr"] not in own
                 and not any(d in h["from_addr"].split("@")[-1] for d in SKIP_DOMAINS)
                 and msg_key(acct, h) not in known]
        if not since:
            cands = cands[-600:]
        progress("%s: reading %d new message%s…" % (acct, len(cands), "" if len(cands) == 1 else "s"))
        bodies = fetch_bodies(M, [c["uid"] for c in cands],
                              progress=lambda i, n: progress("%s: reading %d of %d…" % (acct, i, n)))
        # A message whose first part is a large inline image is cut off before its words (one employer's
        # confirmations and rejections read as nothing): one with hardly a word in the window is read further.
        short = [u for u, part in bodies.items() if part.get("cut") and len((part.get("text") or "").split()) < 60]
        if short:
            try:
                more = fetch_bodies(M, short, window=LONG_WINDOW)
            except Exception:               # imaplib, ssl, socket: read as far as the first window went
                more = {}
            for u in short:
                if len((more.get(u) or {}).get("text", "").split()) > len((bodies[u].get("text") or "").split()):
                    bodies[u] = more[u]
        picked = []
        for n, hd in enumerate(cands, 1):
            if ai is not None and n % 25 == 0:      # a second reading takes a moment per message
                progress("%s: sorting %d of %d…" % (acct, n, len(cands)))
            if read is not None and hd["uid"] in bodies:
                read[msg_key(acct, hd)] = hd["date"]
            part = bodies.get(hd["uid"]) or {}
            body = part.get("text", "")
            item = read_one(acct, hd, body, first_event(part.get("ics", "")), auth=None, ai=ai)
            if item is not None:
                picked.append((hd, part, body, item))
        # Job mail is read for a work-authorization line, the long messages further than their body here.
        said = read_work_auth_of(M, [(hd["uid"], item["kind"], hd["subject"], hd["uid"], part)
                                     for hd, part, _, item in picked
                                     if item["kind"] in tracker.EVENT_KINDS and hd["uid"] in bodies])
        items = []
        for hd, part, body, item in picked:
            if item["kind"] in tracker.EVENT_KINDS:
                if hd["uid"] in said:
                    found = said[hd["uid"]]
                    item["work_auth"] = found["text"] if found else ""
                    item["work_auth_kind"] = found["kind"] if found else ""
                    if found and item["kind"] == "rejection":
                        reason = "gives the reason: " + workauth.KIND_LABEL.get(found["kind"], found["kind"])
                        item["detail"] = " · ".join(x for x in (item["detail"], reason) if x)
                else:
                    # Its body, or the longer read of it, could not be fetched. Left unmarked, the message
                    # is read again by the next scan (reread_work_auth).
                    item.pop("work_auth", None)
                    item.pop("work_auth_kind", None)
            items.append(item)
        if reread and reread_out is not None:
            progress("%s: reading %d earlier job message%s again for a visa or citizenship line…"
                     % (acct, len(reread), "" if len(reread) == 1 else "s"))
            try:
                reread_out.update(reread_work_auth(M, acct, heads, reread, days))
            except Exception:           # the scan itself is done; whatever was not re-read waits for the next one
                pass
        if lookup and lookup_out is not None and not since:
            progress("%s: looking for %d application%s no email backs yet…"
                     % (acct, len(lookup), "" if len(lookup) == 1 else "s"))
            try:
                looked, extra = lookup_mail(M, acct, lookup, skip=set(known) | {msg_key(acct, h) for h in cands},
                                            own=own, read=read, progress=progress)
                lookup_out.update(looked)
                items.extend(extra)
            except Exception:           # the scan itself is done; what was not looked for waits for the next one
                pass
        return items
    finally:
        try:
            M.logout()
        except Exception:
            pass


def misfiled(company):
    """Is an application filed under no employer at all, but a platform's or a mail service's name
    ("CodeSignal", "Greenhouse-mail") or a word the old rules took for a company ("OA")? Its mail is matched
    again once a new reading names the company (tracker.reread). Tidied first, so "The Hartford" is a
    company."""
    return not plausible_company(tidy_company(company or ""))


def _backup_before_reread():
    """applications.json and inbox.json as they were, kept once before mail is read again under new rules
    (beside his other backup-before-* folders)."""
    folder = os.path.join(APP_DIR, "backup-before-reread-%s" % RULES_VERSION)
    if os.path.isdir(folder):
        return
    os.makedirs(folder)
    for name in ("applications.json", "inbox.json"):
        src = os.path.join(APP_DIR, name)
        if os.path.exists(src):
            shutil.copy2(src, folder)


def scan_all(cfg, progress=lambda t: None, history=False):
    """Scan every account. An account's first scan (or history=True) reads everything since history_since so
    the application tracker starts complete; later scans read only mail they haven't seen. An account whose
    records were read under older rules (RULES_VERSION) is read again from history_since, once, and its
    records take the new reading (tracker.reread). Then the mail on file is matched to the applications you
    reported (confirm.reconcile), and the ones no email backs even so are looked for in Gmail, one search
    each (lookup_mail)."""
    import confirm
    TR = tracker
    accounts = cfg.get("accounts") or []
    days = int(cfg.get("scan_days") or 30)
    since = cfg.get("history_since") or TR.DEFAULT_HISTORY_SINCE
    inbox = load_inbox()
    tr = TR.load(APP_DIR)
    TR.ingest_items(tr, inbox["items"])          # the tracker also knows whatever the inbox already has
    tr.setdefault("read", {})                    # every message already looked at, relevant or not
    keep = (dt.date.today() - dt.timedelta(days=max(days, 45) + 15)).isoformat()
    tr["read"] = {k: v for k, v in tr["read"].items() if v >= keep}
    known = {i.get("key") for i in inbox["items"]} | set(tr["seen"])
    deleted = {k for k, v in tr["seen"].items() if v == "deleted"}
    confirm.reconcile(tr)                        # on this working copy: what the mail on file already backs
    wanted = confirm.lookup_targets(tr)          # ...and what is left to look for
    looked = {}
    rules = tr.get("rules") or {}                # account -> the RULES_VERSION its records were read under
    stale = [a for a in accounts if a in tr["history"] and rules.get(a) != RULES_VERSION]
    if stale:
        _backup_before_reread()
    found, errors, counts, full_done, current = [], {}, {}, [], []
    reread = {}                                  # message key -> what an older message says about work authorization
    again_read = {}                              # account -> keys of its mail read again under the new rules
    import mailai                                # here, not at the top: mailai reads mail's own rules
    ai = mailai.from_env()                       # None without a key: the rules alone
    for acct in accounts:
        progress("Connecting to %s…" % acct)
        pw = password_get(acct, cfg)
        if not pw:
            errors[acct] = "no password saved for %s: add it on the Mail accounts page" % acct
            continue
        again_all = acct in stale                # a history rescan of such an account is this read too
        first = acct not in tr["history"]
        full = history or first or again_all
        if again_all:
            progress("%s: reading your mail since %s again with the updated rules (once, a few minutes)…"
                     % (acct, short_date(since)))
        elif full:
            progress("%s: reading your mail since %s (first time only, a few minutes)…" % (acct, short_date(since)))
        if again_all:
            # Everything is read again, deleted applications' mail aside, so it is all read for work
            # authorization too and the catch-up list is not needed.
            skip, again = deleted, None
        else:
            skip = set(tr["seen"]) if history else known | set(tr["read"])
            again = dict(sorted(TR.work_auth_unread(tr, acct).items(), key=lambda kv: kv[1][1])[-REREAD_LIMIT:])
        read_now = {}
        try:
            items = scan_account(acct, pw, cfg, days, progress, since=since if full else None, known=skip,
                                 read=read_now, reread=again, reread_out=reread, ai=ai,
                                 lookup=None if full else wanted, lookup_out=looked)
        except Exception as e:  # imaplib errors, ssl, socket
            errors[acct] = re.sub(r"\s+", " ", str(e))[:160] or e.__class__.__name__
            continue
        tr["read"].update(read_now)
        found.extend(items)
        counts[acct] = len(items)
        if full:
            full_done.append(acct)
        if again_all:
            again_read[acct] = set(read_now)
        if again_all or first:
            current.append(acct)                 # its records now hold this version's reading
    # Mail read again that is no longer a job event (a job alert once read as an interview) leaves the inbox.
    for acct, keys in again_read.items():
        events = {f["key"] for f in found if f.get("account") == acct}
        inbox["items"] = [i for i in inbox["items"]
                          if not (i.get("account") == acct and i.get("key") in keys and i["key"] not in events)]
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    merge_inbox(inbox, [f for f in found if f.get("date", "") >= cutoff], accounts, errors, scanned_ok=set(counts))
    save_inbox(inbox)
    with TR.LOCK:                    # one load-change-save with the window's edits (tracker.LOCK)
        read = tr["read"]
        tr = TR.load(APP_DIR)            # fresh copy: keeps any edits made (in the window) while the scan ran
        tr.setdefault("read", {}).update(read)
        # An application older rules filed under a recruiter's own name ("Lee Jordan") is no employer either:
        # its mail is matched again to the employer the new reading names.
        people = {TR.company_key(f["sender_person"]) for f in found if f.get("sender_person")}
        people.discard("")

        def filed_wrong(company):
            return misfiled(company) or TR.company_key(company) in people

        redone = {acct: TR.reread(tr, acct, keys, [f for f in found if f.get("account") == acct], misfiled=filed_wrong)
                  for acct, keys in again_read.items()}
        TR.ingest_items(tr, inbox["items"])
        TR.ingest_items(tr, found)
        TR.set_work_auth(tr, reread)
        if full_done:
            TR.drop_seed_events(tr, full_done)
            for a in full_done:
                tr["history"][a] = {"since": since, "done": now().strftime("%Y-%m-%d %H:%M")}
        for a in current:
            tr.setdefault("rules", {})[a] = RULES_VERSION
        _found_by_lookup(tr, found)
        matched = confirm.reconcile(tr)
        confirm.note_lookups(tr, looked)
        TR.save(APP_DIR, tr)
    return {"found": len(found), "counts": counts, "errors": errors, "inbox": inbox, "tracker": TR.totals(tr),
            "reread": redone, "looked_up": len(looked),
            "matched": len({m["app"] for k in matched for m in matched[k]})}     # applications that got mail


def _found_by_lookup(tr, found):
    """Say on each event a Gmail lookup brought in that it came that way (confirm.reconcile may refile it
    and say more)."""
    keys = {f["key"] for f in found if f.get("found_by") == "lookup"}
    if not keys:
        return
    today = today_str()
    for a in tr["apps"]:
        for e in a["events"]:
            if e.get("key") in keys and not e.get("matched") and not e.get("moved"):
                e["matched"] = {"by": "lookup", "on": today,
                                "why": "found when Check mail looked in Gmail for an application with no email"}

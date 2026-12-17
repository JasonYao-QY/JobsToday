# today

A one-day scheduler for macOS: a native window (**Today.app**) over a backend of plain Python modules and
JSON files.

It also reads your job-application mail over IMAP and turns it into one record per application, so
assessments, interviews and rejections land on the same page as the rest of the day. A fifth tab ranks the
internship postings you are eligible for and have not seen, so a daily round of applications starts from a
short numbered list instead of a search.

**Status: version 1.0, frozen in December 2026.** It ran one full internship search, and it stays as it is
until the next cycle starts in July 2027. [REACTIVATING.md](REACTIVATING.md) lists what to change then.

<!-- Add a screenshot of the window here: ![The Today window](docs/window.png) -->

## Why

Tracking an internship search across two inboxes meant assessment deadlines living in email, the day's plan
living somewhere else, and no reliable answer to "how many applications are actually open". This keeps all
three in one place, on one machine, with no account and no server.

There is no web server and no localhost port. The network is used for three things, each started by a
button: the IMAP connection to Gmail (Check mail); on the Jobs tab, Prepare downloads two public listing
files from GitHub, SimplifyJobs's and Speedyapply's, and then opens each new row's posting page once to read
its pay, its sponsorship line, whether it is still open and, on Workday or Oracle Cloud, the skills it asks for;
and, only if you set an API key, requests to the Anthropic API: when you ask for a posting to be checked
or a letter drafted, and during Check mail for the few job emails the rules cannot read with confidence
(see [Privacy](#privacy)).

## Requirements

macOS, and Python 3.9 or newer. The core is standard library only; the window adds
[pywebview](https://pywebview.flowrl.com/), installed into a local `venv/` by the setup script.

## Install

The scripts assume the code lives at `~/.config/today`, alongside its data:

```sh
git clone https://github.com/JasonYao-QY/JobsToday.git ~/.config/today
cd ~/.config/today

sh install-gui.sh     # venv + pywebview, builds ~/Applications/Today.app, opens it at login
cp .env.example .env  # optional local settings; git-ignored
```

`TODAY_HOME=/some/dir` points the app at a different data folder. The tests use it.

The window is the whole app; the old `today` command-line entry point is gone.

## The window

- **Plan** — the day's schedule (quick add like `6:10pm Norvia OA 75m`; hover a row for −15/+15, move to the
  next day, edit, delete), Daily (checkboxes and counters), and Deadlines (manual ones plus open
  assessments found in mail). `‹ ›` switch days, and a banner offers unfinished items from the last plan.
- **Inbox** — what the mail scan found, filterable. Click a row to open it in Gmail, mark assessments done,
  hide items.
- **Applications** — one record per application, kept permanently in `applications.json`. Totals, a per-week
  chart, and each application's stage: Applied → Assessment → Assessment done → Interview → Offer, or
  Rejected. The list comes in two parts. "No email yet" comes first: the ones you reported that nothing
  backs, each with what Check mail looked for and any likely match. "Confirmed" holds the applications
  that have their mail, each with a chip that says how far it goes: received, in process, or ended. Open one to see its emails, move a mis-attached email, merge duplicates, confirm it by hand,
  override the stage or status, say whether a rejection was over a visa, add a note, or delete it so
  rescans don't bring it back. [Matching mail to applications](#matching-mail-to-applications) explains
  how an email finds its application.
- **Mail accounts** — add an account with a Google app password, tested over IMAP and saved to the Keychain.
- **Jobs** — a numbered batch of postings from the SimplifyJobs Summer 2027 list and Speedyapply's 2027 AI
  internships: new since you last looked,
  not already applied to, and not ruled out by the listing's own tags. Each row shows the city picked from a
  multi-city posting, the resume variant that fits, an eligibility color with the sentence it rests on, and
  why it ranked where it did. Work down the list, type how far you got ("applied through 13"), and those go
  to Applications and the daily counter. Rows you did not reach stay open and lead the next batch; rows you
  skip are gone for good. A posting that has closed is dimmed and moved to the bottom. A search box answers
  "why isn't this company here?". An application on Workday or Oracle Cloud comes with up to ten skills to
  type into its form, an opened row can draft a cover letter, and a company that rejects you over a visa or
  citizenship goes on the do-not-apply list at the bottom of the tab.
- Keys: `N` add, `← →` days, `T` today, `⌘1/2/3/4/5` views, `⌘R` check mail, `Esc` cancel.

## Mail scan

The Mail accounts page takes a Google **app password** (Google Account → Security → 2-Step Verification →
App passwords), tests it over IMAP and stores it in the macOS Keychain under the service `today-mail`. The
scan connects to `imap.gmail.com`, searches recent mail with Gmail's query syntax, and classifies what it
reads, in an order that settles the mail that mentions two things:

- **REJ** — rejections, whatever else the mail mentions. A rejection phrase inside a conditional sentence
  ("if you're not selected…", "should we not move forward…") does not count, however long the sentence
  runs, so a confirmation that explains what happens next stays a confirmation.
- **OA** — assessment invitations (HackerRank, Criteria, HireVue, Canditech, CodeSignal and others), including
  an "interview" with nobody on the other end (one-way video, an AI interviewer). Only a sentence that asks
  you something now counts, so a confirmation that describes the assessment that may follow stays a
  confirmation. A later "thanks for completing" from the same company closes the assessments sent before
  it, a link that expired closes its assessment, and a reminder joins the assessment it reminds you of.
- **INTVW** — interview invitations, scheduling requests and confirmations. An invitation that opens by
  thanking you for the assessment is an interview.
- **NOTE** — other mail with an urgent-looking subject, excluding newsletters and the companies you only buy
  from. A company you buy from can still hire you, so its job mail counts like anyone's.
- **APPLD** — application confirmations, counted but not listed. A reminder to finish an application you
  never sent, a survey, a job alert or an email check is none of these.

Deadlines are read to the minute, in the time zone the mail names ("11:59 PM EST" in October means Eastern
time as it is then), and never as the time the mail was sent. A window ("within 72 hours", "5 business
days") counts from the minute the mail was sent; one counted "from the time of application" counts from the
first mail about that application. When a mail gives several, the earliest wins, unless an exact date
spells out the window it rounds. "No firm deadline", a time limit once you start, and a promise to write
back are not deadlines.

The employer is read from the strongest place that has it: the sender's name, then the subject and the body
(the body first for an assessment platform's own mail), the signature's team line, a Workday tenant in the
sender's address, and only then the sender's domain. A platform or an ATS is never the employer, and a
company's short name ("CTC") is shown as the name its applications are under.

Every job email is also read for one sentence: the one that says the job is closed to somebody who needs a
visa. A rejection is read for a reason given ("we are unable to sponsor"). Other job mail is read the way a
posting is, because some confirmation emails paste the whole posting under the thank-you, sponsorship
paragraph included. Those run long, so one that says nothing in the 24 KB a scan reads of every message is
fetched once more, up to 100 KB. Only that sentence is kept, never the message. Mail scanned before the scan
asked this is fetched once more at the next Check mail and asked the same question.

An account's first scan reads everything since `history_since` (in `config.json`, changeable on the Mail
accounts page) and can take a few minutes; later scans read only what they haven't seen. When the reading
rules change (`RULES_VERSION` in `mail.py`), the next Check mail reads that mail once more, after copying
`applications.json` and `inbox.json` into `backup-before-reread-<version>/`, and the records take the new
reading: an email is corrected where it is filed, one filed under a platform's name moves to the company it
turns out to be from, and one that is no job event after all is dropped. Nothing done by hand is undone,
and a deleted application stays deleted. Matching an email
to an application is by company first, tolerant of forms like `JPMorganChase` against `JPMorgan Chase`, then
by the role named in the email.

Any Google-hosted address works, including a university Workspace account. If an administrator has app
passwords disabled, forward that mail to Gmail and one account covers both.

**A second reading, for ambiguous job mail only.** With `TODAY_LLM_KEY` set, the scan asks a small model
(`mailai.py`) about the few job emails the rules cannot settle: job mail they read as no event at all, mail
whose words point at two events, an assessment with no deadline found, and an employer known only from the
sender's domain or the platform's name. Its answer is used only where it quotes the email word for word,
only for the fields that need it, and never for a deadline at or before the time the mail was sent. Each
message is asked once (answers are kept by Message-ID in `jobs-data/mailai.json`), and any failure leaves
the rules' reading as it was. What is sent is in [Privacy](#privacy).

How well the scan reads mail is measured, not guessed: `python3 mail_eval.py` runs every message of a labeled
corpus through the same code a scan uses and prints a confusion matrix, the assessments, interviews and
rejections it missed, deadline accuracy to the minute, and employer and role errors (`--ai` adds the second
reading). The corpus is your own mail, so it lives in `jobs-data/mailcases/` and never in the repository.

## Matching mail to applications

An application is confirmed when an email sits under it. A confirmation says it was received. An
assessment, an interview or an offer says it is in process. A rejection says it ended. Your own
report is not an email, so an application you report from the Jobs tab ("applied through 13") waits under
"No email yet" until its mail is filed with it.

That mail often lands somewhere else first. A confirmation can come signed with a parent company's name,
describe the role in its own words, or join the record of an earlier application at the same employer.
After every Check mail, and when you click "Match emails now", `confirm.py` files the mail already on hand
where it belongs:

- The same posting reported twice joins the record that has its mail.
- An email that names a posting number ("#10431", "Job number: 200118847") goes to the application whose
  posting link carries that number.
- A record that holds only mail joins your report when the employer, the role and the dates agree. The
  employer agrees by the same name, by the name in the posting link (`jobs.lever.co/<name>/…`,
  `<name>.wd3.myworkdayjobs.com`), by two shared words in the names, or by a role that spells the name
  out. Roles are compared without the employer's name, places, degrees and years. A confirmation has to
  come between a week before the report and three weeks after; later mail can come up to five months
  after.
- A single email leaves a record that mixes several applications when its role fits your report clearly
  better than that record.
- A spare confirmation that names no role goes to the report from that day, marked for you to check.

When two applications fit one email about equally, or the roles disagree, nothing moves. The panel offers
the pair instead: "Same application" files it, and "Not it" stops the offer. Every email filed this way
carries its reason, shown on its row with a ↺ mark, and "Not this one" sends it back to a record of its
own. Mail you moved or merged by hand never moves again, and a record you renamed or wrote a note on is
never merged away.

What still has no email after that is looked for in Gmail at the end of Check mail, one search per
application. The search uses the employer's names and the name in the posting link, the job words the scan
searches by, and the days from a week before the report to six weeks after. Its mail is read like any
other, and only mail about that employer is filed. Each application is looked for once, and once more a
week after the report if the first look came sooner. Its row then says when Check mail looked and what it
found. A first or full read of an account skips this step, because it reads all the mail anyway. When you
know an application went through and no email will come, "Confirm by hand" moves it to the confirmed list,
and Undo takes that back.

## Jobs

**Prepare** downloads the listing files (each only when it has changed), drops what the metadata proves you
cannot take, ranks the rest, and stores the top N as a batch. It never pads: if seven postings are new and
eligible, the batch has seven rows and says so.

- **Two feeds.** SimplifyJobs's `listings.json`, and the three US internship tables (FAANG+, Quant, Other)
  in the README of Speedyapply's `2027-AI-College-Jobs`. A req both list is shown once, as SimplifyJobs's
  row: the two are matched by apply link, because Speedyapply words the same req differently ("... - PhD"
  in the title, "Five Rings" for "Five Rings Capital"). Speedyapply gives an age instead of a date and has
  no term, degree or sponsorship column, so its rows are dated by counting the age back from the download,
  a "PhD" in the title counts as a PhD-only tag, and a title that names no season is taken as Summer 2027
  and marked so ("Check before applying"); the posting check at Prepare reads the real term. A feed added
  later has its first sync dated by post date, like the very first sync, so its backlog stays behind the
  cutoff instead of arriving all at once.

- **Eligibility from metadata.** Term, degree tags, class-standing wording in the title, location, and a
  list of excluded employers. Every posting that is dropped keeps the reason, which is what the search box
  shows. SimplifyJobs leaves the season blank on many postings ("N/A"), most of them from this round, so a
  posting with no season counts as Summer 2027, costs a point and is marked "check the season"; the
  posting check reads the real one. Two kinds stay out: a posting from before July 2026, and a title that
  names a research program, a fellowship or residency, a co-op, part-time or full-time work, or a new-grad
  role, since those run year-round or in a school term.
- **Eligibility colors.** Every row says where its posting stands on work authorization, with the posting's
  own sentence: **green** when it sponsors or welcomes F-1, CPT or OPT students; **yellow** when it will not
  sponsor, which still leaves an internship on CPT; **red** when it requires US citizenship, permanent
  residency or US-person status, needs a security clearance, excludes F-1, CPT or OPT students by name, or
  fails a hard gate (term, degree, graduation window, class standing, location); **gray** when it says
  nothing. Every row has its color before you open anything (see Verification). A red row stays in the
  list, in its place, until you skip it or Prepare again: it does not count, and Applied through passes
  over it. Unless you skip it, the next Prepare returns it to the pool, whichever choice you make for the
  other open rows. There it is a candidate like any other: if it still ranks, it comes back, its posting is
  read again, and it shows red again unless the posting changed. A red row that is closed or at a full cap
  goes by that rule instead. **Count it anyway** on the row puts it back in the count if you think you are
  eligible, and from then on it is an open row like any other. A company that rejected you over sponsorship
  alone is marked yellow, not banned; one that rejected you over citizenship or a clearance is red, and its
  postings are not offered again.
- **Application caps.** Some companies take only so many applications. `jobs-data/exclusions.seed.json`
  lists them: a pool shared by several names, a limit, and a fixed period or a rolling window ("three in
  any 30 days"), plus permanent rules such as a citizenship requirement across a company, which count as
  red. A full pool hides that company until the date it reopens, which the tab shows; a window nobody
  published is marked assumed.
- **Closed postings.** A row is checked against the posting's own ATS where there is a public API for it
  (Greenhouse, Ashby, Lever, SmartRecruiters, Workday, Oracle Cloud, Eightfold) and otherwise against the
  page's wording, and checked again when you open it. A closed row is dimmed, sorted last and left out of
  the counts; one that stays closed for 14 days is retired.
- **What you have applied to.** `applications.json` is the record, matched with the same company and role
  matching the mail scan uses. An optional `jobs-data/exclusions.seed.json` adds what mail cannot know:
  companies to avoid and applications that never sent a confirmation.
- **What you have seen.** A posting shown once is not offered again. A cutoff date, set on first run, keeps
  the backlog from before you started out of the first batch.
- **The backlog, from the top down.** The cutoff also hides postings nobody looked at, and the firms that
  recruit early are mostly in there. Put a score in **Backlog from score** and postings from before the
  cutoff that rank at or above it are offered beside the new ones, in the same order, marked Backlog.
  Below that score the backlog stays shut. A swept posting is retired by being shown like any other, so
  the sweep runs out by itself; clear the field to turn it off sooner.
- **Expected pay.** Every row shows a figure in dollars an hour. It is the posting's own when the posting
  gives one that holds up, converted from whatever period it was quoted in (a month, a week, twice a
  month, a year) with the posting's words kept beside it. When the posting gives none, or one that does
  not hold up (no unit, a rate no internship pays, a band too wide to mean anything), the row shows an
  estimate for the firm's tier instead, marked with a `~`, and says why. Reading pay needs no key: it is
  done by pattern on the page. Having a row verified replaces that reading with the verifier's.
- **Skills for the form.** Workday's and Oracle Cloud's application forms have a Skills box. A row whose link
  is on one of them lists up to ten skills to type into it, drawn from all five resume variants: the ones
  the posting names first (required before preferred), then a few for the company's line of work, then the
  rest of the attached variant in your resume's own order. Every one of them is named in
  `jobs-data/resume.json`, as an item of a `Skills:` line or as a tool one of the bullets mentions, so the
  form never claims a skill no resume of yours backs. The note under the list says where each group came
  from. The list is set against the posting by the same page read that finds the pay, with no key. Click
  a skill to copy it.
- **Which resume.** Each row picks one of five variants by the kind of role: robotics, embodied AI, autonomy,
  perception, planning and prediction, and any machine-learning role at a self-driving or robotics company,
  get MLLM; generative media, LLM post-training, alignment, foundation models and RAG get AIML; data
  science, analytics and quant research get Data; quant development, trading systems and fintech
  infrastructure get SWE-fin; the rest get SWE. `jobs-data/resume.json` is built from the resume spec files
  with `python3 -m jobs.resume <folder>`, verbatim, keeping its do-not-cite list and availability line.
- **The do-not-apply list.** A company that turns you down over a visa or citizenship is not offered
  again. Rejection emails almost never say why, so the answer is put together from three places: the
  rejection email, when it does give the reason; the posting quoted in that application's own mail; and,
  for an application reported from this tab, what its posting said (read off the page at Prepare, or
  quoted by the verifier). A company goes on the list when the email gives the reason, or when it rejected
  you with no assessment or interview in between and its posting would not sponsor, wanted a citizen or
  permanent resident, or needed a clearance. That second case is an inference, and the list says so. Each
  entry shows the sentence it rests on. Lift one, or ban a company by hand, with the Visa rejection
  answer on the application. Nothing is stored for the list: it is worked out from `applications.json`
  and the batch rows on every read, next to the `banned` entries of the seed file. An application
  reported before its posting had been read gets the page read once at the next Prepare.
- **Ranking.** A score is a sum of named parts, shown on every row: the kind of work, the firm's tier, the
  city, and a few one-point adjustments. The tiers are three lists in `jobs/rank.py` worth 6, 4 and 2; a
  firm on none of them scores 0 there. They are data: moving a name between lists is the whole edit. "AI"
  in a title earns the model-building credit only for engineering or science work: a title that names
  business or analytics work ("AI Business Strategy & Operations Intern", "AI Education Intern") and no
  engineer, developer, scientist or researcher ranks with the analytics roles.
- **Big firms first.** A role at a firm on any tier list comes ahead of every other role, best first, when
  it is not analytics, evaluation or validation work and scores 6 or more; the rest follow in score order,
  so a firm on no list fills a batch only once the big-firm roles have run out. Scores do not change: a
  row placed below a big-firm role that scores less says so in its own line ("after big firms").
  `big_first` in `DEFAULT_PREFS` holds the thresholds; set it to `None` to rank on score alone. The search
  box's "number N of M waiting" counts in the same order.
- **Verification, at Prepare.** The listing file says nothing about sponsorship, citizenship or class
  standing. With `TODAY_LLM_KEY` set in `.env`, Prepare has the verifier read every open row it has no
  answer for yet, a few at a time, from the same page fetch that finds the pay, so every row shows sponsors,
  no sponsorship, not eligible or unclear before you open anything. A row the posting's own words already
  rule out is not paid for. Answers are cached against the page text, so a carried row is not read twice,
  and a page that could not be read is tried again at the next Prepare. Opening a row verifies nothing;
  **Verify** on the row reads it again. Without the key the tab works the same, the colors come from the
  page by pattern, and the batch is marked unverified.
- **Cover letters, on request.** An opened row can draft one from the posting. The model first picks the
  one or two experiences closest to the posting and says why (shown above the draft). The letter follows
  one you wrote and liked, carried in the prompt as its model: "Dear <Company> team,", a plain opening
  line naming the role, your closest experience in concrete words, how you work and what you would bring
  to the company, a short close about your degree, and "Sincerely,". It writes only from
  `jobs-data/resume.json`: the variant that row picked, then facts from your other variants as backup,
  never anything on the do-not-cite list. The draft is checked for the things that read as
  machine-written (dashes, colons and rhetorical questions standing in for sentences, stock phrases, three
  sentences in a row starting with "I" in one paragraph, a closing that restates the opening, more than two
  figures, and the marks of a report: never saying what you want before the close, "the posting" or "the
  work was" in place of the company and what you did) and sent back once if it trips. Lines in your own
  words in `jobs-data/about-me.txt`, one per line, give it a true reason to want the role. Needs the same
  `TODAY_LLM_KEY`.
- **Save to document.** Writes the draft into `~/Documents/applications/Cover Letter.docx` (or
  `TODAY_LETTER_DOC`), keeping that file's own margins, fonts and styles, and always keeps a copy in
  `letters/` in the data folder, so a draft is never lost. The tab says whether the document can be written.
  macOS guards Documents: if it refuses, open System Settings → Privacy & Security → Files and Folders, find
  Today (or Python) and turn on Documents Folder; or add Today.app under Full Disk Access. Then quit and
  reopen Today.

## One cycle in numbers

Version 1.0 ran one internship search from September to December 2026. These counts come from that
install's own data on the day it was frozen. The last mail scan was on 2026-11-23.

| | |
|---|---|
| Applications tracked | 517, one record each, built from the mail about it |
| Job messages kept | 658 |
| Posting rows read from the public feeds | 10,386 |
| Rows shown on the Jobs tab | 752 in 35 batches, of which 267 were applied to |
| Posting pages read for eligibility | 316 |
| Tests | 898, standard library only |

`mail_eval.py` measures the mail rules on a labeled set of 584 real messages. The set is private, and the
rules were tuned on it, so this is a fit and not a held-out score.

| | |
|---|---|
| Kind of message read right | 580 of 584 |
| Assessments, interviews and rejections missed | 1 |
| Deadlines right to the minute | 36 of 37, none invented |
| Employer wrong | 3 of 469 |
| Role wrong | 15 of 373 |

## Code layout

One frontend over a backend cut by feature rather than by layer, so each slice owns the minimum it needs.
The Api class is the only bridge; nothing in the backend knows the window exists. Mail credentials and
message bodies reach exactly one module.

```
today_gui.py   the frontend: pywebview window + the Api the page calls
web/           index.html, app.css, app.js — inlined into one page at startup, loaded from memory
plans.py  daily.py  deadlines.py  inbox.py    one feature each, public surface in __all__
mail.py        IMAP, classifier, scan; the only module that touches mail credentials
mailai.py      the model's second reading of ambiguous job mail (subject, sender domain, date, trimmed body)
mail_eval.py   measures the scan on the private labeled corpus
tracker.py     applications (applications.json), and which email confirms each one
confirm.py     files the mail on hand under the applications you reported, and lists what to look for in Gmail
report.py      "I applied to X", from the window
workauth.py    one question, asked of a posting or an email: is this job closed to a visa holder? Pure
jobs/          the Jobs tab: listings, filters, rank, pay, skills, caps, closed, verify, letter, docxout,
               resume, state, and batch.py, which ties them together and is the only module there that
               touches the rest of the app or the API key
background.py  one long-running job at a time for the window (the mail scan; preparing a batch)
store.py  timeutil.py  textutil.py  env.py    leaves: depend on nothing
```

Data lives in plain JSON under the data folder, written atomically (temp file, then rename), with no
locking, which is fine for one person on one machine and is the first thing that would need to change
otherwise. The Jobs tab is the exception: it keeps its state in SQLite (`jobs-data/jobs.db`, standard
library `sqlite3`), because a background fetch writes while the window reads and because cached
verification results cost money to rebuild.

The page keeps up with changes on disk through `Api.version()`, a cheap signature built from the data
files' modification times that the page polls; when it changes, the page reloads. That also covers edits
made by anything else touching the same folder.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

Standard library only, no network, no mail account needed.

Tests reach the app two ways: a slice's public functions against real JSON in a throwaway `TODAY_HOME`,
and the `Api` the page calls, driven headlessly. Both check behavior from outside the module being tested,
so they keep passing however the code is arranged inside. `tests/fixtures/mail_samples.json` pins the
classifier against realistic message wording; change an expectation only together with the rule change
that justifies it. The people and messages in the tests are invented; a real company's name appears only
where a rule is about that company (its tier, its short name).

## Local settings

`.env` in the data folder holds values specific to one install and is git-ignored. `.env.example` lists the
names. Everything in it is optional. Mail app passwords live in the Keychain, not here; the one secret the
file may hold is `TODAY_LLM_KEY`, which `jobs/` and `mailai.py` read. `TODAY_CANDIDATE` describes you to the
posting verifier (degree, school, graduation), so those facts stay out of the source.

## Privacy

Everything stays on your Mac unless a button sends it somewhere. A message body is never stored; the scan
keeps a subject, a date, a link and, for job mail, at most one sentence about work authorization. Your data
files (`applications.json`, `inbox.json`, `jobs-data/` with `resume.json` and the mail corpus, `letters/`)
are git-ignored.

With `TODAY_LLM_KEY` set, three things go to the Anthropic API, each only when asked:

- **Checking a posting:** the posting's text, its company, title and cities, and the `TODAY_CANDIDATE` line.
- **Drafting a letter:** the posting and the facts in `jobs-data/resume.json`.
- **The second reading of ambiguous job mail:** the subject, the sender's domain (not the address), the date
  it was sent, and the body cut to 4,000 characters, with quoted history and the signature taken off and
  email addresses and phone numbers masked. Only mail the rules find ambiguous is sent; the answers are
  cached locally by Message-ID, so a message is sent once.

## Credits

Qingyuan Yao designed the app, set its rules, directed and reviewed the work, and used it every day of the
cycle. Most of the code and the tests were written with [Claude](https://claude.com/claude-code),
Anthropic's AI model, in pair-programming sessions. Commits written that way carry a `Co-Authored-By: Claude`
line.

The history up to October 2026 is one commit per step. Later work arrived as larger syncs from the running
install.

## License

MIT. See [LICENSE](LICENSE).

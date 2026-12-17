# Reactivating after the freeze

Version 1.0 was frozen in December 2026, after one internship application cycle. The next cycle is a
full-time search that starts in July 2027. This file lists what was switched off and what has to change
before the first Prepare of that cycle.

## What the freeze did

- The login item is off, so the window opens only when you open Today yourself. It was switched off with
  `launchctl bootout gui/$(id -u)/com.today.scheduler` and by moving
  `~/Library/LaunchAgents/com.today.scheduler.plist` into the data folder as `com.today.scheduler.plist.off`.
- The mail scan was never automatic. It runs when you press Check mail, so there was nothing to switch off.
- The data was copied to `backup-freeze-v1.0-2026-12-16/` in the data folder, with a `MANIFEST.sha256`.
  `jobs.db` in it is a consistent copy that passed SQLite's integrity check.
- The Daily tab's recurring tasks were left as they were.

## Bring it back

1. Open Today once and confirm the Applications and Jobs tabs still load.
2. Turn the login item back on: `sh ~/.config/today/install-gui.sh`. It rebuilds whatever is missing.
3. Press Check mail. The first scan after a long gap reads everything since the last one.
4. Run the tests: `python3 -m unittest discover -s tests -t .`

## Change for a full-time cycle

Version 1.0 assumes a Summer 2027 internship search in several places. Each one needs a decision.

- **Feeds** (`FEEDS` in `jobs/listings.py`). Both feeds are internship lists. Point them at new-graduate
  lists, and check that each parser still reads the new format (`tests/test_unit_jobs_listings.py`).
- **Term** (`"term": "Summer 2027"` in `jobs/filters.py`). The season rules drop spring, fall and winter
  internships. A full-time posting has no season, so this rule needs a new shape, not a new value.
- **Backlog cutoff** (`DEFAULT_CUTOFF` in `jobs/batch.py`, now `2026-09-24`). Set it to the first day of
  the new cycle.
- **Role words and ranking** (`jobs/rank.py`, `jobs/filters.py`). Titles are scored as internships. Add
  the full-time titles you want, and check the firm tiers.
- **Candidate line** (`TODAY_CANDIDATE` in `.env`). Update the degree status and the graduation date.
- **Resume data** (`jobs-data/resume.json`, built by `jobs/resume.py`). Rebuild it from the new resumes.
- **Company caps and the exclusion seed** (`jobs/caps.py`, `jobs-data/exclusions.seed.json`). Periodic
  caps have lapsed. Old applications should not hide new full-time postings at the same company.
- **Model names** (`jobs/verify.py`, `jobs/letter.py`, `mailai.py`). Check that each model still exists.
- **Daily target** (`daily.json`). The "apply" counter still carries the 2026 target.

## Where this repository differs from the install

The repository is prepared for publication, so a few strings differ from the copy in `~/.config/today`:

- `jobs/letter.py` carries an invented example letter and an invented school. The install carries the
  real ones. Moving both into the data folder would remove the difference.
- Comments and tests use invented people, employers and posting numbers.

Sync from the install to the repository, and apply the same replacements again, before publishing.

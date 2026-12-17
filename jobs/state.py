"""SQLite state for jobs/: what the feed has shown us, what we have shown
the owner, what is excluded, and (step 5) cached verification verdicts.

Internal to the slice. batch.py is the only caller; nothing outside jobs/
opens this database or knows its layout.

Why SQLite (proposal §5): the verdict cache is the one dataset that costs
money to rebuild, so writes are transactional; WAL lets a background fetch
write while the window reads. The raw feed stays a plain cached file
(listings.py), never a blob in here.

The seen state (proposal §4) is the point of this module. Every feed
variant gets a `first_seen` the first time a sync meets it. A batch offers
listings with a variant first seen after the backlog cutoff (the
watermark, set once) and never anything already shown. Being shown is
what retires a listing; the cutoff never moves, so a listing that is
eligible but misses one batch's cut is offered again in the next. The one
way back from being shown is a release: he sends a row he did not get to
back to the pool, and its listing is a candidate again like any other
(shown_keys). The very first sync has no
history, so it takes first_seen from the upstream post date instead of
"now": otherwise every months-old posting would look new on day one, which
is exactly how the first top-20 attempt filled itself with June and August
postings he had already screened. The same holds for each feed's first sync:
a feed added later (Speedyapply, 2026-11-06) has its backlog dated by post
date too, and a variant of a posting another feed already lists keeps that
posting's first sight, so a second list naming it does not make it new.

The cutoff was set on the belief that everything before it had been
screened, and that turned out to be true of about a hundred postings out
of several hundred. So there is one way back in: a backlog sweep, which is
a score floor kept in `meta`. While it is set, batch.py also offers the
listings backlog() returns that rank at or above the floor. Nothing else
changes: the cutoff stays where it is, and a swept listing is retired by
being shown like any other, which is what makes the sweep end by itself.
"""

import contextlib
import json
import os
import sqlite3
import threading
import time

__all__ = [
    "open_db",
    "sync_seen",
    "new_since",
    "backlog",
    "sweep_floor",
    "set_sweep_floor",
    "watermark",
    "set_watermark",
    "create_batch",
    "last_batch",
    "batch_rows",
    "applied_rows",
    "open_batch",
    "save_summary",
    "load_summary",
    "set_row_detail",
    "shown_history",
    "first_seen",
    "mark",
    "shown_keys",
    "add_exclusion",
    "remove_exclusion",
    "list_exclusions",
    "import_exclusions",
    "seed_info",
    "seed_caps",
    "exclusion_union",
    "get_verdict",
    "put_verdict",
]

SCHEMA_VERSION = 2

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS variants (
    id          TEXT PRIMARY KEY,         -- "simplify:<uuid>"
    listing_key TEXT NOT NULL,
    company     TEXT NOT NULL,
    title       TEXT NOT NULL,
    posted      INTEGER NOT NULL DEFAULT 0,
    first_seen  INTEGER NOT NULL,
    last_seen   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS variants_listing ON variants(listing_key);
CREATE INDEX IF NOT EXISTS variants_first_seen ON variants(first_seen);

CREATE TABLE IF NOT EXISTS batches (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  INTEGER NOT NULL,
    requested   INTEGER NOT NULL,
    since       INTEGER NOT NULL,         -- the watermark this batch used
    closed_at   INTEGER
);
CREATE TABLE IF NOT EXISTS shown (
    batch_id    INTEGER NOT NULL REFERENCES batches(id),
    position    INTEGER NOT NULL,         -- 1-based, what he says aloud
    listing_key TEXT NOT NULL,
    variant_id  TEXT NOT NULL,
    company     TEXT NOT NULL,            -- full upstream string, for report_applied
    title       TEXT NOT NULL,
    city        TEXT,
    url         TEXT,
    resume      TEXT,
    detail      TEXT,                     -- JSON: rank explanation, flags
    status      TEXT NOT NULL DEFAULT 'shown'
                CHECK (status IN ('shown', 'applied', 'skipped', 'carried', 'released')),
    app_id      TEXT,
    PRIMARY KEY (batch_id, position)
);
CREATE INDEX IF NOT EXISTS shown_listing ON shown(listing_key);

CREATE TABLE IF NOT EXISTS exclusions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company     TEXT NOT NULL,
    title       TEXT,                     -- NULL: whole company
    kind        TEXT NOT NULL
                CHECK (kind IN ('applied', 'banned', 'capped', 'pending', 'defense',
                                'ineligible')),
    note        TEXT,
    origin      TEXT NOT NULL DEFAULT 'manual',
    created_at  INTEGER NOT NULL
);
-- NULL titles are distinct under a plain UNIQUE, so key on COALESCE.
CREATE UNIQUE INDEX IF NOT EXISTS exclusions_unique
    ON exclusions(company COLLATE NOCASE, COALESCE(title, ''), kind);

CREATE TABLE IF NOT EXISTS verdicts (
    page_hash   TEXT NOT NULL,
    verifier    TEXT NOT NULL,            -- implementation + model + prompt version
    url         TEXT,
    verdict     TEXT NOT NULL,            -- JSON
    created_at  INTEGER NOT NULL,
    PRIMARY KEY (page_hash, verifier)
);
"""


_open_lock = threading.Lock()


def _schema_statements():
    """_SCHEMA as separate statements, so they can run inside one transaction (executescript commits
    first and runs outside any)."""
    out, buf = [], ""
    for line in _SCHEMA.splitlines(True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                out.append(buf.strip())
            buf = ""
    return out


def _statement(prefix):
    """The one statement of _SCHEMA that starts with `prefix`."""
    found = [stmt for stmt in _schema_statements() if stmt.startswith(prefix)]
    assert len(found) == 1, prefix
    return found[0]


def _upgrade(conn, version):
    """Bring a database written by older code up to SCHEMA_VERSION. -> the version it is at afterwards.

    1 -> 2  A row can be 'released': he sent it back to the pool instead of carrying it over. SQLite
            cannot change a CHECK constraint in place, so `shown` is rebuilt the way the SQLite manual
            says to: with foreign keys off, in one transaction, create the new table, copy every row,
            drop the old table, rename the new one, rebuild its index, and check the foreign keys
            before committing. Nothing in a row changes.

    Two connections can arrive here together. The version is read again inside the transaction, so the
    second one finds the work done and leaves.
    """
    if version >= SCHEMA_VERSION:
        return version
    conn.execute("PRAGMA foreign_keys=OFF")         # ignored inside a transaction, so it comes first
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            version = int(conn.execute("SELECT v FROM meta WHERE k='schema'").fetchone()["v"])
            if version < 2:
                cols = ", ".join(r["name"] for r in conn.execute("PRAGMA table_info(shown)"))
                conn.execute(_statement("CREATE TABLE IF NOT EXISTS shown ").replace(
                    "CREATE TABLE IF NOT EXISTS shown ", "CREATE TABLE shown_v2 ", 1))
                conn.execute("INSERT INTO shown_v2 (%s) SELECT %s FROM shown" % (cols, cols))
                conn.execute("DROP TABLE shown")
                conn.execute("ALTER TABLE shown_v2 RENAME TO shown")
                conn.execute(_statement("CREATE INDEX IF NOT EXISTS shown_listing "))
                if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise sqlite3.DatabaseError("upgrading jobs.db to schema 2 would break a foreign key")
                _meta_set(conn, "schema", 2)
                version = 2
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")
    return version


def _initialise(conn):
    """Put the database in WAL mode and create the schema, once.

    Two connections may arrive at a brand-new file together: the first Prepare creates it in the jobs
    thread while the page's poll opens it from the UI thread. Changing the journal mode needs the file
    to itself and does not wait politely, and "is there a schema row? no, insert one" is a race. So an
    already-initialised database is only read here, creation happens in one IMMEDIATE transaction with
    INSERT OR IGNORE, and a "locked" answer is retried for a few seconds instead of surfacing. A database
    written by older code is upgraded here, the first time newer code opens it (_upgrade).
    """
    deadline = time.time() + 10
    while True:
        try:
            if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            ready = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
            row = conn.execute("SELECT v FROM meta WHERE k='schema'").fetchone() if ready else None
            if row is None:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    for stmt in _schema_statements():
                        conn.execute(stmt)
                    conn.execute("INSERT OR IGNORE INTO meta(k, v) VALUES ('schema', ?)",
                                 (str(SCHEMA_VERSION),))
                    conn.execute("COMMIT")
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
                row = conn.execute("SELECT v FROM meta WHERE k='schema'").fetchone()
            return _upgrade(conn, int(row["v"]))
        except sqlite3.OperationalError as e:
            if not ("locked" in str(e) or "busy" in str(e)) or time.time() > deadline:
                raise
            time.sleep(0.05)


def open_db(path):
    """Open (creating if needed) the jobs database at `path`. Safe to call from several threads at once,
    including on a database that does not exist yet. Opening an existing database writes nothing, apart
    from the one-time upgrade of a database older code wrote."""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with _open_lock:
        conn = sqlite3.connect(path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=10000")
            version = _initialise(conn)
        except BaseException:
            conn.close()
            raise
    if version > SCHEMA_VERSION:
        conn.close()
        raise RuntimeError("jobs.db schema %s is newer than this code (%s)" % (version, SCHEMA_VERSION))
    return conn


@contextlib.contextmanager
def _tx(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _now(now):
    return int(now if now is not None else time.time())


def _meta_get(conn, k, default=None):
    row = conn.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return row["v"] if row else default


def _meta_set(conn, k, v):
    conn.execute("INSERT INTO meta(k, v) VALUES (?, ?) "
                 "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


# --------------------------------------------------------------------------
# the seen watermark

def _feed_of(variant_id):
    """The feed a variant id came from: its prefix ("simplify:<uuid>"). An id
    without one is from before there was a second feed, so SimplifyJobs."""
    return variant_id.split(":", 1)[0] if ":" in (variant_id or "") else "simplify"


def _feeds_met(conn):
    """The feeds a sync has met. A database that synced before this was kept
    had only ever met SimplifyJobs."""
    raw = _meta_get(conn, "synced_feeds")
    try:
        met = set(json.loads(raw)) if raw else set()
    except ValueError:
        met = set()
    if not met and _meta_get(conn, "synced_once") is not None:
        met = {"simplify"}
    return met


def sync_seen(conn, listings, now=None):
    """Record every variant of every listing. Returns the number new.

    first_seen is set when a sync first meets a variant, and never moves:
      the posting's own first sight, for a variant of a posting another feed
        already lists: a second list naming a posting does not make it new
      the upstream post date, on its feed's first sync (see the module
        docstring). The first sync ever is every feed's first; a feed added
        later has its own, so its backlog stays behind the cutoff
      now, otherwise
    Existing rows only get last_seen bumped (and their listing_key kept current).
    """
    now = _now(now)
    with _tx(conn):
        met = _feeds_met(conn)
        before = conn.execute("SELECT COUNT(*) FROM variants").fetchone()[0]
        have, known = set(), {}              # known: listing_key -> [earliest first_seen, {feeds}]
        for r in conn.execute("SELECT id, listing_key, first_seen FROM variants"):
            have.add(r["id"])
            k = known.setdefault(r["listing_key"], [r["first_seen"], set()])
            k[0] = min(k[0], r["first_seen"])
            k[1].add(_feed_of(r["id"]))
        feeds = set()
        for x in listings:
            for v in x["variants"]:
                feed = _feed_of(v["id"])
                feeds.add(feed)
                first = now
                if v["id"] not in have:
                    seen = known.get(x["key"])
                    if seen and feed not in seen[1]:
                        first = seen[0]
                    elif feed not in met:
                        first = v.get("posted") or now
                conn.execute(
                    "INSERT INTO variants(id, listing_key, company, title, posted,"
                    " first_seen, last_seen) VALUES (?,?,?,?,?,?,?)"
                    " ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen,"
                    " listing_key=excluded.listing_key",
                    (v["id"], x["key"], v["company"], v["title"],
                     v.get("posted") or 0, first, now))
        new = conn.execute("SELECT COUNT(*) FROM variants").fetchone()[0] - before
        if _meta_get(conn, "synced_once") is None:
            _meta_set(conn, "synced_once", now)
        _meta_set(conn, "synced_feeds", json.dumps(sorted(met | feeds)))
        _meta_set(conn, "last_sync", now)
    return new


def watermark(conn):
    """The one-time backlog cutoff: variants first seen at or before it are
    treated as already screened. Set once by set_watermark (batch.py does it
    on first run); never advanced by batches. 0 if never set, which means
    *no* backlog protection: the whole feed is offered."""
    return int(_meta_get(conn, "watermark", 0))


def set_watermark(conn, ts):
    """Set by hand: the first batch uses this to mean "I screened
    everything up to this date already"."""
    with _tx(conn):
        _meta_set(conn, "watermark", int(ts))


def new_since(conn, listings, since=None):
    """The listings with at least one variant first seen after `since`
    (default: the watermark) and not retired by a batch (shown_keys). Order
    kept."""
    since = watermark(conn) if since is None else since
    shown = shown_keys(conn)
    fresh = {r["listing_key"] for r in conn.execute(
        "SELECT DISTINCT listing_key FROM variants WHERE first_seen > ?", (since,))}
    return [x for x in listings if x["key"] in fresh and x["key"] not in shown]


def backlog(conn, listings):
    """The listings the cutoff holds back: every variant first seen at or
    before the watermark, and not retired by a batch (shown_keys). Together with
    new_since() this covers every listing not yet shown, with no overlap.
    Order kept. Empty when no watermark is set, because then nothing is
    held back."""
    since = watermark(conn)
    shown = shown_keys(conn)
    fresh = {r["listing_key"] for r in conn.execute(
        "SELECT DISTINCT listing_key FROM variants WHERE first_seen > ?", (since,))}
    return [x for x in listings if x["key"] not in fresh and x["key"] not in shown]


def sweep_floor(conn):
    """The backlog sweep's score floor, or None when no sweep is on."""
    raw = _meta_get(conn, "sweep_floor")
    try:
        return float(raw) if raw not in (None, "") else None
    except ValueError:
        return None


def set_sweep_floor(conn, floor):
    """Turn the backlog sweep on (a number) or off (None)."""
    with _tx(conn):
        if floor is None:
            conn.execute("DELETE FROM meta WHERE k='sweep_floor'")
        else:
            _meta_set(conn, "sweep_floor", float(floor))


def shown_keys(conn):
    """The listings a batch has retired: every listing with a row that still stands. Two kinds of row do
    not count. A carried row's listing moved on to a later batch, whose row speaks for it. A released row
    went back to the pool, so its listing is a candidate again until a batch shows it once more."""
    return {r["listing_key"] for r in conn.execute(
        "SELECT DISTINCT listing_key FROM shown WHERE status NOT IN ('carried', 'released')")}


# --------------------------------------------------------------------------
# batches

def create_batch(conn, rows, requested, now=None):
    """Record a batch as shown. rows: dicts with listing_key, variant_id,
    company, title, city, url, resume, detail (any JSON-able). Position is
    the list order, from 1. Writes the current watermark onto the batch row
    as history (`since`) but leaves the global watermark alone. Returns
    batch id."""
    now = _now(now)
    with _tx(conn):
        since = int(_meta_get(conn, "watermark", 0))
        cur = conn.execute("INSERT INTO batches(created_at, requested, since) VALUES (?,?,?)",
                           (now, int(requested), since))
        bid = cur.lastrowid
        for i, r in enumerate(rows, 1):
            conn.execute(
                "INSERT INTO shown(batch_id, position, listing_key, variant_id, company,"
                " title, city, url, resume, detail) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (bid, i, r["listing_key"], r["variant_id"], r["company"], r["title"],
                 r.get("city"), r.get("url"), r.get("resume"),
                 json.dumps(r.get("detail"), sort_keys=True) if r.get("detail") is not None else None))
        # The global watermark does NOT move here. shown_keys() already keeps
        # shown listings out; moving the cutoff as well would silently drop
        # every eligible listing that missed this batch's cut, forever.
    return bid


def last_batch(conn):
    row = conn.execute("SELECT * FROM batches ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def batch_rows(conn, batch_id):
    out = []
    for r in conn.execute("SELECT * FROM shown WHERE batch_id=? ORDER BY position", (batch_id,)):
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        out.append(d)
    return out


def applied_rows(conn):
    """Every row he reported applying to, in any batch, oldest first. Same shape as batch_rows. This is
    the one place a tracker record (app_id) and the posting it went to (url, detail) are tied together."""
    out = []
    for r in conn.execute("SELECT * FROM shown WHERE status='applied' ORDER BY batch_id, position"):
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        out.append(d)
    return out


def mark(conn, batch_id, positions, status, app_ids=None):
    """Set status on positions of one batch. app_ids: {position: app_id}.

    shown    offered, not yet reported: the batch stays open
    applied  he applied (app_id links the tracker record)
    skipped  he said no; retired for good
    carried  unfinished here, moved to the top of a later batch (batch.py)
    released unfinished here, sent back to the pool: a candidate again, and in a later batch only if it
             still ranks (batch.py)

    A batch closes when nothing in it is left at 'shown'."""
    if status not in ("shown", "applied", "skipped", "carried", "released"):
        raise ValueError(status)
    app_ids = app_ids or {}
    with _tx(conn):
        for p in positions:
            conn.execute("UPDATE shown SET status=?, app_id=COALESCE(?, app_id)"
                         " WHERE batch_id=? AND position=?",
                         (status, app_ids.get(p), batch_id, int(p)))
        left = conn.execute("SELECT COUNT(*) FROM shown WHERE batch_id=? AND status='shown'",
                            (batch_id,)).fetchone()[0]
        conn.execute("UPDATE batches SET closed_at=? WHERE id=?",
                     (int(time.time()) if left == 0 else None, batch_id))


def save_summary(conn, summary):
    """Remember what the last prepare found, so the tab can say it without preparing again."""
    with _tx(conn):
        _meta_set(conn, "last_prepare", json.dumps(summary, sort_keys=True))


def load_summary(conn):
    raw = _meta_get(conn, "last_prepare")
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def open_batch(conn):
    """The newest batch that still has rows at 'shown', or None."""
    row = conn.execute("SELECT b.* FROM batches b WHERE EXISTS (SELECT 1 FROM shown s"
                       " WHERE s.batch_id=b.id AND s.status='shown') ORDER BY b.id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def set_row_detail(conn, batch_id, position, key, value):
    """Merge one key into a row's detail JSON (the lazy verdict lands here)."""
    with _tx(conn):
        row = conn.execute("SELECT detail FROM shown WHERE batch_id=? AND position=?",
                           (batch_id, int(position))).fetchone()
        if row is None:
            raise KeyError((batch_id, position))
        detail = json.loads(row["detail"]) if row["detail"] else {}
        detail[key] = value
        conn.execute("UPDATE shown SET detail=? WHERE batch_id=? AND position=?",
                     (json.dumps(detail, sort_keys=True), batch_id, int(position)))


def shown_history(conn, listing_keys):
    """Every time any of these listings was shown: batch, position, status, and the row's detail (it says
    why a row that was taken out went)."""
    keys = list(listing_keys)
    if not keys:
        return []
    q = ("SELECT batch_id, position, listing_key, company, title, status, detail FROM shown"
         " WHERE listing_key IN (%s) ORDER BY batch_id, position" % ",".join("?" * len(keys)))
    out = []
    for r in conn.execute(q, keys):
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        out.append(d)
    return out


def first_seen(conn, variant_ids):
    """{variant_id: first_seen} for the ids we have met."""
    ids = list(variant_ids)
    if not ids:
        return {}
    q = "SELECT id, first_seen FROM variants WHERE id IN (%s)" % ",".join("?" * len(ids))
    return {r["id"]: r["first_seen"] for r in conn.execute(q, ids)}


# --------------------------------------------------------------------------
# exclusions

def add_exclusion(conn, company, kind, title=None, note=None, origin="manual", now=None):
    with _tx(conn):
        conn.execute("INSERT OR IGNORE INTO exclusions(company, title, kind, note, origin,"
                     " created_at) VALUES (?,?,?,?,?,?)",
                     (company.strip(), (title or None) and title.strip(), kind, note,
                      origin, _now(now)))


def remove_exclusion(conn, exclusion_id):
    with _tx(conn):
        conn.execute("DELETE FROM exclusions WHERE id=?", (int(exclusion_id),))


def list_exclusions(conn):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM exclusions ORDER BY kind, company, title")]


def import_exclusions(conn, path, now=None):
    """Make the stored seed entries match a seed file: {"taken": "YYYY-MM-DD",
    "exclusions": [{company, title?, kind, note?}]}. Returns the number of
    entries read.

    The file is the list. Every entry that came from an earlier import is
    replaced by what the file holds now, so an entry added to the file
    appears, an edited note is picked up, and an entry removed from the
    file is removed here. Entries added by hand (add_exclusion) are never
    touched. Importing the same file twice changes nothing.

    A missing or malformed file imports nothing and removes nothing: an
    unreadable seed must not silently lift every exclusion. A readable
    file with an empty list does clear the seed entries; that is a
    decision someone wrote down.

    The seed is a point-in-time copy of a list kept outside the app, so it
    drifts. Its `taken` date is recorded (seed_taken) so the UI can say how
    old the copy is; seed_imported records when it was last loaded."""
    now = _now(now)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        items = data["exclusions"] if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise TypeError("exclusions is not a list")
    except (OSError, ValueError, KeyError, TypeError):
        # Remember whether a file was there and could not be used. "Not read yet", "missing" and "read
        # failed" are three different things to tell him, and only this call knows which one happened.
        _set_seed_unreadable(conn, now if os.path.exists(path) else None)
        return 0
    n = 0
    with _tx(conn):
        conn.execute("DELETE FROM meta WHERE k='seed_unreadable'")
        conn.execute("DELETE FROM exclusions WHERE origin='seed'")
        for e in items:
            if not isinstance(e, dict) or not isinstance(e.get("company"), str) \
                    or not e["company"].strip() or e.get("kind") not in (
                    "applied", "banned", "capped", "pending", "defense", "ineligible"):
                continue
            title = e.get("title") if isinstance(e.get("title"), str) and e["title"].strip() else None
            conn.execute("INSERT OR IGNORE INTO exclusions(company, title, kind, note, origin,"
                         " created_at) VALUES (?,?,?,?,?,?)",
                         (e["company"].strip(), title and title.strip(),
                          e["kind"], e.get("note") if isinstance(e.get("note"), str) else None,
                          "seed", now))
            n += 1
        taken = data.get("taken") if isinstance(data, dict) else None
        if isinstance(taken, str):
            _meta_set(conn, "seed_taken", taken)
        else:
            conn.execute("DELETE FROM meta WHERE k='seed_taken'")
        # The application caps travel with the seed (jobs/caps.py reads them). Kept here rather than read
        # from the file each time for the same reason as the entries: an unreadable file lifts nothing.
        caps = {"caps": data.get("caps") or [], "permanent": data.get("permanent") or []} \
            if isinstance(data, dict) else {"caps": [], "permanent": []}
        _meta_set(conn, "seed_caps", json.dumps(caps, sort_keys=True))
        _meta_set(conn, "seed_imported", now)
    return n


def seed_caps(conn):
    """{"caps": [...], "permanent": [...]} as the last good seed import had them (raw; jobs/caps.py parses)."""
    raw = _meta_get(conn, "seed_caps")
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return {"caps": data.get("caps") or [], "permanent": data.get("permanent") or []}


def _set_seed_unreadable(conn, when):
    """Record (or clear, with None) that the last import attempt found a file it could not use. Writes
    only on a change, so a prepare with no seed at all does not touch the database for this."""
    have = _meta_get(conn, "seed_unreadable")
    if when is None:
        if have is not None:
            with _tx(conn):
                conn.execute("DELETE FROM meta WHERE k='seed_unreadable'")
    elif have is None:
        with _tx(conn):
            _meta_set(conn, "seed_unreadable", when)


def seed_info(conn):
    """{taken, imported, unreadable} for the seed.

    taken       the date the last good import carried, or None
    imported    when the last good import happened, or None if there never was one
    unreadable  True when the most recent attempt found a file and could not parse it. Entries from an
                earlier good import, if any, are still in force.
    """
    imported = _meta_get(conn, "seed_imported")
    return {"taken": _meta_get(conn, "seed_taken"),
            "imported": int(imported) if imported else None,
            "unreadable": _meta_get(conn, "seed_unreadable") is not None}


def exclusion_union(conn, applications=()):
    """Everything filters.check must not suggest (proposal §4):

    - applications.json, passed in by batch.py from tracker (company, role)
    - the stored exclusions: banned, capped, defense, and the applied/pending
      entries seeded from the memory file that never sent mail
    - every position of an open batch not yet reported, as pending

    Shown-and-skipped listings are kept out by the seen watermark rather
    than here, so this list stays readable in the UI.
    """
    out = []
    for a in applications:
        if a.get("company"):
            out.append({"company": a["company"], "title": a.get("role") or a.get("title"),
                        "kind": "applied", "note": a.get("status")})
    for e in list_exclusions(conn):
        out.append({"company": e["company"], "title": e["title"], "kind": e["kind"],
                    "note": e["note"], "id": e["id"]})
    for r in conn.execute(
            "SELECT s.company, s.title, s.batch_id FROM shown s"
            " WHERE s.status='shown'"):
        out.append({"company": r["company"], "title": r["title"], "kind": "pending",
                    "note": "batch %d" % r["batch_id"]})
    return out


# --------------------------------------------------------------------------
# verification cache (filled in step 5)

def get_verdict(conn, page_hash, verifier):
    row = conn.execute("SELECT verdict FROM verdicts WHERE page_hash=? AND verifier=?",
                       (page_hash, verifier)).fetchone()
    return json.loads(row["verdict"]) if row else None


def put_verdict(conn, page_hash, verifier, verdict, url=None, now=None):
    with _tx(conn):
        conn.execute("INSERT INTO verdicts(page_hash, verifier, url, verdict, created_at)"
                     " VALUES (?,?,?,?,?) ON CONFLICT(page_hash, verifier) DO UPDATE"
                     " SET verdict=excluded.verdict, url=excluded.url,"
                     " created_at=excluded.created_at",
                     (page_hash, verifier, url, json.dumps(verdict, sort_keys=True),
                      _now(now)))

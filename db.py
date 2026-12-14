"""
db.py: every function that touches the database lives here.

We use SQLite: the whole database is one file (movielog.db), and Python
has the sqlite3 module built in, so there's nothing to install.

Key idea: the rest of the app never writes SQL. It just calls these functions.

Lists (genres, cast, keywords) can't go in a SQLite column directly,
so store them as JSON text with json.dumps() and turn them back with json.loads().
"""

import json
import os
import sqlite3

# The folder this file is in. Building paths from it means the database and
# schema.sql are found no matter which folder you start the app from.
HERE = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(HERE, "movielog.db")

BUCKET_RANGES = {"loved": (7.0, 10.0), "fine": (4.0, 7.0), "disliked": (0.0, 4.0)}
BUCKET_ORDER = ["loved", "fine", "disliked"]

def backup_database(destination):
    """
    Copy the whole database to `destination` (a file path), safely, even
    while the site is running. SQLite's own backup copies a consistent
    snapshot; a plain file copy could catch it halfway through a write.
    """
    source = get_connection()
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def get_connection():
    """
    Open the database and return the connection. (Already done for you.)
    row_factory makes each row act like a dictionary: row["title"]
    """
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    # SQLite ignores FOREIGN KEY rules unless you switch them on, every time
    # you connect. With this on, ON DELETE CASCADE works in the new tables.
    conn.execute("PRAGMA foreign_keys = ON")
    # Deleted rows are overwritten with zeros, instead of lingering in unused
    # parts of the file (and in backups). The Privacy page promises deleted
    # accounts are really gone.
    conn.execute("PRAGMA secure_delete = ON")
    return conn


# -----------------------------------------------------------------------------
# Migrations: numbered changes to the database, run in order, each only once.
#
# schema.sql can only create tables that don't exist yet. A migration can also
# change tables that already exist (like adding a column), without wiping data.
# SQLite keeps a number in the database file called "user_version". It starts
# at 0. After migration 1 runs it's 1, and so on, so we know what has run.
#
# To change the database later: add a new string to the END of this list.
# Never edit or reorder one that has already run.
# -----------------------------------------------------------------------------
MIGRATIONS = [
    # Migration 1: TMDB cache, so we don't ask TMDB for the same list over and over
    """
    CREATE TABLE IF NOT EXISTS tmdb_cache (
        cache_key   TEXT PRIMARY KEY,      -- e.g. "trending:week"
        data_json   TEXT NOT NULL,         -- the saved TMDB results as JSON text
        fetched_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,

    # Migration 2 (Phase B): profile + privacy settings on users, timestamps on log entries
    """
    ALTER TABLE users ADD COLUMN avatar              TEXT    NOT NULL DEFAULT 'mochi';
    ALTER TABLE users ADD COLUMN avatar_color        TEXT    NOT NULL DEFAULT '#f6c6d3';
    ALTER TABLE users ADD COLUMN is_private          INTEGER NOT NULL DEFAULT 0;  -- 0 = public
    ALTER TABLE users ADD COLUMN show_log            INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE users ADD COLUMN show_ratings        INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE users ADD COLUMN show_watchlist      INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE users ADD COLUMN created_at          TEXT;
    ALTER TABLE users ADD COLUMN age_confirmed_at    TEXT;
    ALTER TABLE users ADD COLUMN username_changed_at TEXT;
    ALTER TABLE users ADD COLUMN seen_privacy_notice INTEGER NOT NULL DEFAULT 0;

    -- Accounts that already exist start PRIVATE: they were made when the site
    -- was "just me", so their logs must not suddenly become public.
    -- (New accounts get the default above: public.)
    UPDATE users SET is_private = 1;
    -- We don't know when existing accounts really joined, so use today
    UPDATE users SET created_at = CURRENT_TIMESTAMP;

    -- Usernames are unique no matter the capital letters ("Alice" = "alice")
    CREATE UNIQUE INDEX idx_users_username_nocase ON users(username COLLATE NOCASE);

    -- Timestamps on log entries (profiles now, the feed later).
    -- NULLIF turns an empty date_watched ('') into NULL, so COALESCE then
    -- falls back to now.
    ALTER TABLE log_entries ADD COLUMN created_at TEXT;
    ALTER TABLE log_entries ADD COLUMN updated_at TEXT;
    UPDATE log_entries
       SET created_at = COALESCE(NULLIF(date_watched, ''), CURRENT_TIMESTAMP),
           updated_at = COALESCE(NULLIF(date_watched, ''), CURRENT_TIMESTAMP);
    """,

    # Migration 3 (Phase C): follows + blocks.
    # ON DELETE CASCADE: when a user is deleted, their follows and blocks go too.
    # CHECK: nobody can follow or block themselves.
    """
    CREATE TABLE follows (
        follower_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        followed_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        status       TEXT    NOT NULL DEFAULT 'accepted',  -- 'pending' or 'accepted'
        created_at   TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (follower_id, followed_id),
        CHECK (follower_id != followed_id)
    );
    CREATE INDEX idx_follows_followed ON follows(followed_id, status);

    CREATE TABLE blocks (
        blocker_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        blocked_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (blocker_id, blocked_id),
        CHECK (blocker_id != blocked_id)
    );

    -- Speeds up "movies we both logged" for the match score
    CREATE INDEX idx_log_user_tmdb ON log_entries(user_id, tmdb_id);
    """,

    # Migration 4 (Phase C): who the match card shows with.
    # 0 = anyone who can see your rankings (the default), 1 = friends only.
    """
    ALTER TABLE users ADD COLUMN match_friends_only INTEGER NOT NULL DEFAULT 0;
    """,

    # Migration 5 (Phase D): reviews, bios and safety tools
    """
    ALTER TABLE log_entries ADD COLUMN review       TEXT;
    ALTER TABLE log_entries ADD COLUMN has_spoilers INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE log_entries ADD COLUMN hidden_at    TEXT;   -- set by an admin

    ALTER TABLE users ADD COLUMN bio       TEXT;
    ALTER TABLE users ADD COLUMN is_admin  INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE users ADD COLUMN banned_at TEXT;

    CREATE TABLE reports (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        reporter_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        target_type  TEXT    NOT NULL,      -- 'review', 'comment', 'user'
        target_id    INTEGER NOT NULL,
        reason       TEXT    NOT NULL,
        details      TEXT,
        status       TEXT    NOT NULL DEFAULT 'open',  -- 'open', 'hidden', 'dismissed'
        created_at   TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        resolved_at  TEXT,
        UNIQUE (reporter_id, target_type, target_id)
    );
    CREATE INDEX idx_reports_status ON reports(status, created_at);

    CREATE TABLE rate_events (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        actor       TEXT NOT NULL,      -- 'user:12' or 'ip:1.2.3.4'
        action      TEXT NOT NULL,      -- 'comment', 'follow', 'signup', ...
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX idx_rate_events ON rate_events(actor, action, created_at);
    """,

    # Migration 6 (Phase D): the movie someone is in the middle of ranking.
    # It used to wait in the login cookie, but browsers drop cookies over
    # about 4 KB, and a long review or notes could go over that.
    # One row per user (user_id is the key): a new log replaces the old one.
    """
    CREATE TABLE pending_logs (
        user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        data        TEXT    NOT NULL,            -- the movie dict, as JSON
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,

    # Migration 7 (Phase D): an admin can hide a bio (hidden, not deleted)
    """
    ALTER TABLE users ADD COLUMN bio_hidden_at TEXT;
    """,

    # Migration 8 (Phase D): an uploaded profile photo (the file's name in
    # uploads/avatars/), and an admin's hide for it
    """
    ALTER TABLE users ADD COLUMN photo TEXT;
    ALTER TABLE users ADD COLUMN photo_hidden_at TEXT;
    """,

    # Migration 9 (Phase D): remembers "this person's review of this movie was
    # hidden by an admin", so deleting the movie and logging it again can't
    # bring a hidden review back. Removed when an admin restores the review.
    """
    CREATE TABLE review_holds (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        tmdb_id     INTEGER NOT NULL,
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, tmdb_id)
    );
    """,

    # Migration 10 (Phase E): likes, comments and notifications.
    # A "post" is just a log entry, so these all point at log_entries.
    """
    CREATE TABLE likes (
        user_id     INTEGER NOT NULL REFERENCES users(id)       ON DELETE CASCADE,
        entry_id    INTEGER NOT NULL REFERENCES log_entries(id) ON DELETE CASCADE,
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, entry_id)          -- one like per person per post
    );
    CREATE INDEX idx_likes_entry ON likes(entry_id);

    CREATE TABLE comments (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        entry_id    INTEGER NOT NULL REFERENCES log_entries(id) ON DELETE CASCADE,
        user_id     INTEGER NOT NULL REFERENCES users(id)       ON DELETE CASCADE,
        body        TEXT    NOT NULL,
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        hidden_at   TEXT
    );
    CREATE INDEX idx_comments_entry ON comments(entry_id, created_at);

    CREATE TABLE notifications (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,   -- who receives it
        actor_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,   -- who did it
        kind        TEXT    NOT NULL,  -- follow, follow_request, request_approved, like, comment
        entry_id    INTEGER REFERENCES log_entries(id) ON DELETE CASCADE,
        comment_id  INTEGER REFERENCES comments(id)    ON DELETE CASCADE,
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        read_at     TEXT
    );
    CREATE INDEX idx_notifications_user ON notifications(user_id, read_at, created_at);

    -- Speeds up the feed: recent posts per user
    CREATE INDEX idx_log_user_updated ON log_entries(user_id, updated_at);
    """,

    # Migration 11 (Phase E, changed): posts are their own thing now
    # (Instagram-style: a movie, a caption, up to 4 photos), not log entries.
    # likes / comments / notifications are rebuilt to point at posts. They
    # were empty on the real database when this changed, so nothing is lost.
    """
    DROP TABLE notifications;
    DROP TABLE comments;
    DROP TABLE likes;
    DELETE FROM reports WHERE target_type = 'comment';
    DROP INDEX IF EXISTS idx_log_user_updated;

    CREATE TABLE posts (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        tmdb_id      INTEGER NOT NULL,
        title        TEXT    NOT NULL,
        year         TEXT,
        poster_path  TEXT,
        caption      TEXT,
        has_spoilers INTEGER NOT NULL DEFAULT 0,
        created_at   TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        hidden_at    TEXT
    );
    CREATE INDEX idx_posts_user ON posts(user_id, created_at);

    CREATE TABLE post_photos (
        post_id   INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
        position  INTEGER NOT NULL,            -- 0 = first photo
        name      TEXT    NOT NULL UNIQUE,     -- file name in uploads/posts/
        PRIMARY KEY (post_id, position)
    );

    CREATE TABLE likes (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, post_id)           -- one like per person per post
    );
    CREATE INDEX idx_likes_post ON likes(post_id);

    CREATE TABLE comments (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        body        TEXT    NOT NULL,
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        hidden_at   TEXT
    );
    CREATE INDEX idx_comments_post ON comments(post_id, created_at);

    CREATE TABLE notifications (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,   -- who receives it
        actor_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,   -- who did it
        kind        TEXT    NOT NULL,  -- follow, follow_request, request_approved, like, comment
        post_id     INTEGER REFERENCES posts(id)    ON DELETE CASCADE,
        comment_id  INTEGER REFERENCES comments(id) ON DELETE CASCADE,
        created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
        read_at     TEXT
    );
    CREATE INDEX idx_notifications_user ON notifications(user_id, read_at, created_at);
    """,
]


def check_usernames_differ_by_more_than_capitals(conn):
    """
    Migration 2 makes usernames unique ignoring capitals. If two existing
    users are e.g. "Alice" and "alice", that would fail, so stop first with a
    message that says which names to fix (rename one of each pair by hand).
    """
    clashes = conn.execute(
        "SELECT group_concat(username, ' / ') FROM users"
        " GROUP BY lower(username) HAVING COUNT(*) > 1"
    ).fetchall()
    if clashes:
        names = "; ".join(row[0] for row in clashes)
        raise RuntimeError(
            "Migration 2 can't run: these usernames differ only by capital "
            f"letters: {names}. Rename one of each before starting the site."
        )


def run_migrations(conn):
    """Run every migration that hasn't run on this database yet."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, sql in enumerate(MIGRATIONS, start=1):
        if number <= version:
            continue  # already done on this database
        if number == 2:
            check_usernames_differ_by_more_than_capitals(conn)
        # BEGIN ... COMMIT makes the migration all-or-nothing: if anything
        # fails, none of it is saved and user_version stays the same.
        # PRAGMA can't use ? placeholders, but `number` is our own counter,
        # never user input, so putting it in the string is safe here.
        try:
            conn.executescript(
                f"BEGIN; {sql} PRAGMA user_version = {number}; COMMIT;"
            )
        except Exception:
            conn.rollback()
            raise


def init_db():
    """
    Create the tables by running schema.sql, then run any new migrations.
    Safe to run more than once.
    """
    with open(os.path.join(HERE, "schema.sql")) as f:
        schema = f.read()
    conn = get_connection()
    try:
        conn.executescript(schema)
        conn.commit()
        run_migrations(conn)
    finally:
        conn.close()  # "finally" runs even if a migration fails


# -----------------------------------------------------------------------------
# TMDB cache
# -----------------------------------------------------------------------------

def get_cached(cache_key, max_age_hours):
    """
    Return the saved data for cache_key, or None if there isn't any or it's
    older than max_age_hours. (fetched_at is in UTC, like datetime('now').)
    """
    conn = get_connection()
    row = conn.execute(
        "SELECT data_json FROM tmdb_cache"
        " WHERE cache_key = ? AND fetched_at >= datetime('now', ?)",
        (cache_key, f"-{max_age_hours} hours"),
    ).fetchone()
    conn.close()
    if row is None:
        return None
    return json.loads(row["data_json"])


def save_cache(cache_key, data):
    """Save data (a list or dict) under cache_key, replacing any older copy."""
    conn = get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO tmdb_cache (cache_key, data_json, fetched_at)"
        " VALUES (?, ?, CURRENT_TIMESTAMP)",
        (cache_key, json.dumps(data)),
    )
    conn.commit()
    conn.close()

def score_for(bucket, position, count):
    """
    Return the score out of 10 for a movie at 'position' in a bucket of 'count'movies.
    Posiiton 0 (best) gets bucket's highest score, and each lower position
    gets little less. Round to 1 decimal. 
    """
    low, high = BUCKET_RANGES[bucket]

    score = high - (high - low) * position / count

    return round(score, 1)


# =============================================================================
# PART 16: Users
# =============================================================================

def create_user(username, password_hash, age_confirmed=False):
    """
    Insert a new user and return their new id.
    age_confirmed=True (they ticked "I'm 13 or older" at sign-up) saves the
    date and time they confirmed it in age_confirmed_at.

    Hints:
      - Use ? placeholders, NEVER f-strings, to put values into SQL:
            conn.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)",
                         (username, password_hash))
        (Placeholders protect against "SQL injection" attacks. Worth looking up!)
      - cursor.lastrowid gives the new id.
      - Remember conn.commit() after any change, then conn.close().
    """
    conn = get_connection()
    try:
        # CASE WHEN ? THEN ... END: "now" if age_confirmed is true, else empty (NULL)
        # seen_privacy_notice = 1: the "we made your account private" notice
        # is only for accounts that existed before Phase B, not new ones
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, created_at, age_confirmed_at,"
            " seen_privacy_notice)"
            " VALUES (?, ?, CURRENT_TIMESTAMP, CASE WHEN ? THEN CURRENT_TIMESTAMP END, 1)",
            (username, password_hash, int(age_confirmed))
        )
        conn.commit()
        return cur.lastrowid
    finally:
        # Always close, even if the INSERT fails (e.g. the username is taken).
        # A connection left open mid-save keeps the database locked.
        conn.close()


def get_user_by_username(username):
    """
    Return the user row (acts like a dict with id, username, password_hash, ...)
    or None if no user has that username. Capital letters don't matter:
    "Alice" finds "alice", matching the unique index from migration 2.
    """
    conn = get_connection()
    row = conn.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE",
                       (username,)).fetchone()
    conn.close()
    return row


def get_user_by_id(user_id):
    """Return the user row for this id, or None if there's no such user."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return row


# =============================================================================
# PHASE B: Privacy
# =============================================================================

# The parts of an account that can be shown to other people.
# Private notes are NEVER shared, so they're deliberately not in this list.
VIEWABLE = {"profile", "log", "ratings", "watchlist", "follows", "bio", "posts"}


def can_view(viewer_id, owner_id, what):
    """
    THE one place that decides: may this viewer see this part of the owner's
    account? Every profile page, feed, comment and match route must ask this
    function, instead of checking privacy on its own.

      viewer_id: the logged-in user's id, or None for a logged-out visitor
      owner_id:  whose account it is
      what:      "profile"   (username, avatar and counts)
                 "log"       (their rankings)
                 "ratings"   (their own 1-10 ratings)
                 "watchlist"
                 "follows"   (their followers + following lists)
                 "bio"       (their short bio)
                 "posts"     (the posts they made: movie, caption, photos)

    Returns True or False.
    """
    if what not in VIEWABLE:
        # A typo like "watchlsit" must never quietly mean "yes": stop loudly
        raise ValueError(f"can_view doesn't know about {what!r}")

    owner = get_user_by_id(owner_id)
    if owner is None:
        return False

    # You can always see all of your own account
    if viewer_id == owner_id:
        return True

    # A banned account is hidden from everyone (only the admin page shows it)
    if owner["banned_at"]:
        return False

    # A block (either way round) hides EVERYTHING, even the name
    if viewer_id is not None and is_blocked_between(viewer_id, owner_id):
        return False

    # Name, avatar and counts are visible to everyone else, even on private
    # accounts (so people know who it is)
    if what == "profile":
        return True

    # Private account: only approved followers get past this point
    if owner["is_private"]:
        if viewer_id is None or follow_status(viewer_id, owner_id) != "accepted":
            return False

    # Followers/following lists, the bio and posts have no switch: they follow
    # the account's privacy (a private profile shows only name, avatar and counts)
    if what in ("follows", "bio", "posts"):
        return True

    # Public account: follow the owner's switches.
    # Ratings live inside the log, so they also need the log to be shown.
    if what == "ratings":
        return bool(owner["show_log"] and owner["show_ratings"])
    return bool(owner[f"show_{what}"])


def update_privacy(user_id, is_private, show_log, show_ratings, show_watchlist):
    """
    Save a user's privacy settings (the switches on the Settings page).
    Each value is True/False; SQLite stores them as 1/0.
    """
    conn = get_connection()
    conn.execute(
        "UPDATE users SET is_private = ?, show_log = ?, show_ratings = ?, show_watchlist = ?"
        " WHERE id = ?",
        (int(is_private), int(show_log), int(show_ratings), int(show_watchlist), user_id),
    )
    if not is_private:
        # Now public: anyone may follow, so approve everyone who was waiting
        waiting = [r["follower_id"] for r in conn.execute(
            "SELECT follower_id FROM follows WHERE followed_id = ? AND status = 'pending'",
            (user_id,))]
        conn.execute("UPDATE follows SET status = 'accepted'"
                     " WHERE followed_id = ? AND status = 'pending'", (user_id,))
        # Those requests are dealt with: clear them from the notifications
        conn.execute("DELETE FROM notifications WHERE user_id = ? AND kind = 'follow_request'",
                     (user_id,))
    conn.commit()
    conn.close()
    if not is_private:
        for follower_id in waiting:     # tell each of them they're in
            notify(follower_id, user_id, "request_approved")


def update_match_setting(user_id, friends_only):
    """Save who the match card shows with: True = friends only, False = anyone."""
    conn = get_connection()
    conn.execute("UPDATE users SET match_friends_only = ? WHERE id = ?",
                 (int(friends_only), user_id))
    conn.commit()
    conn.close()


def can_see_match(viewer_id, owner_id):
    """
    May the match card between these two people be shown?
      - Both must be able to see each other's rankings (can_view "log"),
        which also rules out blocks and logged-out visitors.
      - If EITHER person chose "friends only", they must follow each other.
        (The card shows both people's taste, so both choices count.)
    """
    if viewer_id is None or viewer_id == owner_id:
        return False
    if not (can_view(viewer_id, owner_id, "log") and can_view(owner_id, viewer_id, "log")):
        return False
    viewer, owner = get_user_by_id(viewer_id), get_user_by_id(owner_id)
    if viewer["match_friends_only"] or owner["match_friends_only"]:
        return are_friends(viewer_id, owner_id)
    return True


def mark_privacy_notice_seen(user_id):
    """Remember that this user dismissed the one-time privacy notice."""
    conn = get_connection()
    conn.execute("UPDATE users SET seen_privacy_notice = 1 WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()


def update_avatar(user_id, avatar, avatar_color):
    """Save a user's avatar choice (a name like "mochi") and its background color."""
    conn = get_connection()
    conn.execute("UPDATE users SET avatar = ?, avatar_color = ? WHERE id = ?",
                 (avatar, avatar_color, user_id))
    conn.commit()
    conn.close()


def can_change_username(user_id):
    """
    True if this user may change their username now: they never have, or
    their last change was at least 30 days ago.
    """
    conn = get_connection()
    row = conn.execute(
        "SELECT 1 FROM users WHERE id = ?"
        " AND (username_changed_at IS NULL"
        "      OR username_changed_at <= datetime('now', '-30 days'))",
        (user_id,),
    ).fetchone()
    conn.close()
    return row is not None


def change_username(user_id, new_username):
    """
    Give the user a new username and remember when it changed.
    Raises sqlite3.IntegrityError if the name is taken (any capitals).
    """
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE users SET username = ?, username_changed_at = CURRENT_TIMESTAMP"
            " WHERE id = ?",
            (new_username, user_id),
        )
        conn.commit()
    finally:
        conn.close()


def delete_user(user_id):
    """
    Delete a user and EVERYTHING that belongs to them, all at once.

    log_entries and watchlist were made before foreign keys were switched on,
    so they can't use ON DELETE CASCADE: we delete their rows by hand first.
    (With foreign keys on, deleting the user first would be refused while
    their rows still point at them.) Tables made from Phase C on use CASCADE,
    so their rows disappear by themselves when the user row goes.

    "with conn:" makes all the DELETEs one all-or-nothing transaction:
    if any of them fails, none of them happen.
    """
    conn = get_connection()
    try:
        with conn:
            # Reports ABOUT this user or their reviews point at ids, not with
            # a foreign key, so remove those by hand too. (Reports they MADE
            # go by themselves: reporter_id uses ON DELETE CASCADE.)
            conn.execute("DELETE FROM reports WHERE (target_type = 'user' AND target_id = ?)"
                         " OR (target_type = 'review' AND target_id IN"
                         "     (SELECT id FROM log_entries WHERE user_id = ?))",
                         (user_id, user_id))
            # Reports about their posts, comments they wrote, and comments on their posts
            conn.execute("DELETE FROM reports WHERE (target_type = 'post' AND target_id IN"
                         "     (SELECT id FROM posts WHERE user_id = ?))"
                         " OR (target_type = 'comment' AND target_id IN"
                         "     (SELECT id FROM comments WHERE user_id = ? OR post_id IN"
                         "       (SELECT id FROM posts WHERE user_id = ?)))",
                         (user_id, user_id, user_id))
            # Their posts (and the likes, comments and notifications on them),
            # likes, comments and notifications all go by CASCADE with the user.
            # (The route deletes their photo FILES: get_user_post_photos first.)
            conn.execute("DELETE FROM log_entries WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM watchlist WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    finally:
        conn.close()


# =============================================================================
# PHASE C: Following
# =============================================================================
# A row in `follows` means follower_id follows followed_id.
#   status 'accepted' = really following
#   status 'pending'  = a request, waiting for a private account to approve
# "Friends" = two people who follow each other (both accepted).

def follow(follower_id, followed_id):
    """
    follower_id starts following followed_id.
    Returns the new status: 'accepted' (public account), 'pending' (private
    account: a request), or None if it isn't allowed (yourself, a block, or
    a user that doesn't exist). Following again changes nothing.
    """
    if follower_id == followed_id or is_blocked_between(follower_id, followed_id):
        return None
    target = get_user_by_id(followed_id)
    if target is None:
        return None
    status = "pending" if target["is_private"] else "accepted"
    conn = get_connection()
    # OR IGNORE: if they already follow (or already asked), keep that row
    cur = conn.execute("INSERT OR IGNORE INTO follows (follower_id, followed_id, status)"
                       " VALUES (?, ?, ?)", (follower_id, followed_id, status))
    conn.commit()
    conn.close()
    if cur.rowcount == 1:   # a NEW follow or request: tell them
        notify(followed_id, follower_id, "follow" if status == "accepted" else "follow_request")
    return follow_status(follower_id, followed_id)


def unfollow(follower_id, followed_id):
    """Stop following (or cancel a request that's still waiting)."""
    conn = get_connection()
    conn.execute("DELETE FROM follows WHERE follower_id = ? AND followed_id = ?",
                 (follower_id, followed_id))
    # A cancelled request shouldn't still sit in their notifications
    conn.execute("DELETE FROM notifications WHERE user_id = ? AND actor_id = ?"
                 " AND kind = 'follow_request'", (followed_id, follower_id))
    conn.commit()
    conn.close()


def follow_status(follower_id, followed_id):
    """'accepted', 'pending', or None if follower_id doesn't follow followed_id."""
    conn = get_connection()
    row = conn.execute("SELECT status FROM follows WHERE follower_id = ? AND followed_id = ?",
                       (follower_id, followed_id)).fetchone()
    conn.close()
    return row["status"] if row else None


def approve_request(owner_id, follower_id):
    """The owner of a private account says yes to a follow request."""
    conn = get_connection()
    cur = conn.execute("UPDATE follows SET status = 'accepted'"
                       " WHERE follower_id = ? AND followed_id = ? AND status = 'pending'",
                       (follower_id, owner_id))
    # The request is dealt with, so it leaves the owner's notifications
    conn.execute("DELETE FROM notifications WHERE user_id = ? AND actor_id = ?"
                 " AND kind = 'follow_request'", (owner_id, follower_id))
    conn.commit()
    conn.close()
    if cur.rowcount == 1:
        notify(follower_id, owner_id, "request_approved")


def decline_request(owner_id, follower_id):
    """The owner says no: the request is removed (they aren't told)."""
    conn = get_connection()
    conn.execute("DELETE FROM follows"
                 " WHERE follower_id = ? AND followed_id = ? AND status = 'pending'",
                 (follower_id, owner_id))
    conn.execute("DELETE FROM notifications WHERE user_id = ? AND actor_id = ?"
                 " AND kind = 'follow_request'", (owner_id, follower_id))
    conn.commit()
    conn.close()


def get_follow_requests(owner_id):
    """Users waiting for owner_id to approve them, oldest request first."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT users.* FROM follows JOIN users ON users.id = follows.follower_id"
        " WHERE follows.followed_id = ? AND follows.status = 'pending'"
        "   AND users.banned_at IS NULL"
        " ORDER BY follows.created_at", (owner_id,)).fetchall()
    conn.close()
    return rows


def count_follow_requests(owner_id):
    """How many follow requests are waiting for owner_id (shown in the nav)."""
    conn = get_connection()
    n = conn.execute("SELECT COUNT(*) FROM follows JOIN users ON users.id = follows.follower_id"
                     " WHERE followed_id = ? AND status = 'pending' AND users.banned_at IS NULL",
                     (owner_id,)).fetchone()[0]
    conn.close()
    return n


def get_followers(user_id):
    """Users who follow user_id (accepted only), A to Z."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT users.* FROM follows JOIN users ON users.id = follows.follower_id"
        " WHERE follows.followed_id = ? AND follows.status = 'accepted'"
        " ORDER BY users.username COLLATE NOCASE", (user_id,)).fetchall()
    conn.close()
    return rows


def get_following(user_id):
    """Users that user_id follows (accepted only), A to Z."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT users.* FROM follows JOIN users ON users.id = follows.followed_id"
        " WHERE follows.follower_id = ? AND follows.status = 'accepted'"
        " ORDER BY users.username COLLATE NOCASE", (user_id,)).fetchall()
    conn.close()
    return rows


def count_followers(user_id):
    conn = get_connection()
    # Banned accounts don't count (they're hidden everywhere)
    n = conn.execute("SELECT COUNT(*) FROM follows JOIN users ON users.id = follows.follower_id"
                     " WHERE followed_id = ? AND status = 'accepted' AND users.banned_at IS NULL",
                     (user_id,)).fetchone()[0]
    conn.close()
    return n


def count_following(user_id):
    conn = get_connection()
    n = conn.execute("SELECT COUNT(*) FROM follows JOIN users ON users.id = follows.followed_id"
                     " WHERE follower_id = ? AND status = 'accepted' AND users.banned_at IS NULL",
                     (user_id,)).fetchone()[0]
    conn.close()
    return n


def are_friends(a_id, b_id):
    """True if a and b follow each other."""
    return (follow_status(a_id, b_id) == "accepted"
            and follow_status(b_id, a_id) == "accepted")


def search_users(query, viewer_id=None, limit=12):
    """
    Find people whose username contains `query` (capitals don't matter).
    Names that START with it come first, then A to Z.
    Anyone with a block between them and the viewer is left out, so a
    blocked person can never find you (and you won't see them).
    """
    query = query.strip()
    if not query:
        return []
    # In LIKE, % and _ are wildcards. Put a \ in front of any the person
    # typed, so "a_b" means the letters a, _, b (usernames may contain _).
    safe = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM users"
        " WHERE username LIKE ? ESCAPE '\\' AND banned_at IS NULL"
        "   AND id NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = ?"
        "                  UNION SELECT blocker_id FROM blocks WHERE blocked_id = ?)"
        " ORDER BY (username LIKE ? ESCAPE '\\') DESC, username COLLATE NOCASE"
        " LIMIT ?",
        (f"%{safe}%", viewer_id, viewer_id, f"{safe}%", limit)).fetchall()
    conn.close()
    return rows


# =============================================================================
# PHASE C: Blocking
# =============================================================================
# A block is silent: the blocked person isn't told. Each person is hidden
# from the other everywhere (can_view says no to everything, both ways).

def block(blocker_id, blocked_id):
    """
    blocker_id blocks blocked_id. Also removes follows and requests in BOTH
    directions, all in one all-or-nothing transaction.
    """
    if blocker_id == blocked_id:
        return
    conn = get_connection()
    try:
        with conn:
            conn.execute("INSERT OR IGNORE INTO blocks (blocker_id, blocked_id) VALUES (?, ?)",
                         (blocker_id, blocked_id))
            conn.execute("DELETE FROM follows WHERE (follower_id = ? AND followed_id = ?)"
                         " OR (follower_id = ? AND followed_id = ?)",
                         (blocker_id, blocked_id, blocked_id, blocker_id))
            # Old notifications between them go too, so an unblock can't bring them back
            conn.execute("DELETE FROM notifications WHERE (user_id = ? AND actor_id = ?)"
                         " OR (user_id = ? AND actor_id = ?)",
                         (blocker_id, blocked_id, blocked_id, blocker_id))
    finally:
        conn.close()


def unblock(blocker_id, blocked_id):
    """Remove a block. (Follows that the block removed don't come back.)"""
    conn = get_connection()
    conn.execute("DELETE FROM blocks WHERE blocker_id = ? AND blocked_id = ?",
                 (blocker_id, blocked_id))
    conn.commit()
    conn.close()


def is_blocked_between(a_id, b_id):
    """True if either person has blocked the other."""
    conn = get_connection()
    row = conn.execute("SELECT 1 FROM blocks WHERE (blocker_id = ? AND blocked_id = ?)"
                       " OR (blocker_id = ? AND blocked_id = ?)",
                       (a_id, b_id, b_id, a_id)).fetchone()
    conn.close()
    return row is not None


def has_blocked(blocker_id, blocked_id):
    """True if blocker_id blocked blocked_id (one direction only: for the Unblock button)."""
    conn = get_connection()
    row = conn.execute("SELECT 1 FROM blocks WHERE blocker_id = ? AND blocked_id = ?",
                       (blocker_id, blocked_id)).fetchone()
    conn.close()
    return row is not None


def get_blocked(blocker_id):
    """Users that blocker_id has blocked, A to Z (the block list in Settings)."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT users.* FROM blocks JOIN users ON users.id = blocks.blocked_id"
        " WHERE blocks.blocker_id = ? ORDER BY users.username COLLATE NOCASE",
        (blocker_id,)).fetchall()
    conn.close()
    return rows


# =============================================================================
# PHASE D: Admins, bans, reports and hiding
# =============================================================================

REPORT_TYPES = {"review", "comment", "post", "user"}
REPORT_REASONS = {
    "spam": "Spam",
    "harassment": "Harassment",
    "hateful": "Hateful content",
    "spoilers": "Spoilers not tagged",
    "other": "Other",
}


def set_admin(username, is_admin=True):
    """
    Make someone an admin (or not). There's no admin signup page on purpose:
    this is only run from the terminal (hard part 11).
    Returns True if the user exists.
    """
    conn = get_connection()
    cur = conn.execute("UPDATE users SET is_admin = ? WHERE username = ? COLLATE NOCASE",
                       (int(is_admin), username))
    conn.commit()
    conn.close()
    return cur.rowcount == 1


def is_admin(user_id):
    user = get_user_by_id(user_id) if user_id else None
    return bool(user and user["is_admin"])


def ban_user(user_id):
    """
    Ban someone: they can't log in, and can_view hides them and everything
    they made. Nothing is deleted, so unban_user can bring it all back.
    """
    conn = get_connection()
    conn.execute("UPDATE users SET banned_at = CURRENT_TIMESTAMP"
                 " WHERE id = ? AND banned_at IS NULL", (user_id,))
    conn.commit()
    conn.close()


def unban_user(user_id):
    conn = get_connection()
    conn.execute("UPDATE users SET banned_at = NULL WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()


def get_banned_users():
    """Everyone who's banned, most recent first (for the admin page)."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM users WHERE banned_at IS NOT NULL"
                        " ORDER BY banned_at DESC").fetchall()
    conn.close()
    return rows


def get_entry_by_id(entry_id):
    """One log entry by its own id (any user), or None. Used for reported reviews."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM log_entries WHERE id = ?", (entry_id,)).fetchone()
    conn.close()
    return row


def report(reporter_id, target_type, target_id, reason, details=""):
    """
    Report something. Returns True if the report was saved, False if it
    wasn't allowed (unknown type or reason, reporting yourself) or this
    person already reported this item (one report per person per item).
    """
    if target_type not in REPORT_TYPES or reason not in REPORT_REASONS:
        return False
    if target_type == "user" and target_id == reporter_id:
        return False
    details = (details or "").strip()[:500] or None
    conn = get_connection()
    # OR IGNORE: the UNIQUE rule turns a second report into "nothing happens"
    cur = conn.execute(
        "INSERT OR IGNORE INTO reports (reporter_id, target_type, target_id, reason, details)"
        " VALUES (?, ?, ?, ?, ?)", (reporter_id, target_type, target_id, reason, details))
    conn.commit()
    conn.close()
    return cur.rowcount == 1


def get_open_reports():
    """Open reports for the admin page, oldest first, with the reporter's name."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT reports.*, users.username AS reporter_name FROM reports"
        " JOIN users ON users.id = reports.reporter_id"
        " WHERE reports.status = 'open' ORDER BY reports.created_at, reports.id").fetchall()
    conn.close()
    return rows


def get_report(report_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
    conn.close()
    return row


def resolve_reports(target_type, target_id, status):
    """
    Close every open report about one item: status 'hidden' (the admin hid
    it) or 'dismissed' (nothing wrong). Closing them all at once means the
    admin doesn't see the same item again from each person who reported it.
    """
    if status not in ("hidden", "dismissed"):
        raise ValueError(f"unknown report status: {status!r}")
    conn = get_connection()
    conn.execute("UPDATE reports SET status = ?, resolved_at = CURRENT_TIMESTAMP"
                 " WHERE target_type = ? AND target_id = ? AND status = 'open'",
                 (status, target_type, target_id))
    conn.commit()
    conn.close()


def resolve_reports_about_user(user_id, status):
    """Close open reports about a user, their reviews, posts AND comments (used when banning)."""
    conn = get_connection()
    conn.execute("UPDATE reports SET status = ?, resolved_at = CURRENT_TIMESTAMP"
                 " WHERE status = 'open' AND ((target_type = 'user' AND target_id = ?)"
                 "  OR (target_type = 'review' AND target_id IN"
                 "      (SELECT id FROM log_entries WHERE user_id = ?))"
                 "  OR (target_type = 'comment' AND target_id IN"
                 "      (SELECT id FROM comments WHERE user_id = ?))"
                 "  OR (target_type = 'post' AND target_id IN"
                 "      (SELECT id FROM posts WHERE user_id = ?)))",
                 (status, user_id, user_id, user_id, user_id))
    conn.commit()
    conn.close()


def hide_review(entry_id):
    """An admin hides a review: hidden, not deleted, so it can be restored."""
    conn = get_connection()
    conn.execute("UPDATE log_entries SET hidden_at = CURRENT_TIMESTAMP"
                 " WHERE id = ? AND hidden_at IS NULL", (entry_id,))
    conn.commit()
    conn.close()


BIO_MAX = 160   # characters


def clean_bio(text):
    """One line, trimmed: line breaks become spaces. Empty means no bio (NULL)."""
    text = " ".join((text or "").split())
    return text or None


def update_bio(user_id, bio):
    """
    Save a bio (already checked for length by the page). Like reviews, an
    admin's hide stays in place when the bio is edited.
    """
    conn = get_connection()
    conn.execute("UPDATE users SET bio = ? WHERE id = ?", (clean_bio(bio), user_id))
    conn.commit()
    conn.close()


def set_photo(user_id, name):
    """
    Save the new photo's file name (None removes it). Returns the OLD name,
    so the page can delete the old file. A new photo starts un-hidden.
    """
    conn = get_connection()
    try:
        with conn:
            row = conn.execute("SELECT photo FROM users WHERE id = ?", (user_id,)).fetchone()
            conn.execute("UPDATE users SET photo = ?, photo_hidden_at = NULL WHERE id = ?",
                         (name, user_id))
    finally:
        conn.close()
    return row["photo"] if row else None


def get_user_by_photo(name):
    """Whose photo is this file? (Used before showing it.)"""
    conn = get_connection()
    row = conn.execute("SELECT * FROM users WHERE photo = ?", (name,)).fetchone()
    conn.close()
    return row


def hide_photo(user_id):
    conn = get_connection()
    conn.execute("UPDATE users SET photo_hidden_at = CURRENT_TIMESTAMP"
                 " WHERE id = ? AND photo_hidden_at IS NULL", (user_id,))
    conn.commit()
    conn.close()


def unhide_photo(user_id):
    conn = get_connection()
    conn.execute("UPDATE users SET photo_hidden_at = NULL WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()


def hide_bio(user_id):
    conn = get_connection()
    conn.execute("UPDATE users SET bio_hidden_at = CURRENT_TIMESTAMP"
                 " WHERE id = ? AND bio_hidden_at IS NULL", (user_id,))
    conn.commit()
    conn.close()


def unhide_bio(user_id):
    conn = get_connection()
    conn.execute("UPDATE users SET bio_hidden_at = NULL WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()


def get_hidden_content():
    """Hidden reviews, bios and photos, for the admin page's "Restore" list."""
    conn = get_connection()
    reviews = conn.execute(
        "SELECT log_entries.id, log_entries.title, log_entries.review, log_entries.hidden_at,"
        "       users.username FROM log_entries JOIN users ON users.id = log_entries.user_id"
        " WHERE log_entries.hidden_at IS NOT NULL ORDER BY log_entries.hidden_at DESC").fetchall()
    bios = conn.execute("SELECT * FROM users WHERE bio_hidden_at IS NOT NULL"
                        " ORDER BY bio_hidden_at DESC").fetchall()
    photos = conn.execute("SELECT * FROM users WHERE photo_hidden_at IS NOT NULL"
                          " ORDER BY photo_hidden_at DESC").fetchall()
    comments = conn.execute(
        "SELECT comments.*, users.username FROM comments JOIN users ON users.id = comments.user_id"
        " WHERE comments.hidden_at IS NOT NULL ORDER BY comments.hidden_at DESC").fetchall()
    posts = conn.execute(
        "SELECT posts.*, users.username FROM posts JOIN users ON users.id = posts.user_id"
        " WHERE posts.hidden_at IS NOT NULL ORDER BY posts.hidden_at DESC").fetchall()
    conn.close()
    return {"reviews": reviews, "bios": bios, "photos": photos, "comments": comments,
            "posts": posts}


def unhide_review(entry_id):
    """Restore a hidden review (and forget any hold from an earlier delete)."""
    conn = get_connection()
    conn.execute("DELETE FROM review_holds WHERE (user_id, tmdb_id) ="
                 " (SELECT user_id, tmdb_id FROM log_entries WHERE id = ?)", (entry_id,))
    conn.execute("UPDATE log_entries SET hidden_at = NULL WHERE id = ?", (entry_id,))
    conn.commit()
    conn.close()


# =============================================================================
# PHASE D: Rate limits
# =============================================================================
# Each action someone takes is written down in rate_events. Before allowing
# another one, count how many they did recently. Too many = "slow down".

RATE_LIMITS = {
    # action:   (how many, in how many seconds)
    "signup":  (5, 60 * 60),        # 5 signups per IP per hour
    "comment": (10, 60),            # 10 comments per minute
    "review":  (10, 60),            # 10 reviews per minute
    "follow":  (30, 60 * 60),       # 30 follows per hour
    "like":    (60, 60),            # 60 likes per minute
    "report":  (10, 24 * 60 * 60),  # 10 reports per day
    "photo":   (10, 60 * 60),       # 10 photo uploads per hour
    "post":    (20, 60 * 60),       # 20 posts per hour
}


def rate_limit_ok(actor, action):
    """
    actor = "user:12" or "ip:1.2.3.4".  action = a key of RATE_LIMITS.
    Returns True (and writes the action down) if they're under the limit,
    or False if they've done it too often recently (nothing is written).
    """
    limit, seconds = RATE_LIMITS[action]
    conn = get_connection()
    try:
        with conn:
            # IMMEDIATE: take the write lock before counting, so two requests
            # arriving at the same moment can't both squeeze in at the limit
            conn.execute("BEGIN IMMEDIATE")
            # Forget notes older than a day (the Privacy page promises this:
            # sign-up notes include IP addresses)
            conn.execute("DELETE FROM rate_events WHERE created_at < datetime('now', '-1 day')")
            recent = conn.execute(
                "SELECT COUNT(*) FROM rate_events WHERE actor = ? AND action = ?"
                " AND created_at > datetime('now', ?)",
                (actor, action, f"-{seconds} seconds")).fetchone()[0]
            if recent >= limit:
                return False
            conn.execute("INSERT INTO rate_events (actor, action) VALUES (?, ?)",
                         (actor, action))
            return True
    finally:
        conn.close()


def clean_rate_events():
    """Delete rate_events older than a day (every limit is a day or shorter)."""
    conn = get_connection()
    conn.execute("DELETE FROM rate_events WHERE created_at < datetime('now', '-1 day')")
    conn.commit()
    conn.close()


# =============================================================================
# PART 16: Log entries
# =============================================================================

def add_log_entry(user_id, movie):
    """
    Insert one movie into the user's log.
    `movie` is the same dictionary your terminal version builds:
        title, year, rating, date_watched, notes,
        tmdb_id, genres, runtime, cast, director, keywords, poster_path

    Convert the list fields with json.dumps() before inserting.
    """
    conn = get_connection()
    conn.execute(
        "UPDATE log_entries SET position = position + 1 " 
        "WHERE user_id = ? AND bucket = ? AND position >= ?",
        (user_id, movie["bucket"], movie["position"])
    )

    conn.execute(
    "INSERT INTO log_entries (user_id, tmdb_id, title, year, bucket, position, my_rating, "
    "date_watched, notes, runtime, genres, cast_members, director, keywords, poster_path, "
    "review, has_spoilers, created_at, updated_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
    (
        user_id,
        movie["tmdb_id"],
        movie["title"],
        movie["year"],
        movie["bucket"],
        movie["position"],
        movie.get("my_rating"),
        movie["date_watched"],
        movie["notes"],
        movie["runtime"],
        json.dumps(movie["genres"]),
        json.dumps(movie["cast"]),
        movie["director"],
        json.dumps(movie["keywords"]),
        movie["poster_path"],
        # Reviews are optional: older code (and the terminal app) don't send one
        clean_review(movie.get("review")),
        int(bool(movie.get("has_spoilers")) and bool(clean_review(movie.get("review")))),
    )
)
    # Logged again after an admin hid this movie's review? Start hidden too.
    conn.execute(
        "UPDATE log_entries SET hidden_at = CURRENT_TIMESTAMP"
        " WHERE user_id = ? AND tmdb_id = ?"
        "   AND EXISTS (SELECT 1 FROM review_holds WHERE user_id = ? AND tmdb_id = ?)",
        (user_id, movie["tmdb_id"], user_id, movie["tmdb_id"]))
    conn.commit()
    conn.close()


def row_to_movie(row):
    """
    Turn one database row back into a normal movie dictionary:
    dict(row), then json.loads() the genres, cast, and keywords fields.

    Lets recommender code work unchanged!
    """
    movie = dict(row)
    movie["genres"] = json.loads(movie["genres"])
    movie["keywords"] = json.loads(movie["keywords"])
    movie["cast"] = json.loads(movie.pop("cast_members"))
    return movie

def get_bucket(user_id, bucket):
    """
    Return user's movies in one bucket ("loved", "fine", "disliked")
    as movie dictionaries, best first.
    """
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM log_entries WHERE user_id = ? AND bucket = ? ORDER BY position",
        (user_id, bucket)
    ).fetchall()

    conn.close()

    movies = []
    for r in rows:
        movies.append(row_to_movie(r))
    return movies

def get_log(user_id):
    """
    Return a list of movie dictionaries for this user (use row_to_movie on each row),
    newest first (ORDER BY date_watched DESC).
    """
    log = []
    for bucket in BUCKET_ORDER:
        movies = get_bucket(user_id, bucket)
        for movie in movies:
            movie["rating"] = score_for(bucket, movie["position"], len(movies))
        log += movies
    return log


MATCH_MIN_SHARED = 5   # the match only shows once two people share this many movies


def match_from_logs(log_a, log_b):
    """
    Work out how well two people's tastes match, from their two logs
    (lists of movie dicts with "tmdb_id", "bucket" and the live "rating").

    For each movie BOTH logged:  agreement = 1 - |score a - score b| / 10
    Match = average agreement x 100, rounded to a whole number.

    Returns a dict:
      "shared"    how many movies they both logged
      "percent"   the match (0-100), or None if shared < MATCH_MIN_SHARED
      "both"      {"loved": [...], "fine": [...], "disliked": [...]}: movies
                  both put in the same bucket (b's copy), best together first
      "different" movies in different buckets, biggest disagreement first:
                  [{"movie": b's copy, "a_bucket": ..., "b_bucket": ...}]
    """
    a_by_id = {m["tmdb_id"]: m for m in log_a}
    pairs = [(a_by_id[m["tmdb_id"]], m) for m in log_b if m["tmdb_id"] in a_by_id]

    percent = None
    if len(pairs) >= MATCH_MIN_SHARED:
        agreement = sum(1 - abs(a["rating"] - b["rating"]) / 10 for a, b in pairs)
        percent = round(agreement / len(pairs) * 100)

    both = {bucket: [] for bucket in BUCKET_ORDER}
    different = []
    # Highest scores together first (so the best shared favourites lead)
    for a, b in sorted(pairs, key=lambda p: p[0]["rating"] + p[1]["rating"], reverse=True):
        if a["bucket"] == b["bucket"]:
            both[a["bucket"]].append(b)
        else:
            different.append({"movie": b, "gap": abs(a["rating"] - b["rating"]),
                              "a_bucket": a["bucket"], "b_bucket": b["bucket"]})
    different.sort(key=lambda d: d["gap"], reverse=True)
    return {"shared": len(pairs), "percent": percent, "both": both, "different": different}


def match_score(a_id, b_id):
    """match_from_logs() for two users, using their live scores right now."""
    return match_from_logs(get_log(a_id), get_log(b_id))


# =============================================================================
# PHASE D: The movie being ranked ("which did you like more?")
# =============================================================================

def save_pending(user_id, movie):
    """Keep the movie someone is ranking until they finish (replaces any older one)."""
    conn = get_connection()
    conn.execute("INSERT OR REPLACE INTO pending_logs (user_id, data) VALUES (?, ?)",
                 (user_id, json.dumps(movie)))
    conn.commit()
    conn.close()


def get_pending(user_id):
    """The movie being ranked as a dict, or None."""
    conn = get_connection()
    row = conn.execute("SELECT data FROM pending_logs WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return json.loads(row["data"]) if row else None


def clear_pending(user_id):
    conn = get_connection()
    conn.execute("DELETE FROM pending_logs WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


# =============================================================================
# PHASE D: Reviews (shared with others, unlike notes)
# =============================================================================

REVIEW_MAX = 2000   # characters


def clean_review(text):
    """
    Trim spaces; an empty review is saved as NULL (no review).
    Browsers send each line break as two characters (\\r\\n) but count it as
    one in maxlength, so turn them into one (\\n) before measuring.
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def save_review(user_id, entry_id, review, has_spoilers):
    """
    Write, change or remove (empty text) the review on one of YOUR log
    entries. Only touches the entry if it belongs to user_id.
    An admin's hide stays in place when the review is edited, so hiding
    can't be undone just by changing a word.
    Returns True if an entry was updated.
    """
    review = clean_review(review)
    conn = get_connection()
    cur = conn.execute(
        "UPDATE log_entries SET review = ?, has_spoilers = ?, updated_at = CURRENT_TIMESTAMP"
        " WHERE id = ? AND user_id = ?",
        (review, int(bool(has_spoilers) and review is not None), entry_id, user_id))
    conn.commit()
    conn.close()
    return cur.rowcount == 1


def get_movie_reviews(tmdb_id):
    """
    Every visible review of one movie, newest first, with the writer's name
    and avatar. Hidden reviews and banned writers are left out here; the
    page also checks can_view for each writer (privacy and blocks).
    """
    conn = get_connection()
    rows = conn.execute(
        "SELECT log_entries.id, log_entries.user_id, log_entries.review,"
        "       log_entries.has_spoilers, log_entries.bucket, log_entries.updated_at,"
        "       users.username, users.avatar, users.avatar_color,"
        "       users.photo, users.photo_hidden_at"
        " FROM log_entries JOIN users ON users.id = log_entries.user_id"
        " WHERE log_entries.tmdb_id = ? AND log_entries.review IS NOT NULL"
        "   AND log_entries.hidden_at IS NULL AND users.banned_at IS NULL"
        " ORDER BY log_entries.updated_at DESC, log_entries.id DESC",
        (tmdb_id,)).fetchall()
    conn.close()
    return rows


def get_log_entry(user_id, tmdb_id):
    """
    Return this user's entry for a given TMDB movie as a dictionary,
    or None if they haven't logged it. (Used to show "Already logged".)
    """
    for movie in get_log(user_id):
        if movie["tmdb_id"] == tmdb_id:
            return movie
    return None


def delete_log_entry(user_id, entry_id):
    """
    Delete the entry with this id, but only if it belongs to user_id.

    DELETE FROM log_entries WHERE id = ? AND user_id = ?
    """
    conn = get_connection()
    row = conn.execute(
        "SELECT bucket, position, tmdb_id, hidden_at FROM log_entries WHERE id = ? AND user_id = ?",
        (entry_id, user_id)
    ).fetchone()

    if row is None:
        conn.close()
        return

    # A review an admin hid stays hidden if this movie is logged again
    if row["hidden_at"]:
        conn.execute("INSERT OR IGNORE INTO review_holds (user_id, tmdb_id) VALUES (?, ?)",
                     (user_id, row["tmdb_id"]))

    # Reports about this entry's review would point at nothing: remove them.
    # (Posts are separate: deleting a log entry doesn't touch your posts.)
    conn.execute("DELETE FROM reports WHERE target_type = 'review' AND target_id = ?",
                 (entry_id,))
    conn.execute(
    "DELETE FROM log_entries WHERE id = ? AND user_id = ?",
    (entry_id, user_id)
)
    conn.execute(
    "UPDATE log_entries SET position = position - 1 "
    "WHERE user_id = ? AND bucket = ? AND position > ?",
    (user_id, row["bucket"], row["position"])
)
    conn.commit()
    conn.close()

def add_to_watchlist(user_id, movie):
    """Save a movie to the user's watchlist. Does nothing if it's already there."""
    conn = get_connection()
    conn.execute(
        "INSERT OR IGNORE INTO watchlist (user_id, tmdb_id, title, year, poster_path) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, movie["id"], movie["title"], movie["year"], movie["poster_path"])
    )
    conn.commit()
    conn.close()

def remove_from_watchlist(user_id, tmdb_id):
    """Remove a movie from the user's watchlist (if it's there)."""
    conn = get_connection()
    conn.execute(
        "DELETE FROM watchlist WHERE user_id = ? AND tmdb_id = ?",
        (user_id, tmdb_id)
    )

    conn.commit()
    conn.close()

def get_watchlist(user_id):
    """Return the user's watchlist as a list of dictionaries, newest first."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM watchlist WHERE user_id = ? ORDER BY added_on DESC",
        (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def count_log(user_id):
    """How many movies this user has logged (shown on their profile)."""
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) FROM log_entries WHERE user_id = ?",
                         (user_id,)).fetchone()[0]
    conn.close()
    return count


def is_on_watchlist(user_id, tmdb_id):
    """Return True if this movie is on the user's watchlist, otherwise False."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM watchlist WHERE user_id = ? AND tmdb_id = ?",
        (user_id, tmdb_id)
    ).fetchone()

    conn.close()

    return row is not None


# =============================================================================
# PHASE E: Posts (Instagram-style) and the feed
# =============================================================================
# A post is something someone shares on purpose: a movie (required), a
# caption, and up to 4 photos. It's separate from logging/ranking.
# Who may see a post: can_view(viewer, author, "posts") (the account's privacy).

CAPTION_MAX = 1000
POST_PHOTOS_MAX = 4
FEED_PAGE_SIZE = 20


def clean_caption(text):
    """Trim spaces and count each line break once. An empty caption is None."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def create_post(user_id, movie, caption=None, has_spoilers=False, photo_names=()):
    """
    Save a new post and return its id.
      movie:       a dict with tmdb_id, title, year, poster_path
      photo_names: the file names photos.save_post_photo() gave back, in order
    The route checks the caption length and photo count first; these
    ValueErrors are a safety net.
    """
    caption = clean_caption(caption)
    if caption is not None and len(caption) > CAPTION_MAX:
        raise ValueError("caption too long")
    if len(photo_names) > POST_PHOTOS_MAX:
        raise ValueError("too many photos")
    conn = get_connection()
    with conn:
        cur = conn.execute(
            "INSERT INTO posts (user_id, tmdb_id, title, year, poster_path, caption, has_spoilers)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, movie["tmdb_id"], movie["title"], movie.get("year"), movie.get("poster_path"),
             caption, int(bool(has_spoilers) and caption is not None)))
        post_id = cur.lastrowid
        for position, name in enumerate(photo_names):
            conn.execute("INSERT INTO post_photos (post_id, position, name) VALUES (?, ?, ?)",
                         (post_id, position, name))
    conn.close()
    return post_id


# Shared by the feed and the post page. It uses NAMED placeholders (:viewer is
# the viewer's id), which are just as safe as ?. The LEFT JOIN brings in the
# author's log entry for this movie, if they've logged it (else NULLs).
# Counts leave out banned people, hidden comments, and people with a block.
POST_SELECT = (
    "SELECT p.id, p.user_id, p.tmdb_id, p.title, p.year, p.poster_path, p.caption,"
    "       p.has_spoilers, p.created_at,"
    "       u.username, u.avatar, u.avatar_color, u.photo, u.photo_hidden_at,"
    "       e.bucket, e.position, e.my_rating,"
    "       (SELECT COUNT(*) FROM log_entries b"
    "         WHERE b.user_id = p.user_id AND b.bucket = e.bucket) AS bucket_count,"
    "       (SELECT COUNT(*) FROM likes l JOIN users lu ON lu.id = l.user_id"
    "         WHERE l.post_id = p.id AND lu.banned_at IS NULL"
    "           AND NOT EXISTS (SELECT 1 FROM blocks WHERE (blocker_id = p.user_id AND blocked_id = l.user_id)"
    "                                              OR (blocker_id = l.user_id AND blocked_id = p.user_id))"
    "       ) AS like_count,"
    "       (SELECT COUNT(*) FROM comments c JOIN users cu ON cu.id = c.user_id"
    "         WHERE c.post_id = p.id AND c.hidden_at IS NULL AND cu.banned_at IS NULL"
    "           AND NOT EXISTS (SELECT 1 FROM blocks WHERE (blocker_id = :viewer AND blocked_id = c.user_id)"
    "                                              OR (blocker_id = c.user_id AND blocked_id = :viewer))"
    "       ) AS comment_count,"
    "       EXISTS (SELECT 1 FROM likes WHERE post_id = p.id AND user_id = :viewer) AS liked_by_me"
    " FROM posts p JOIN users u ON u.id = p.user_id"
    " LEFT JOIN log_entries e ON e.user_id = p.user_id AND e.tmdb_id = p.tmdb_id"
)


def get_photos_for(post_ids):
    """{post id: [photo file names in order]} for these posts."""
    if not post_ids:
        return {}
    conn = get_connection()
    # One ? per id: the placeholders are made from a count, never from user text
    marks = ",".join("?" * len(post_ids))
    rows = conn.execute(f"SELECT post_id, name FROM post_photos WHERE post_id IN ({marks})"
                        " ORDER BY post_id, position", list(post_ids)).fetchall()
    conn.close()
    photos = {post_id: [] for post_id in post_ids}
    for row in rows:
        photos[row["post_id"]].append(row["name"])
    return photos


def rows_to_posts(rows, viewer_id):
    """
    Turn POST_SELECT rows into dictionaries, with their photos, and the
    author's verdict on the movie ONLY if the viewer may see it:
      bucket + rank score: if the viewer may see the author's log
      1-10 rating:         if the viewer may also see their ratings
    """
    photos = get_photos_for([row["id"] for row in rows])
    allowed = {}                     # remember can_view answers per author

    def may(owner_id, what):
        if (owner_id, what) not in allowed:
            allowed[(owner_id, what)] = can_view(viewer_id, owner_id, what)
        return allowed[(owner_id, what)]

    posts = []
    for row in rows:
        post = dict(row)
        post["liked_by_me"] = bool(post["liked_by_me"])
        post["photos"] = photos.get(post["id"], [])
        if post["bucket"] and may(post["user_id"], "log"):
            post["rating"] = score_for(post["bucket"], post["position"], post["bucket_count"])
            if not may(post["user_id"], "ratings"):
                post["my_rating"] = None
        else:
            # Not allowed: blank out everything that hints at their ranking
            post["bucket"] = post["rating"] = post["my_rating"] = None
            post["position"] = post["bucket_count"] = None
        posts.append(post)
    return posts


def get_feed(viewer_id, page=1, per_page=FEED_PAGE_SIZE):
    """
    The viewer's feed: their own posts plus posts from people they follow
    (accepted only), newest first. Returns (posts, has_more).

    The WHERE below is the same rule as can_view(viewer, author, "posts") for
    someone you follow: not banned, no block either way. (Private accounts
    are fine: you're an accepted follower.) It's written in SQL so "20 per
    page" counts only posts you may see.
    """
    # A silly huge page number would be too big for SQLite: cap it
    page = min(max(1, int(page)), 10000)
    conn = get_connection()
    rows = conn.execute(
        POST_SELECT +
        " WHERE p.hidden_at IS NULL AND ("
        "   p.user_id = :viewer"
        "   OR (u.banned_at IS NULL"
        "       AND EXISTS (SELECT 1 FROM follows WHERE follower_id = :viewer"
        "                   AND followed_id = p.user_id AND status = 'accepted')"
        "       AND NOT EXISTS (SELECT 1 FROM blocks"
        "                   WHERE (blocker_id = :viewer AND blocked_id = p.user_id)"
        "                      OR (blocker_id = p.user_id AND blocked_id = :viewer))))"
        " ORDER BY p.created_at DESC, p.id DESC LIMIT :limit OFFSET :offset",
        {"viewer": viewer_id, "limit": per_page + 1,
         "offset": (page - 1) * per_page}).fetchall()
    conn.close()
    posts = rows_to_posts(rows[:per_page], viewer_id)
    return posts, len(rows) > per_page     # one extra row = there's another page


def get_post(viewer_id, post_id):
    """One post, or None if it doesn't exist, is hidden, or the viewer may not see it."""
    conn = get_connection()
    row = conn.execute(POST_SELECT + " WHERE p.id = :post AND p.hidden_at IS NULL",
                       {"viewer": viewer_id, "post": post_id}).fetchone()
    conn.close()
    if row is None or not can_view(viewer_id, row["user_id"], "posts"):
        return None
    return rows_to_posts([row], viewer_id)[0]


def get_hidden_post_for_author(user_id, post_id):
    """
    A post an admin hid, but only for its own author (so they can see why
    it's gone and delete it). None for anyone else, or if it isn't hidden.
    """
    if user_id is None:
        return None
    conn = get_connection()
    row = conn.execute(POST_SELECT + " WHERE p.id = :post AND p.user_id = :viewer"
                       " AND p.hidden_at IS NOT NULL",
                       {"viewer": user_id, "post": post_id}).fetchone()
    conn.close()
    return rows_to_posts([row], user_id)[0] if row else None


def get_user_posts(owner_id, include_hidden=False):
    """
    Everything for the posts grid on a profile, newest first: each post's
    id, movie title and poster, its first photo (or None), how many photos
    it has, and hidden_at. Hidden posts are left out, unless include_hidden
    (only for the author's own profile, so they can find and delete them).
    The route checks can_view(viewer, owner, "posts") before calling this.
    """
    hidden_rule = "" if include_hidden else " AND p.hidden_at IS NULL"
    conn = get_connection()
    rows = conn.execute(
        "SELECT p.id, p.title, p.poster_path, p.created_at, p.hidden_at,"
        "       (SELECT name FROM post_photos WHERE post_id = p.id ORDER BY position LIMIT 1) AS first_photo,"
        "       (SELECT COUNT(*) FROM post_photos WHERE post_id = p.id) AS photo_count"
        " FROM posts p WHERE p.user_id = ?" + hidden_rule +
        " ORDER BY p.created_at DESC, p.id DESC", (owner_id,)).fetchall()
    conn.close()
    return rows


def get_posts_by(viewer_id, owner_id):
    """
    All of one person's posts as full cards (newest first), for scrolling
    through them like Instagram. Hidden posts are left out. The route
    checks can_view(viewer, owner, "posts") first.
    """
    conn = get_connection()
    rows = conn.execute(POST_SELECT + " WHERE p.user_id = :owner AND p.hidden_at IS NULL"
                        " ORDER BY p.created_at DESC, p.id DESC",
                        {"viewer": viewer_id, "owner": owner_id}).fetchall()
    conn.close()
    return rows_to_posts(rows, viewer_id)


def get_post_row(post_id):
    """The plain posts row (even if hidden), for the admin page. Or None."""
    conn = get_connection()
    row = conn.execute("SELECT posts.*, users.username FROM posts"
                       " JOIN users ON users.id = posts.user_id WHERE posts.id = ?",
                       (post_id,)).fetchone()
    conn.close()
    return row


def get_post_by_photo(name):
    """The post a photo file belongs to (to check who may see it), or None."""
    conn = get_connection()
    row = conn.execute("SELECT posts.* FROM post_photos JOIN posts ON posts.id = post_photos.post_id"
                       " WHERE post_photos.name = ?", (name,)).fetchone()
    conn.close()
    return row


def get_user_post_photos(user_id):
    """Every photo file in a user's posts (to delete the files with their account)."""
    conn = get_connection()
    rows = conn.execute("SELECT post_photos.name FROM post_photos"
                        " JOIN posts ON posts.id = post_photos.post_id WHERE posts.user_id = ?",
                        (user_id,)).fetchall()
    conn.close()
    return [row["name"] for row in rows]


def delete_post(user_id, post_id):
    """
    Delete one of your own posts. Its photos rows, likes, comments and
    notifications go with it (ON DELETE CASCADE). Returns the photo file
    names (so the route can delete the files), or None if it isn't yours.
    """
    conn = get_connection()
    try:
        post = conn.execute("SELECT id FROM posts WHERE id = ? AND user_id = ?",
                            (post_id, user_id)).fetchone()
        if post is None:
            return None
        names = [r["name"] for r in conn.execute(
            "SELECT name FROM post_photos WHERE post_id = ? ORDER BY position", (post_id,))]
        with conn:
            # Reports point at ids without a foreign key, so remove them by hand
            conn.execute("DELETE FROM reports WHERE target_type = 'comment' AND target_id IN"
                         " (SELECT id FROM comments WHERE post_id = ?)", (post_id,))
            conn.execute("DELETE FROM reports WHERE target_type = 'post' AND target_id = ?",
                         (post_id,))
            conn.execute("DELETE FROM posts WHERE id = ?", (post_id,))
        return names
    finally:
        conn.close()


def hide_post(post_id):
    """An admin hides a whole post (and its photos). Kept, so it can be restored."""
    conn = get_connection()
    conn.execute("UPDATE posts SET hidden_at = CURRENT_TIMESTAMP"
                 " WHERE id = ? AND hidden_at IS NULL", (post_id,))
    conn.commit()
    conn.close()


def unhide_post(post_id):
    conn = get_connection()
    conn.execute("UPDATE posts SET hidden_at = NULL WHERE id = ?", (post_id,))
    conn.commit()
    conn.close()


# =============================================================================
# PHASE E: Likes
# =============================================================================

def like(user_id, post_id):
    """
    Like a post. Returns True if it's a new like, False if it was already
    liked or the person can't see the post. Liking twice changes nothing
    (the PRIMARY KEY allows one row per person per post).
    """
    post = get_post(user_id, post_id)
    if post is None:
        return False
    conn = get_connection()
    cur = conn.execute("INSERT OR IGNORE INTO likes (user_id, post_id) VALUES (?, ?)",
                       (user_id, post_id))
    conn.commit()
    conn.close()
    if cur.rowcount == 1:
        notify(post["user_id"], user_id, "like", post_id=post_id)
    return cur.rowcount == 1


def unlike(user_id, post_id):
    """Take a like back (and its notification)."""
    conn = get_connection()
    conn.execute("DELETE FROM likes WHERE user_id = ? AND post_id = ?", (user_id, post_id))
    conn.execute("DELETE FROM notifications WHERE actor_id = ? AND post_id = ? AND kind = 'like'",
                 (user_id, post_id))
    conn.commit()
    conn.close()


def get_likers(post_id):
    """Who liked a post, newest first (banned people left out)."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT users.id, users.username, users.avatar, users.avatar_color,"
        "       users.photo, users.photo_hidden_at"
        " FROM likes JOIN users ON users.id = likes.user_id"
        " WHERE likes.post_id = ? AND users.banned_at IS NULL"
        " ORDER BY likes.created_at DESC", (post_id,)).fetchall()
    conn.close()
    return rows


# =============================================================================
# PHASE E: Comments
# =============================================================================

COMMENT_MAX = 500


def clean_comment(text):
    """Trim spaces and count each line break once (like clean_review)."""
    return clean_caption(text)


def add_comment(user_id, post_id, body):
    """
    Comment on a post. Returns the new comment's id, or None if the text is
    empty or too long, or the person can't see the post.
    """
    body = clean_comment(body)
    if body is None or len(body) > COMMENT_MAX:
        return None
    post = get_post(user_id, post_id)
    if post is None:
        return None
    conn = get_connection()
    cur = conn.execute("INSERT INTO comments (post_id, user_id, body) VALUES (?, ?, ?)",
                       (post_id, user_id, body))
    conn.commit()
    conn.close()
    notify(post["user_id"], user_id, "comment", post_id=post_id, comment_id=cur.lastrowid)
    return cur.lastrowid


def get_comment(comment_id):
    """One comment row (with the post author's id as post_owner_id), or None."""
    conn = get_connection()
    row = conn.execute(
        "SELECT comments.*, posts.user_id AS post_owner_id"
        " FROM comments JOIN posts ON posts.id = comments.post_id"
        " WHERE comments.id = ?", (comment_id,)).fetchone()
    conn.close()
    return row


def get_comments(post_id):
    """
    A post's comments, oldest first, with the writer's name and avatar.
    Hidden comments and banned writers are left out; the page also drops
    comments from anyone the viewer has a block with.
    """
    conn = get_connection()
    rows = conn.execute(
        "SELECT comments.id, comments.user_id, comments.body, comments.created_at,"
        "       users.username, users.avatar, users.avatar_color,"
        "       users.photo, users.photo_hidden_at"
        " FROM comments JOIN users ON users.id = comments.user_id"
        " WHERE comments.post_id = ? AND comments.hidden_at IS NULL"
        "   AND users.banned_at IS NULL"
        " ORDER BY comments.created_at, comments.id", (post_id,)).fetchall()
    conn.close()
    return rows


def delete_comment(user_id, comment_id):
    """
    Delete a comment. Allowed for the person who wrote it and for the author
    of the post it's on. Returns True if it was deleted.
    """
    comment = get_comment(comment_id)
    if comment is None or user_id not in (comment["user_id"], comment["post_owner_id"]):
        return False
    conn = get_connection()
    with conn:
        conn.execute("DELETE FROM reports WHERE target_type = 'comment' AND target_id = ?",
                     (comment_id,))
        conn.execute("DELETE FROM notifications WHERE comment_id = ?", (comment_id,))
        conn.execute("DELETE FROM comments WHERE id = ?", (comment_id,))
    conn.close()
    return True


def hide_comment(comment_id):
    """An admin hides a comment (kept, so it can be restored)."""
    conn = get_connection()
    conn.execute("UPDATE comments SET hidden_at = CURRENT_TIMESTAMP"
                 " WHERE id = ? AND hidden_at IS NULL", (comment_id,))
    conn.commit()
    conn.close()


def unhide_comment(comment_id):
    conn = get_connection()
    conn.execute("UPDATE comments SET hidden_at = NULL WHERE id = ?", (comment_id,))
    conn.commit()
    conn.close()


# =============================================================================
# PHASE E: Notifications
# =============================================================================

NOTIFICATION_KINDS = {"follow", "follow_request", "request_approved", "like", "comment"}


def notify(user_id, actor_id, kind, post_id=None, comment_id=None):
    """
    Tell user_id that actor_id did something. Nothing happens for your own
    actions or between people with a block. Liking or following again
    replaces the old notification instead of adding a second one.
    """
    if kind not in NOTIFICATION_KINDS:
        raise ValueError(f"notify doesn't know about {kind!r}")
    if user_id == actor_id or is_blocked_between(user_id, actor_id):
        return
    conn = get_connection()
    with conn:
        if kind != "comment":   # every comment is new; the rest replace the old one
            conn.execute("DELETE FROM notifications WHERE user_id = ? AND actor_id = ?"
                         " AND kind = ? AND post_id IS ?", (user_id, actor_id, kind, post_id))
        conn.execute("INSERT INTO notifications (user_id, actor_id, kind, post_id, comment_id)"
                     " VALUES (?, ?, ?, ?, ?)", (user_id, actor_id, kind, post_id, comment_id))
    conn.close()


# Which notifications to show: not from banned people or anyone with a block,
# and not about a hidden post or hidden comment. Shared by the list and the count.
NOTIFICATION_FILTER = (
    " WHERE n.user_id = ? AND a.banned_at IS NULL"
    "   AND NOT EXISTS (SELECT 1 FROM blocks WHERE (blocker_id = n.user_id AND blocked_id = n.actor_id)"
    "                                         OR (blocker_id = n.actor_id AND blocked_id = n.user_id))"
    "   AND (p.id IS NULL OR p.hidden_at IS NULL)"
    "   AND (c.id IS NULL OR c.hidden_at IS NULL)"
)
NOTIFICATION_JOINS = (
    " FROM notifications n JOIN users a ON a.id = n.actor_id"
    " LEFT JOIN posts p ON p.id = n.post_id"
    " LEFT JOIN comments c ON c.id = n.comment_id"
)


def get_notifications(user_id, limit=50):
    """The newest notifications, with who did it and which movie/comment."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT n.id, n.kind, n.post_id, n.comment_id, n.created_at, n.read_at,"
        "       a.id AS actor_id, a.username, a.avatar, a.avatar_color,"
        "       a.photo, a.photo_hidden_at, p.title, p.tmdb_id, c.body AS comment_body"
        + NOTIFICATION_JOINS + NOTIFICATION_FILTER +
        " ORDER BY n.created_at DESC, n.id DESC LIMIT ?", (user_id, limit)).fetchall()
    conn.close()
    return rows


def count_unread_notifications(user_id):
    """How many unread notifications (for the bubble on the bell)."""
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*)" + NOTIFICATION_JOINS + NOTIFICATION_FILTER +
                         " AND n.read_at IS NULL", (user_id,)).fetchone()[0]
    conn.close()
    return count


def mark_notifications_read(user_id):
    """Opening the notifications page marks them all as read."""
    conn = get_connection()
    conn.execute("UPDATE notifications SET read_at = CURRENT_TIMESTAMP"
                 " WHERE user_id = ? AND read_at IS NULL", (user_id,))
    conn.commit()
    conn.close()

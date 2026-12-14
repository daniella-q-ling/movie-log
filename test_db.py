"""
test_db.py: checks every Part 16 function in db.py.

Run with:  python test_db.py

It uses a separate test database (test_movielog.db), so your real
movielog.db is never touched. Each test prints PASS or FAIL with a hint.
Run it after each step: tests for functions you haven't written yet will fail,
and that's expected.
"""

import os
import db

db.DB_FILE = "test_movielog.db"          # use a throwaway database
if os.path.exists(db.DB_FILE):
    os.remove(db.DB_FILE)
db.init_db()

passed = 0
failed = 0


def check(name, condition, hint=""):
    global passed, failed
    if condition:
        print(f"  PASS  {name}")
        passed += 1
    else:
        print(f"  FAIL  {name}" + (f"\n        hint: {hint}" if hint else ""))
        failed += 1


def run(name, test):
    """Runs one group of tests; if the code crashes, shows the error instead of stopping."""
    print(f"\n{name}")
    try:
        test()
    except Exception as e:
        global failed
        failed += 1
        print(f"  FAIL  crashed: {type(e).__name__}: {e}")


def make_movie(title, tmdb_id, bucket, position):
    return {
        "tmdb_id": tmdb_id, "title": title, "year": 2010,
        "bucket": bucket, "position": position,
        "date_watched": "2026-11-23", "notes": "",
        "runtime": 120, "genres": ["Drama"], "cast": ["Someone"],
        "director": "A Director", "keywords": ["test"], "poster_path": "",
    }


# ---------------------------------------------------------------------------
def test_score():
    check("#1 of 1 loved = 10.0", db.score_for("loved", 0, 1) == 10.0,
          "top movie in a bucket should get the bucket's highest score")
    check("#1 of 3 loved = 10.0", db.score_for("loved", 0, 3) == 10.0)
    check("#2 of 3 loved = 9.0", db.score_for("loved", 1, 3) == 9.0,
          "high - (high - low) * position / count, rounded to 1 decimal")
    check("#3 of 3 loved = 8.0", db.score_for("loved", 2, 3) == 8.0)
    check("#1 of 2 fine = 7.0", db.score_for("fine", 0, 2) == 7.0)
    check("#2 of 2 disliked = 2.0", db.score_for("disliked", 1, 2) == 2.0)

run("16.2  score_for", test_score)


# ---------------------------------------------------------------------------
user_ids = {}

def test_users():
    a = db.create_user("alice", "hash-a")
    b = db.create_user("bob", "hash-b")
    user_ids["alice"], user_ids["bob"] = a, b
    check("create_user returns an id number", isinstance(a, int),
          "return cur.lastrowid")
    check("second user gets a different id", a != b)
    u = db.get_user_by_username("alice")
    check("get_user_by_username finds alice", u is not None and u["id"] == a,
          "SELECT * FROM users WHERE username = ?  then .fetchone()")
    check("unknown username returns None", db.get_user_by_username("nobody") is None)

run("16.3-16.4  users", test_users)


# ---------------------------------------------------------------------------
def test_add_and_read():
    a = user_ids["alice"]
    db.add_log_entry(a, make_movie("Inception", 1, "loved", 0))
    db.add_log_entry(a, make_movie("Interstellar", 2, "loved", 0))   # goes ABOVE Inception
    db.add_log_entry(a, make_movie("Tenet", 3, "loved", 2))          # goes at the bottom
    loved = db.get_bucket(a, "loved")
    titles = [m["title"] for m in loved]
    check("get_bucket returns 3 loved movies", len(loved) == 3)
    check("order is Interstellar, Inception, Tenet",
          titles == ["Interstellar", "Inception", "Tenet"],
          f"got {titles}. add_log_entry must shift positions >= new position down by 1 BEFORE inserting")
    check("positions are 0, 1, 2", [m["position"] for m in loved] == [0, 1, 2])
    check("genres comes back as a list", loved[0]["genres"] == ["Drama"],
          "use json.loads in row_to_movie")
    check("'cast' key exists (not cast_members)", "cast" in loved[0] and "cast_members" not in loved[0],
          "movie['cast'] = json.loads(movie.pop('cast_members'))")

run("16.5-16.7  add_log_entry / get_bucket / row_to_movie", test_add_and_read)


# ---------------------------------------------------------------------------
def test_get_log():
    a = user_ids["alice"]
    db.add_log_entry(a, make_movie("Cats", 4, "disliked", 0))
    db.add_log_entry(a, make_movie("Okay Movie", 5, "fine", 0))
    log = db.get_log(a)
    titles = [m["title"] for m in log]
    check("get_log returns all 5", len(log) == 5)
    check("ordered loved -> fine -> disliked",
          titles == ["Interstellar", "Inception", "Tenet", "Okay Movie", "Cats"],
          f"got {titles}")
    scores = [m.get("rating") for m in log]
    check("each movie has a 'rating' score", scores == [10.0, 9.0, 8.0, 7.0, 4.0],
          f"got {scores}. set movie['rating'] = score_for(bucket, position, count)")
    check("get_log_entry finds Tenet by tmdb_id",
          (db.get_log_entry(a, 3) or {}).get("title") == "Tenet")
    check("get_log_entry returns None if not logged", db.get_log_entry(a, 999) is None)

run("16.8-16.9  get_log / get_log_entry", test_get_log)


# ---------------------------------------------------------------------------
def test_delete_and_privacy():
    a, b = user_ids["alice"], user_ids["bob"]
    inception = db.get_log_entry(a, 1)
    db.delete_log_entry(b, inception["id"])            # bob tries to delete alice's movie
    check("other users can't delete your movies", db.get_log_entry(a, 1) is not None,
          "DELETE ... WHERE id = ? AND user_id = ?")
    db.delete_log_entry(a, inception["id"])
    loved = db.get_bucket(a, "loved")
    check("Inception deleted", [m["title"] for m in loved] == ["Interstellar", "Tenet"])
    check("positions close the gap (0, 1)", [m["position"] for m in loved] == [0, 1],
          "after deleting, shift positions > deleted position UP by 1")
    check("bob's log is empty", db.get_log(b) == [])

run("16.10  delete_log_entry", test_delete_and_privacy)


# ---------------------------------------------------------------------------
# Phase A: migrations, foreign keys, TMDB cache
# (These tests peek at the database directly to check the setup itself.)
def test_migrations():
    conn = db.get_connection()
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    fk_on = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    has_cache = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'tmdb_cache'"
    ).fetchone()
    conn.close()
    check("all migrations ran", version == len(db.MIGRATIONS),
          "init_db() should call run_migrations()")
    check("foreign keys are on", fk_on == 1,
          "get_connection() should run PRAGMA foreign_keys = ON")
    check("tmdb_cache table exists", has_cache is not None)

    db.init_db()                                      # running it again...
    conn = db.get_connection()
    again = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.close()
    check("running init_db twice is safe", again == len(db.MIGRATIONS))

run("A.1  migrations + foreign keys", test_migrations)


def test_cache():
    check("missing key gives None", db.get_cached("nothing:here", 6) is None)

    movies = [{"title": "Paddington 2", "tmdb_id": 346648}]
    db.save_cache("trending:week", movies)
    check("saved data comes back the same", db.get_cached("trending:week", 6) == movies)

    db.save_cache("trending:week", [{"title": "Ponyo", "tmdb_id": 12429}])
    check("saving again replaces the old copy",
          db.get_cached("trending:week", 6)[0]["title"] == "Ponyo")

    # Pretend the copy was saved 7 hours ago: it should count as too old now
    conn = db.get_connection()
    conn.execute("UPDATE tmdb_cache SET fetched_at = datetime('now', '-7 hours')"
                 " WHERE cache_key = ?", ("trending:week",))
    conn.commit()
    conn.close()
    check("a copy older than 6 hours gives None",
          db.get_cached("trending:week", 6) is None,
          "compare fetched_at with datetime('now', '-6 hours')")

run("A.2  TMDB cache", test_cache)


# ---------------------------------------------------------------------------
# Phase B: migration 2 (profiles + privacy) and can_view()
def test_migration_2():
    # Build a separate database that stops at migration 1, the way the real
    # one was before Phase B, with one account already in it.
    main_db, all_migrations = db.DB_FILE, db.MIGRATIONS
    db.DB_FILE = "test_migration2.db"
    if os.path.exists(db.DB_FILE):
        os.remove(db.DB_FILE)
    try:
        db.MIGRATIONS = all_migrations[:1]
        db.init_db()
        # Add the old account the way the old create_user did (no created_at
        # column exists yet at this point)
        conn = db.get_connection()
        old = conn.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)",
                           ("oldtimer", "h")).lastrowid
        conn.commit()
        conn.close()

        db.MIGRATIONS = all_migrations                 # now "upgrade" to Phase B
        db.init_db()
        old_user = db.get_user_by_id(old)
        check("existing account becomes private", old_user["is_private"] == 1,
              "migration 2 should run UPDATE users SET is_private = 1")
        check("existing account gets a created_at", old_user["created_at"] is not None)
        check("default avatar is mochi", old_user["avatar"] == "mochi")
        check("existing account will see the privacy notice",
              old_user["seen_privacy_notice"] == 0)

        new_user = db.get_user_by_id(db.create_user("newbie", "h"))
        check("new account starts public", new_user["is_private"] == 0)
        check("new account skips the privacy notice", new_user["seen_privacy_notice"] == 1,
              "create_user should insert seen_privacy_notice = 1")
        check("new account gets a created_at", new_user["created_at"] is not None,
              "create_user should insert created_at = CURRENT_TIMESTAMP")
    finally:
        db.DB_FILE, db.MIGRATIONS = main_db, all_migrations
        os.remove("test_migration2.db")

run("B.1  migration 2", test_migration_2)


def test_migration_2_name_clash():
    # Two old accounts whose names differ only by capitals: migration 2 must
    # stop with a clear message, and leave the database as it was
    main_db, all_migrations = db.DB_FILE, db.MIGRATIONS
    db.DB_FILE = "test_clash.db"
    if os.path.exists(db.DB_FILE):
        os.remove(db.DB_FILE)
    try:
        db.MIGRATIONS = all_migrations[:1]
        db.init_db()
        conn = db.get_connection()
        conn.executemany("INSERT INTO users (username, password_hash) VALUES (?, ?)",
                         [("Alice", "h"), ("alice", "h")])
        conn.commit()
        conn.close()

        db.MIGRATIONS = all_migrations
        try:
            db.init_db()
            message = ""
        except RuntimeError as e:
            message = str(e)
        check("stops with a clear message", "Alice / alice" in message
              or "alice / Alice" in message, "message should name the clashing users")
        conn = db.get_connection()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.close()
        check("database left at version 1", version == 1)
    finally:
        db.DB_FILE, db.MIGRATIONS = main_db, all_migrations
        os.remove("test_clash.db")

run("B.1b migration 2 with clashing names", test_migration_2_name_clash)


def test_usernames_ignore_case():
    check("lookup ignores capitals", db.get_user_by_username("ALICE") is not None,
          "WHERE username = ? COLLATE NOCASE")
    try:
        db.create_user("Alice", "h")                   # "alice" already exists
        refused = False
    except Exception:
        refused = True
    check("'Alice' can't be created when 'alice' exists", refused,
          "migration 2's unique index uses COLLATE NOCASE")

run("B.2  usernames ignore capitals", test_usernames_ignore_case)


def test_log_timestamps():
    a = user_ids["alice"]
    db.add_log_entry(a, make_movie("Paddington 2", 77, "fine", 0))
    entry = db.get_log_entry(a, 77)
    check("new log entry has created_at", entry["created_at"] is not None)
    check("new log entry has updated_at", entry["updated_at"] is not None)

run("B.3  log entry timestamps", test_log_timestamps)


def test_can_view():
    owner = db.create_user("carol", "h")
    stranger = db.create_user("dave", "h")
    everything = ["profile", "log", "ratings", "watchlist"]

    # A brand new account: public, everything switched on
    for what in everything:
        check(f"public: stranger sees {what}", db.can_view(stranger, owner, what))
        check(f"public: logged-out visitor sees {what}", db.can_view(None, owner, what))

    # Public, but the watchlist and ratings switched off
    db.update_privacy(owner, is_private=False, show_log=True,
                      show_ratings=False, show_watchlist=False)
    check("switch off: log still shown", db.can_view(stranger, owner, "log"))
    check("switch off: ratings hidden", not db.can_view(stranger, owner, "ratings"))
    check("switch off: watchlist hidden", not db.can_view(None, owner, "watchlist"))

    # Log switched off hides ratings too (ratings live inside the log)
    db.update_privacy(owner, is_private=False, show_log=False,
                      show_ratings=True, show_watchlist=True)
    check("log off also hides ratings", not db.can_view(stranger, owner, "ratings"))

    # Private account: strangers only get the profile basics
    db.update_privacy(owner, is_private=True, show_log=True,
                      show_ratings=True, show_watchlist=True)
    check("private: stranger sees profile basics", db.can_view(stranger, owner, "profile"))
    for what in ["log", "ratings", "watchlist"]:
        check(f"private: stranger can't see {what}", not db.can_view(stranger, owner, what))
        check(f"private: logged-out can't see {what}", not db.can_view(None, owner, what))

    # The owner always sees everything, even private with every switch off
    db.update_privacy(owner, is_private=True, show_log=False,
                      show_ratings=False, show_watchlist=False)
    for what in everything:
        check(f"owner always sees own {what}", db.can_view(owner, owner, what))

    check("unknown owner: nothing", not db.can_view(stranger, 99999, "profile"))
    try:
        db.can_view(stranger, owner, "notes")
        stopped = False
    except ValueError:
        stopped = True
    check("asking for 'notes' (or a typo) is an error, never a yes", stopped)

run("B.4  can_view privacy", test_can_view)


def test_change_username():
    erin = db.create_user("erin", "h")
    check("never changed: may change", db.can_change_username(erin))
    db.change_username(erin, "erin_reads")
    check("new name saved", db.get_user_by_id(erin)["username"] == "erin_reads")
    check("old name is free again", db.get_user_by_username("erin") is None)
    check("just changed: must wait 30 days", not db.can_change_username(erin),
          "username_changed_at <= datetime('now', '-30 days')")

    # Pretend the change was 31 days ago
    conn = db.get_connection()
    conn.execute("UPDATE users SET username_changed_at = datetime('now', '-31 days')"
                 " WHERE id = ?", (erin,))
    conn.commit()
    conn.close()
    check("31 days later: may change again", db.can_change_username(erin))

    try:
        db.change_username(erin, "ALICE")              # alice exists
        refused = False
    except Exception:
        refused = True
    check("can't take someone else's name (any capitals)", refused)

run("B.5  change username", test_change_username)


def test_delete_user():
    frank = db.create_user("frank", "h")
    db.add_log_entry(frank, make_movie("Ponyo", 501, "loved", 0))
    db.add_to_watchlist(frank, {"id": 502, "title": "Totoro", "year": "1988", "poster_path": ""})
    other = user_ids["alice"]
    alice_before = len(db.get_log(other))

    db.delete_user(frank)

    conn = db.get_connection()
    left = {table: conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} = ?",
                                (frank,)).fetchone()[0]
            for table, col in [("users", "id"), ("log_entries", "user_id"),
                               ("watchlist", "user_id")]}
    conn.close()
    check("user row is gone", left["users"] == 0)
    check("their log entries are gone", left["log_entries"] == 0)
    check("their watchlist is gone", left["watchlist"] == 0)
    check("other people's logs are untouched", len(db.get_log(other)) == alice_before)

run("B.6  delete account leaves nothing behind", test_delete_user)


def test_age_confirmed():
    yes = db.get_user_by_id(db.create_user("hana", "h", age_confirmed=True))
    no = db.get_user_by_id(db.create_user("ivan", "h"))
    check("ticked the age box: date saved", yes["age_confirmed_at"] is not None,
          "CASE WHEN ? THEN CURRENT_TIMESTAMP END")
    check("didn't tick it: no date", no["age_confirmed_at"] is None)

run("B.7  age check saved at signup", test_age_confirmed)


# ---------------------------------------------------------------------------
# Phase C: following, requests, blocking
def make_user(name, private=False):
    uid = db.create_user(name, "h")
    db.update_privacy(uid, is_private=private, show_log=True,
                      show_ratings=True, show_watchlist=True)
    return uid


def test_follow_public():
    pub, fan = make_user("c_pub"), make_user("c_fan")
    check("following a public account works straight away",
          db.follow(fan, pub) == "accepted")
    check("follower count is 1", db.count_followers(pub) == 1)
    check("following count is 1", db.count_following(fan) == 1)
    check("following twice doesn't double up",
          db.follow(fan, pub) == "accepted" and db.count_followers(pub) == 1)
    check("can't follow yourself", db.follow(fan, fan) is None)
    check("not friends yet (one way only)", not db.are_friends(fan, pub))
    db.follow(pub, fan)
    check("friends when both follow", db.are_friends(fan, pub))
    db.unfollow(fan, pub)
    check("unfollow removes it", db.follow_status(fan, pub) is None
          and db.count_followers(pub) == 0)
    check("no longer friends after unfollow", not db.are_friends(fan, pub))

run("C.1  follow a public account", test_follow_public)


def test_follow_private():
    priv, asker, other = make_user("c_priv", private=True), make_user("c_ask"), make_user("c_other")
    check("following a private account sends a request", db.follow(asker, priv) == "pending")
    check("request count is 1", db.count_follow_requests(priv) == 1)
    check("request shows in the owner's list",
          [u["id"] for u in db.get_follow_requests(priv)] == [asker])
    check("a request doesn't count as a follower", db.count_followers(priv) == 0)
    check("requester can't see the private log yet", not db.can_view(asker, priv, "log"))

    db.approve_request(priv, asker)
    check("approve makes it a real follow", db.follow_status(asker, priv) == "accepted")
    check("approved follower can see the private log", db.can_view(asker, priv, "log"))
    check("strangers still can't", not db.can_view(other, priv, "log")
          and not db.can_view(None, priv, "log"))
    check("request list is empty again", db.get_follow_requests(priv) == [])
    check("follower can see a private account's follow lists", db.can_view(asker, priv, "follows"))
    check("strangers can't", not db.can_view(other, priv, "follows"))

    db.follow(other, priv)
    db.decline_request(priv, other)
    check("decline removes the request", db.follow_status(other, priv) is None)

    # A private account's switches still apply to its approved followers
    db.update_privacy(priv, is_private=True, show_log=True,
                      show_ratings=True, show_watchlist=False)
    check("follower: watchlist switch still respected", not db.can_view(asker, priv, "watchlist"))

    # Going public approves anyone still waiting
    waiting = make_user("c_wait")
    db.follow(waiting, priv)
    db.update_privacy(priv, is_private=False, show_log=True,
                      show_ratings=True, show_watchlist=True)
    check("going public approves waiting requests", db.follow_status(waiting, priv) == "accepted")

run("C.2  requests to a private account", test_follow_private)


def test_block():
    a, b, c = make_user("c_blocker"), make_user("c_blocked"), make_user("c_bystander")
    db.follow(a, b)
    db.follow(b, a)
    db.block(a, b)
    check("block removes follows both ways",
          db.follow_status(a, b) is None and db.follow_status(b, a) is None)
    check("blocked both ways", db.is_blocked_between(a, b) and db.is_blocked_between(b, a))
    check("only the blocker 'has blocked'", db.has_blocked(a, b) and not db.has_blocked(b, a))
    check("blocked person can't see even the profile", not db.can_view(b, a, "profile"))
    check("blocked person can't see follow lists", not db.can_view(b, a, "follows"))
    check("blocker can't see the blocked person's profile either", not db.can_view(a, b, "profile"))
    check("other people still can", db.can_view(c, a, "profile") and db.can_view(None, b, "log"))
    check("blocked person can't follow", db.follow(b, a) is None and db.follow_status(b, a) is None)
    check("blocker can't follow either", db.follow(a, b) is None)
    check("block list shows them", [u["id"] for u in db.get_blocked(a)] == [b])

    # Block also cancels a waiting request
    p, req = make_user("c_priv2", private=True), make_user("c_req")
    db.follow(req, p)
    db.block(p, req)
    check("block removes a pending request", db.follow_status(req, p) is None)

    db.unblock(a, b)
    check("unblock lets them see each other again", db.can_view(b, a, "profile"))
    check("unblock doesn't bring old follows back", db.follow_status(a, b) is None)

run("C.3  blocking", test_block)


def test_delete_cleans_follows():
    gone, stays = make_user("c_gone"), make_user("c_stays")
    db.follow(gone, stays)
    db.follow(stays, gone)
    db.block(stays, make_user("c_x"))
    db.block(gone, make_user("c_y"))
    db.delete_user(gone)
    conn = db.get_connection()
    left = conn.execute(
        "SELECT (SELECT COUNT(*) FROM follows WHERE follower_id = ? OR followed_id = ?)"
        "     + (SELECT COUNT(*) FROM blocks WHERE blocker_id = ? OR blocked_id = ?)",
        (gone, gone, gone, gone)).fetchone()[0]
    conn.close()
    check("deleting a user removes their follows + blocks (CASCADE)", left == 0,
          "follows/blocks need ON DELETE CASCADE, and foreign keys must be ON")
    check("other people's blocks are untouched", len(db.get_blocked(stays)) == 1)
    check("other people's counts update", db.count_followers(stays) == 0)

run("C.4  deleting a user cleans up follows and blocks", test_delete_cleans_follows)


def test_search_users():
    me, hidden = make_user("s_me"), make_user("s_hidden_pal")
    make_user("s_palm"); make_user("pal_s")
    names = lambda q: [u["username"] for u in db.search_users(q, me)]
    check("finds by part of the name, any capitals", "s_palm" in names("PALM"))
    check("names starting with it come first", names("pal")[0] == "pal_s")
    check("_ is a real underscore, not a wildcard", "s_me" in names("s_m") and "pal_s" not in names("s_m"))
    db.block(hidden, me)
    check("someone who blocked you never appears", "s_hidden_pal" not in names("pal"))
    check("empty search finds nobody", db.search_users("  ", me) == [])

run("C.5  user search", test_search_users)


def test_match_numbers():
    def m(tmdb_id, rating, bucket="fine"):
        return {"tmdb_id": tmdb_id, "rating": rating, "bucket": bucket}

    # Known example: 5 shared movies, gaps 0, 1, 2, 3, 4
    # agreements 1.0, 0.9, 0.8, 0.7, 0.6 -> average 0.8 -> 80%
    a = [m(1, 9.0, "loved"), m(2, 8.0, "loved"), m(3, 5.0), m(4, 6.0), m(5, 2.0, "disliked"), m(99, 7.0)]
    b = [m(1, 9.0, "loved"), m(2, 7.0, "loved"), m(3, 7.0), m(4, 3.0, "disliked"), m(5, 6.0), m(42, 1.0)]
    r = db.match_from_logs(a, b)
    check("counts only movies both logged", r["shared"] == 5)
    check("known example gives 80%", r["percent"] == 80, f"got {r['percent']}")
    check("both loved: best together first", [x["tmdb_id"] for x in r["both"]["loved"]] == [1, 2])
    check("both fine", [x["tmdb_id"] for x in r["both"]["fine"]] == [3])
    check("nobody's 'both didn't like' here", r["both"]["disliked"] == [])
    check("disagreements, biggest gap first",
          [(d["movie"]["tmdb_id"], d["a_bucket"], d["b_bucket"]) for d in r["different"]]
          == [(5, "disliked", "fine"), (4, "fine", "disliked")])
    check("same scores everywhere = 100%",
          db.match_from_logs(a[:5], a[:5])["percent"] == 100)
    check("opposite ends = 0%",
          db.match_from_logs([m(i, 10.0) for i in range(5)],
                             [m(i, 0.0) for i in range(5)])["percent"] == 0)
    check("hidden below 5 shared movies", db.match_from_logs(a[:4], b[:4])["percent"] is None)
    empty = db.match_from_logs(a, [m(500, 5.0)])
    check("nothing shared: 0 shared, hidden",
          empty["shared"] == 0 and empty["percent"] is None and empty["different"] == []
          and all(v == [] for v in empty["both"].values()))

run("C.6  match score numbers", test_match_numbers)


def test_match_setting():
    a, b = make_user("m_a"), make_user("m_b")
    check("new accounts: match with anyone", not db.get_user_by_id(a)["match_friends_only"])
    check("anyone: shows without following", db.can_see_match(a, b) and db.can_see_match(b, a))
    check("never on your own profile", not db.can_see_match(a, a))
    check("never logged out", not db.can_see_match(None, a))

    db.update_match_setting(b, True)
    check("b picks friends only: hidden for strangers both ways",
          not db.can_see_match(a, b) and not db.can_see_match(b, a))
    db.follow(a, b)
    check("one-way follow isn't enough", not db.can_see_match(a, b))
    db.follow(b, a)
    check("friends: shows again", db.can_see_match(a, b) and db.can_see_match(b, a))

    db.update_match_setting(b, False)
    db.update_privacy(a, is_private=False, show_log=False, show_ratings=False, show_watchlist=True)
    check("hidden log still hides it, even for friends", not db.can_see_match(b, a))
    db.block(a, b)
    check("never across a block", not db.can_see_match(a, b) and not db.can_see_match(b, a))

run("C.7  match card setting", test_match_setting)


# ---------------------------------------------------------------------------
# Phase D: admins, bans, reports, hiding, rate limits
def log_movie(uid, tmdb_id, title="A Film"):
    db.add_log_entry(uid, {"tmdb_id": tmdb_id, "title": title, "year": 2000, "bucket": "loved",
                           "position": 0, "my_rating": 8.0, "date_watched": "", "notes": "",
                           "runtime": 90, "genres": [], "cast": [], "director": "",
                           "keywords": [], "poster_path": ""})
    return db.get_log_entry(uid, tmdb_id)["id"]


def test_migration_5():
    conn = db.get_connection()
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    log_cols = {r[1] for r in conn.execute("PRAGMA table_info(log_entries)")}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    check("database has migration 5 (or later)", version >= 5, f"got {version}")
    check("users: bio, is_admin, banned_at", {"bio", "is_admin", "banned_at"} <= user_cols)
    check("log_entries: review, has_spoilers, hidden_at",
          {"review", "has_spoilers", "hidden_at"} <= log_cols)
    check("reports and rate_events tables", {"reports", "rate_events"} <= tables)
    check("new accounts aren't admins or banned",
          not db.get_user_by_id(make_user("d_new"))["is_admin"])

run("D.1  migration 5", test_migration_5)


def test_admin():
    make_user("d_boss")
    check("not an admin to start", not db.is_admin(db.get_user_by_username("d_boss")["id"]))
    check("set_admin works (capitals don't matter)", db.set_admin("D_BOSS"))
    check("now an admin", db.is_admin(db.get_user_by_username("d_boss")["id"]))
    check("set_admin on a missing user says so", not db.set_admin("nobody_here"))
    db.set_admin("d_boss", False)
    check("admin can be removed", not db.is_admin(db.get_user_by_username("d_boss")["id"]))
    check("logged out is never admin", not db.is_admin(None))

run("D.2  making an admin", test_admin)


def test_ban():
    bad, viewer, friend = make_user("d_bad"), make_user("d_view"), make_user("d_friend")
    db.follow(bad, friend)   # a waiting request would show on friend's page...
    db.update_privacy(friend, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
    db.unfollow(bad, friend)
    db.follow(bad, friend)   # ...now pending
    db.ban_user(bad)
    check("banned_at is set", db.get_user_by_id(bad)["banned_at"] is not None)
    check("banned profile hidden from others", not db.can_view(viewer, bad, "profile"))
    check("banned log hidden from others", not db.can_view(None, bad, "log"))
    check("banned user missing from search", "d_bad" not in [u["username"] for u in db.search_users("d_bad", viewer)])
    check("banned user's follow request is hidden",
          db.get_follow_requests(friend) == [] and db.count_follow_requests(friend) == 0)
    check("nothing was deleted", db.get_user_by_id(bad) is not None)
    fan = make_user("d_fan_of_bad")
    db.unban_user(bad)
    db.follow(fan, bad)
    db.follow(bad, fan)
    db.ban_user(bad)
    check("banned users don't count as followers or following",
          db.count_followers(fan) == 0 and db.count_following(fan) == 0)
    db.unban_user(bad)
    check("unban brings them back", db.can_view(viewer, bad, "profile")
          and db.count_follow_requests(friend) == 1)

run("D.3  banning", test_ban)


def test_reports():
    a, b = make_user("d_rep_a"), make_user("d_rep_b")
    entry = log_movie(b, 7001)
    check("report a review", db.report(a, "review", entry, "spoilers", "  ruins the ending  "))
    check("only one report per person per item", not db.report(a, "review", entry, "spam"))
    check("unknown reason refused", not db.report(a, "user", b, "i_dont_like_them"))
    check("unknown type refused", not db.report(a, "movie", 1, "spam"))
    check("can't report yourself", not db.report(a, "user", a, "spam"))
    check("report a user", db.report(a, "user", b, "harassment"))
    db.report(b, "review", entry, "other")   # another person reports the same review

    open_reports = db.get_open_reports()
    mine = [r for r in open_reports if r["target_type"] == "review" and r["target_id"] == entry]
    check("open reports listed with reporter names",
          sorted(r["reporter_name"] for r in mine) == ["d_rep_a", "d_rep_b"])
    check("details are trimmed", any(r["details"] == "ruins the ending" for r in mine))

    db.hide_review(entry)
    db.resolve_reports("review", entry, "hidden")
    conn = db.get_connection()
    hidden_at = conn.execute("SELECT hidden_at FROM log_entries WHERE id = ?", (entry,)).fetchone()[0]
    conn.close()
    check("hiding sets hidden_at (nothing deleted)", hidden_at is not None)
    check("all reports about it are closed together",
          not [r for r in db.get_open_reports() if r["target_type"] == "review" and r["target_id"] == entry])
    db.unhide_review(entry)
    conn = db.get_connection()
    hidden_at = conn.execute("SELECT hidden_at FROM log_entries WHERE id = ?", (entry,)).fetchone()[0]
    conn.close()
    check("unhide restores it", hidden_at is None)

    db.resolve_reports("user", b, "dismissed")
    check("dismissed report closed", db.get_report(
        [r for r in open_reports if r["target_type"] == "user"][0]["id"])["status"] == "dismissed")
    try:
        db.resolve_reports("user", b, "deleted")
        check("unknown status refused", False)
    except ValueError:
        check("unknown status refused", True)

    # Deleting cleans up reports made BY and ABOUT someone
    c = make_user("d_rep_c")
    entry_c = log_movie(c, 7002)
    db.report(a, "review", entry_c, "spam")
    db.report(a, "user", c, "spam")
    db.report(c, "user", a, "spam")
    db.delete_user(c)
    conn = db.get_connection()
    left = conn.execute("SELECT COUNT(*) FROM reports WHERE reporter_id = ?"
                        " OR (target_type = 'user' AND target_id = ?)"
                        " OR (target_type = 'review' AND target_id = ?)",
                        (c, c, entry_c)).fetchone()[0]
    conn.close()
    check("deleting a user removes reports by and about them", left == 0)

    entry_d = log_movie(a, 7003)
    db.report(b, "review", entry_d, "spam")
    db.delete_log_entry(a, entry_d)
    check("deleting a log entry removes reports about its review",
          not [r for r in db.get_open_reports() if r["target_type"] == "review" and r["target_id"] == entry_d])

run("D.4  reports and hiding", test_reports)


def test_rate_limits():
    db.clean_rate_events()
    for action, (limit, seconds) in db.RATE_LIMITS.items():
        actor = f"user:rl_{action}"
        allowed = sum(db.rate_limit_ok(actor, action) for _ in range(limit))
        check(f"{action}: first {limit} allowed", allowed == limit)
        check(f"{action}: number {limit + 1} refused", not db.rate_limit_ok(actor, action))
    check("someone else isn't affected", db.rate_limit_ok("user:rl_other", "comment"))
    check("a different action isn't affected", db.rate_limit_ok("user:rl_comment", "follow"))

    # Old events stop counting: pretend this person's comments were 2 minutes ago
    conn = db.get_connection()
    conn.execute("UPDATE rate_events SET created_at = datetime('now', '-2 minutes')"
                 " WHERE actor = 'user:rl_comment' AND action = 'comment'")
    conn.commit()
    conn.close()
    check("limit resets after its time window", db.rate_limit_ok("user:rl_comment", "comment"))

    conn = db.get_connection()
    conn.execute("UPDATE rate_events SET created_at = datetime('now', '-2 days') WHERE actor = 'user:rl_like'")
    conn.commit()
    db.clean_rate_events()
    left = conn.execute("SELECT COUNT(*) FROM rate_events WHERE actor = 'user:rl_like'").fetchone()[0]
    conn.close()
    check("clean_rate_events removes events older than a day", left == 0)

run("D.5  rate limits", test_rate_limits)


def test_reviews():
    writer, other = make_user("d_writer"), make_user("d_other")
    entry = log_movie(writer, 8001, "Review Me")
    check("save your own review", db.save_review(writer, entry, "  Loved the ending!  ", True))
    row = db.get_entry_by_id(entry)
    check("spaces trimmed, spoilers saved", row["review"] == "Loved the ending!" and row["has_spoilers"] == 1)
    check("can't write a review on someone else's entry",
          not db.save_review(other, entry, "hacked", False) and db.get_entry_by_id(entry)["review"] == "Loved the ending!")
    check("listed for the movie", [r["review"] for r in db.get_movie_reviews(8001)] == ["Loved the ending!"])
    check("listed with the writer's name", db.get_movie_reviews(8001)[0]["username"] == "d_writer")
    check("notes are never in the list", "notes" not in db.get_movie_reviews(8001)[0].keys())

    db.hide_review(entry)
    check("hidden reviews aren't listed", db.get_movie_reviews(8001) == [])
    db.save_review(writer, entry, "Changed one word", False)
    check("editing doesn't undo an admin's hide", db.get_entry_by_id(entry)["hidden_at"] is not None)
    db.unhide_review(entry)

    db.ban_user(writer)
    check("banned writers' reviews aren't listed", db.get_movie_reviews(8001) == [])
    db.unban_user(writer)

    db.save_review(writer, entry, "   ", True)
    row = db.get_entry_by_id(entry)
    check("empty box removes the review", row["review"] is None and row["has_spoilers"] == 0)
    check("no review, not listed", db.get_movie_reviews(8001) == [])

    db.add_log_entry(other, {"tmdb_id": 8002, "title": "Logged With Review", "year": 2000,
                             "bucket": "fine", "position": 0, "my_rating": 6, "date_watched": "",
                             "notes": "", "runtime": 90, "genres": [], "cast": [], "director": "",
                             "keywords": [], "poster_path": "", "review": " Fine! ", "has_spoilers": True})
    row = db.get_log_entry(other, 8002)
    check("a review can be saved when logging", row["review"] == "Fine!" and row["has_spoilers"] == 1)
    log_movie(other, 8003, "No Review")
    check("logging without a review still works", db.get_log_entry(other, 8003)["review"] is None)

run("D.6  reviews", test_reviews)


def test_pending_logs():
    u = make_user("d_ranker")
    check("nothing waiting at first", db.get_pending(u) is None)
    big = {"title": "Long", "review": "字" * 2000, "notes": "n" * 5000}
    db.save_pending(u, big)
    check("a big movie waits in the database intact", db.get_pending(u) == big)
    db.save_pending(u, {"title": "Newer"})
    check("a new one replaces the old", db.get_pending(u) == {"title": "Newer"})
    db.clear_pending(u)
    check("cleared when ranking finishes", db.get_pending(u) is None)
    db.save_pending(u, {"title": "Left behind"})
    db.delete_user(u)
    conn = db.get_connection()
    left = conn.execute("SELECT COUNT(*) FROM pending_logs WHERE user_id = ?", (u,)).fetchone()[0]
    conn.close()
    check("deleting the account removes it (CASCADE)", left == 0)

run("D.7  the movie being ranked waits in the database", test_pending_logs)


def test_bio():
    u, other = make_user("d_bio"), make_user("d_bio_reader")
    check("no bio to start", db.get_user_by_id(u)["bio"] is None)
    db.update_bio(u, "  cozy rom-com\nfan   🍡 ")
    check("saved on one line, trimmed", db.get_user_by_id(u)["bio"] == "cozy rom-com fan 🍡")
    check("public account: anyone can see the bio", db.can_view(None, u, "bio"))
    db.update_privacy(u, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
    check("private account: strangers can't", not db.can_view(other, u, "bio"))
    db.follow(other, u)
    db.approve_request(u, other)
    check("approved followers can", db.can_view(other, u, "bio"))
    db.hide_bio(u)
    check("hiding sets bio_hidden_at, keeps the text",
          db.get_user_by_id(u)["bio_hidden_at"] is not None and db.get_user_by_id(u)["bio"])
    db.update_bio(u, "new words")
    check("editing doesn't undo the hide", db.get_user_by_id(u)["bio_hidden_at"] is not None)
    check("listed in hidden content", u in [x["id"] for x in db.get_hidden_content()["bios"]])
    db.unhide_bio(u)
    check("restore", db.get_user_by_id(u)["bio_hidden_at"] is None)
    db.update_bio(u, "   ")
    check("empty box removes the bio", db.get_user_by_id(u)["bio"] is None)

run("D.8  bio", test_bio)


def test_review_holds_and_cleanup():
    u = make_user("d_hold")
    entry = log_movie(u, 9001, "Held")
    db.save_review(u, entry, "rude words", False)
    db.hide_review(entry)
    db.delete_log_entry(u, entry)
    db.add_log_entry(u, {"tmdb_id": 9001, "title": "Held", "year": 2000, "bucket": "loved",
                         "position": 0, "my_rating": 8, "date_watched": "", "notes": "", "runtime": 90,
                         "genres": [], "cast": [], "director": "", "keywords": [], "poster_path": "",
                         "review": "rude words"})
    again = db.get_log_entry(u, 9001)
    check("deleting + logging again can't bring a hidden review back", again["hidden_at"] is not None)
    check("so it's not listed", db.get_movie_reviews(9001) == [])
    db.unhide_review(again["id"])
    db.delete_log_entry(u, again["id"])
    log_movie(u, 9001, "Held")
    check("after an admin restores it, the hold is gone", db.get_log_entry(u, 9001)["hidden_at"] is None)
    check("line breaks count once (\\r\\n -> \\n)", db.clean_review("a\r\nb") == "a\nb")

    # Banning closes reports about the user AND their reviews
    bad, rep = make_user("d_ban_rev"), make_user("d_ban_rep")
    e = log_movie(bad, 9002)
    db.save_review(bad, e, "spam spam", False)
    db.report(rep, "review", e, "spam")
    db.report(rep, "user", bad, "spam")
    db.ban_user(bad)
    db.resolve_reports_about_user(bad, "hidden")
    check("ban closes reports about their reviews too",
          not [r for r in db.get_open_reports() if r["target_id"] in (e, bad)
               and r["reporter_id"] == rep])

run("D.9  review holds, line breaks, ban cleanup", test_review_holds_and_cleanup)


# ---------------------------------------------------------------------------
# PHASE E: posts, feed, likes, comments, notifications
# ---------------------------------------------------------------------------
def make_post(uid, tmdb_id, title="A Film", caption=None, photos=(), spoilers=False):
    return db.create_post(uid, {"tmdb_id": tmdb_id, "title": title, "year": "2000", "poster_path": ""},
                          caption, spoilers, photos)


def test_posts_basics():
    check("migration 11 ran", db.get_connection().execute("PRAGMA user_version").fetchone()[0] >= 11)
    a = make_user("e_p_a")
    post = make_post(a, 9050, "Dune", "  at the cinema!\r\nso loud  ", photos=("x1.webp", "x2.webp"))
    got = db.get_post(a, post)
    check("caption saved, trimmed, line breaks counted once", got["caption"] == "at the cinema!\nso loud")
    check("photos come back in order", got["photos"] == ["x1.webp", "x2.webp"])
    check("not logged yet: no verdict shown", got["bucket"] is None and got["rating"] is None)
    again = make_post(a, 9050, "Dune", "rewatch")
    check("you can post about the same movie again", again != post and db.get_post(a, again) is not None)
    check("spoilers only count with a caption", db.get_post(a, make_post(a, 9051, spoilers=True))["has_spoilers"] == 0)
    for bad in ({"caption": "x" * 1001}, {"photos": ("1", "2", "3", "4", "5")}):
        try:
            make_post(a, 9052, **bad)
            check(f"refused: {list(bad)[0]}", False)
        except ValueError:
            check(f"refused: {list(bad)[0]}", True)

    # The author's verdict, only when the viewer may see it
    log_movie(a, 9050, "Dune")
    viewer = make_user("e_p_viewer")
    check("logged it: bucket and rank score show", db.get_post(viewer, post)["rating"] == 10.0
          and db.get_post(viewer, post)["my_rating"] == 8.0)
    db.update_privacy(a, is_private=False, show_log=True, show_ratings=False, show_watchlist=True)
    check("ratings not shared: 1-10 hidden, score still shown",
          db.get_post(viewer, post)["my_rating"] is None and db.get_post(viewer, post)["rating"] == 10.0)
    db.update_privacy(a, is_private=False, show_log=False, show_ratings=False, show_watchlist=True)
    p = db.get_post(viewer, post)
    check("log switched off: the post still shows, without the verdict",
          p is not None and p["bucket"] is None and p["rating"] is None)
    check("...but the author still sees their own", db.get_post(a, post)["rating"] == 10.0)

    # Deleting a log entry doesn't touch posts
    db.delete_log_entry(a, db.get_log_entry(a, 9050)["id"])
    check("deleting the log entry keeps the post", db.get_post(a, post) is not None)

    # Delete post: only the author, returns its photo names
    stranger = make_user("e_p_stranger")
    check("someone else can't delete it", db.delete_post(stranger, post) is None)
    db.like(viewer, post)
    db.add_comment(viewer, post, "nice")
    check("the author can, and gets the photo names back", db.delete_post(a, post) == ["x1.webp", "x2.webp"])
    conn = db.get_connection()
    left = [conn.execute(f"SELECT COUNT(*) FROM {t} WHERE post_id = ?", (post,)).fetchone()[0]
            for t in ("post_photos", "likes", "comments", "notifications")]
    conn.close()
    check("its photos rows, likes, comments and notifications are gone", left == [0, 0, 0, 0], str(left))
    check("get_post_by_photo finds a photo's post", db.get_post_by_photo("x1.webp") is None
          and db.get_post_by_photo("nope") is None)

run("E.0  posts: caption, photos, verdict, delete", test_posts_basics)


def test_feed_privacy():
    me = make_user("e_me")
    pub = make_user("e_pub")                       # public, I follow
    priv = make_user("e_priv", private=True)       # private, I'm accepted
    asked = make_user("e_asked", private=True)     # private, request still waiting
    stranger = make_user("e_stranger")             # public, I don't follow
    blocker = make_user("e_blocker")               # I follow, then they block me
    banned = make_user("e_banned")                 # I follow, then banned
    nolog = make_user("e_nolog")                   # I follow, log switched off (posts still show)
    hidden = make_user("e_hiddenpost")             # I follow, their post is hidden by an admin

    for u in (pub, priv, asked, blocker, banned, nolog, hidden):
        db.follow(me, u)
    db.approve_request(priv, me)
    ids = {name: make_post(u, 9100 + i, name) for i, (name, u) in enumerate(
        [("me", me), ("pub", pub), ("priv", priv), ("asked", asked), ("stranger", stranger),
         ("blocker", blocker), ("banned", banned), ("nolog", nolog), ("hidden", hidden)])}
    db.block(blocker, me)
    db.ban_user(banned)
    db.update_privacy(nolog, is_private=False, show_log=False, show_ratings=True, show_watchlist=True)
    db.hide_post(ids["hidden"])

    posts, more = db.get_feed(me)
    seen = {p["title"] for p in posts}
    check("feed shows my posts, public follows, accepted private follows, and log-off accounts",
          {"me", "pub", "priv", "nolog"} <= seen, str(seen))
    for name in ("asked", "stranger", "blocker", "banned", "hidden"):
        check(f"feed skips: {name}", name not in seen)
    check("no second page yet", more is False)
    for name, post in ids.items():
        allowed = db.get_post(me, post) is not None
        # A public stranger isn't in the feed (not followed) but their post is open to all
        expected = name in seen or name == "stranger"
        check(f"get_post allows only what you may see: {name}", allowed == expected)
    check("logged-out visitor can see a public post", db.get_post(None, ids["pub"]) is not None)
    check("...but not a private one", db.get_post(None, ids["priv"]) is None)
    check("hidden posts are hidden from their author too", db.get_post(hidden, ids["hidden"]) is None)
    db.unhide_post(ids["hidden"])
    check("restoring brings it back", db.get_post(me, ids["hidden"]) is not None)
    check("restored posts leave the admin's Restore list",
          ids["hidden"] not in [p["id"] for p in db.get_hidden_content()["posts"]])

    # Paging: 25 posts -> 20, then 5
    pager = make_user("e_pager")
    for i in range(25):
        make_post(pager, 9200 + i, f"page {i}")
    first, more1 = db.get_feed(pager)
    second, more2 = db.get_feed(pager, page=2)
    check("page 1 has 20 and says there's more", len(first) == 20 and more1)
    check("page 2 has the last 5", len(second) == 5 and not more2)
    check("no post on both pages", not {p["id"] for p in first} & {p["id"] for p in second})

run("E.1  feed only shows posts you may see", test_feed_privacy)


def test_likes():
    a, b = make_user("e_liker"), make_user("e_owner")
    db.update_privacy(b, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
    post = make_post(b, 9300, "Liked")
    check("can't like a post you can't see", db.like(a, post) is False)
    db.follow(a, b); db.approve_request(b, a)
    check("first like counts", db.like(a, post) is True)
    check("liking twice doesn't add a second like", db.like(a, post) is False
          and db.get_post(a, post)["like_count"] == 1)
    check("shows as liked by me", db.get_post(a, post)["liked_by_me"])
    likes = [n for n in db.get_notifications(b) if n["kind"] == "like"]
    check("owner gets one like notification", len(likes) == 1 and likes[0]["post_id"] == post)
    db.unlike(a, post)
    check("unlike removes the like and its notification",
          db.get_post(a, post)["like_count"] == 0
          and not [n for n in db.get_notifications(b) if n["kind"] == "like"])
    db.like(b, post)
    check("liking your own post doesn't notify you",
          not [n for n in db.get_notifications(b) if n["kind"] == "like"])

run("E.2  likes", test_likes)


def test_comments():
    a, b, c = make_user("e_cmt_a"), make_user("e_cmt_owner"), make_user("e_cmt_c")
    post = make_post(b, 9400, "Chatty")
    check("empty comment refused", db.add_comment(a, post, "   ") is None)
    check("501 characters refused", db.add_comment(a, post, "x" * 501) is None)
    check("500 characters with line breaks fits",
          db.add_comment(a, post, ("ab\r\n" * 167)[:-2]) is not None)
    first = db.add_comment(a, post, "so good")
    other = db.add_comment(c, post, "agreed")
    check("comment count", db.get_post(a, post)["comment_count"] == 3)
    check("owner notified about comments",
          len([n for n in db.get_notifications(b) if n["kind"] == "comment"]) == 3)
    check("a stranger can't delete someone's comment", db.delete_comment(c, first) is False)
    check("authors can delete their own comment", db.delete_comment(a, first) is True)
    check("post owners can delete any comment on their post", db.delete_comment(b, other) is True)
    check("deleted comments' notifications go too",
          len([n for n in db.get_notifications(b) if n["kind"] == "comment"]) == 1)

    hidden = db.add_comment(c, post, "rude")
    db.hide_comment(hidden)
    check("hidden comment isn't listed or counted",
          hidden not in [x["id"] for x in db.get_comments(post)]
          and db.get_post(a, post)["comment_count"] == 1)
    check("hidden comment is in the admin's Restore list",
          hidden in [x["id"] for x in db.get_hidden_content()["comments"]])
    db.unhide_comment(hidden)
    check("restoring brings it back", hidden in [x["id"] for x in db.get_comments(post)])

    db.ban_user(c)
    check("banned writers' comments disappear", all(x["user_id"] != c for x in db.get_comments(post)))

run("E.3  comments", test_comments)


def test_notifications():
    a, b = make_user("e_n_a"), make_user("e_n_b", private=True)
    db.follow(a, b)
    check("follow request notifies", [n["kind"] for n in db.get_notifications(b)] == ["follow_request"])
    db.approve_request(b, a)
    check("approving removes the request notification",
          not [n for n in db.get_notifications(b) if n["kind"] == "follow_request"])
    check("...and tells the follower", [n["kind"] for n in db.get_notifications(a)] == ["request_approved"])

    c = make_user("e_n_c")
    db.follow(a, c); db.unfollow(a, c); db.follow(a, c)
    check("following again doesn't add a second notification",
          len([n for n in db.get_notifications(c) if n["kind"] == "follow"]) == 1)
    check("unread count", db.count_unread_notifications(c) == 1)
    db.mark_notifications_read(c)
    check("opening the page marks them read", db.count_unread_notifications(c) == 0)

    d, e = make_user("e_n_d", private=True), make_user("e_n_e")
    db.follow(e, d); db.unfollow(e, d)
    check("a cancelled request leaves no notification", db.get_notifications(d) == [])

    f, g = make_user("e_n_f"), make_user("e_n_g")
    db.follow(f, g)
    db.block(g, f)
    check("no notifications shown from someone with a block", db.get_notifications(g) == []
          and db.count_unread_notifications(g) == 0)
    db.notify(g, f, "like")
    check("and no new ones made", db.get_notifications(g) == [])
    db.notify(f, f, "follow")
    check("never notified about yourself", db.get_notifications(f) == [])

    h, i = make_user("e_n_h"), make_user("e_n_i")
    post = make_post(h, 9450, "Hidden later")
    db.like(i, post)
    db.hide_post(post)
    check("notifications about a hidden post disappear", db.get_notifications(h) == [])

run("E.4  notifications", test_notifications)


def test_account_cleanup():
    c, d = make_user("e_del_c"), make_user("e_del_d")
    mine = make_post(c, 9501, photos=("c1.webp",))
    theirs = make_post(d, 9502)
    db.like(d, mine); written_on_mine = db.add_comment(d, mine, "hi")
    db.like(c, theirs); written = db.add_comment(c, theirs, "hello")
    db.report(d, "comment", written, "spam")
    db.report(d, "post", mine, "spam")
    db.report(c, "comment", written_on_mine, "spam")
    check("photo names to delete are found first", db.get_user_post_photos(c) == ["c1.webp"])
    db.delete_user(c)
    conn = db.get_connection()
    rows = [conn.execute(sql, (c, mine)).fetchone()[0] for sql in (
        "SELECT COUNT(*) FROM posts WHERE user_id = ? OR id = ?",
        "SELECT COUNT(*) FROM likes WHERE user_id = ? OR post_id = ?",
        "SELECT COUNT(*) FROM comments WHERE user_id = ? OR post_id = ?",
        "SELECT COUNT(*) FROM notifications WHERE actor_id = ? OR post_id = ?")]
    check("deleting an account leaves no posts, likes, comments or notifications", rows == [0, 0, 0, 0], str(rows))
    check("...or reports about their posts and comments",
          conn.execute("SELECT COUNT(*) FROM reports WHERE (target_type = 'comment' AND target_id IN (?, ?))"
                       " OR (target_type = 'post' AND target_id = ?)",
                       (written, written_on_mine, mine)).fetchone()[0] == 0)
    conn.close()

run("E.5  deleting an account cleans up", test_account_cleanup)


def test_review_fixes_e():
    # Going public clears waiting requests from notifications and tells the followers
    a, b = make_user("e_r_a"), make_user("e_r_b", private=True)
    db.follow(a, b)
    db.update_privacy(b, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
    check("going public clears follow request notifications",
          not [n for n in db.get_notifications(b) if n["kind"] == "follow_request"])
    check("...and tells the follower they're in",
          [n["kind"] for n in db.get_notifications(a)] == ["request_approved"])

    # Blocking deletes notifications between them, so unblocking can't bring them back
    c, d = make_user("e_r_c"), make_user("e_r_d")
    db.follow(c, d)
    db.block(d, c); db.unblock(d, c)
    check("unblocking doesn't bring old notifications back", db.get_notifications(d) == [])

    # Counts leave out people with a block
    owner, fan, viewer = make_user("e_r_o"), make_user("e_r_fan"), make_user("e_r_v")
    post = make_post(owner, 9600)
    db.like(fan, post); db.add_comment(fan, post, "hi")
    db.block(owner, fan)
    check("like count matches the Liked by list after a block",
          db.get_post(owner, post)["like_count"] == len(db.get_likers(post)) - 1 == 0)
    db.unblock(owner, fan)
    db.block(viewer, fan)
    check("comments from someone you blocked aren't counted", db.get_post(viewer, post)["comment_count"] == 0)
    check("...but others still see them counted", db.get_post(owner, post)["comment_count"] == 1)

    check("a huge page number doesn't crash", db.get_feed(owner, page=10 ** 20) == ([], False))
    conn = db.get_connection()
    check("deleted rows are overwritten (secure_delete on)",
          conn.execute("PRAGMA secure_delete").fetchone()[0] == 1)
    conn.execute("INSERT INTO rate_events (actor, action, created_at) VALUES ('ip:old', 'signup', datetime('now', '-2 days'))")
    conn.commit()
    db.rate_limit_ok("ip:new", "signup")
    check("rate-limit notes older than a day are deleted as new ones arrive",
          conn.execute("SELECT COUNT(*) FROM rate_events WHERE actor = 'ip:old'").fetchone()[0] == 0)
    conn.close()

    # Banning closes reports about their posts too
    bad, rep = make_user("e_r_bad"), make_user("e_r_rep")
    bad_post = make_post(bad, 9700)
    db.report(rep, "post", bad_post, "spam")
    db.ban_user(bad); db.resolve_reports_about_user(bad, "hidden")
    check("ban closes reports about their posts",
          not [r for r in db.get_open_reports() if r["target_type"] == "post" and r["target_id"] == bad_post])

run("E.6  review fixes", test_review_fixes_e)


# ---------------------------------------------------------------------------
print(f"\n{passed} passed, {failed} failed")
if failed == 0:
    print("All of Part 16 works!")
os.remove(db.DB_FILE)

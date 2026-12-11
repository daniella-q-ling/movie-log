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
print(f"\n{passed} passed, {failed} failed")
if failed == 0:
    print("All of Part 16 works!")
os.remove(db.DB_FILE)

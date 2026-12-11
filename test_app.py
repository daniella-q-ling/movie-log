"""
test_app.py: checks the website's PAGES (not just the database functions).

Run with:  python test_app.py

Like test_db.py, it uses its own throwaway database (test_app.db), so your
real movielog.db is never touched. Flask's "test client" acts like a browser:
it loads pages and we look at the HTML that comes back.
These tests don't call TMDB.
"""

import os
import db

db.DB_FILE = "test_app.db"                 # use a throwaway database
if os.path.exists(db.DB_FILE):
    os.remove(db.DB_FILE)

import app as appmod                       # importing app runs db.init_db()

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


def browser(user_id=None):
    """A fresh pretend browser, logged in as user_id (or logged out if None)."""
    client = appmod.app.test_client()
    if user_id is not None:
        with client.session_transaction() as s:
            s["user_id"] = user_id
            s["username"] = db.get_user_by_id(user_id)["username"]
    return client


def page(client, url):
    return client.get(url).get_data(as_text=True)


# ---------------------------------------------------------------------------
# Set up: an owner with a logged movie (with a secret note, a rating) and a
# watchlist movie, plus a stranger.
SECRET = "SECRET-NOTE-do-not-leak"
owner = db.create_user("olive", "h", age_confirmed=True)
stranger = db.create_user("sid", "h", age_confirmed=True)
db.add_log_entry(owner, {
    "tmdb_id": 129, "title": "Spirited Away", "year": 2001, "bucket": "loved",
    "position": 0, "my_rating": 9.5, "date_watched": "2026-01-01", "notes": SECRET,
    "runtime": 125, "genres": [], "cast": [], "director": "", "keywords": [],
    "poster_path": "",
})
db.add_to_watchlist(owner, {"id": 4935, "title": "Howl's Moving Castle",
                            "year": "2004", "poster_path": ""})

PROFILE = "/u/olive"
viewers = {"logged out": None, "stranger": stranger, "owner": owner}


def all_tabs(client):
    """The HTML of every tab of olive's profile, glued together."""
    return "".join(page(client, f"{PROFILE}?tab={t}")
                   for t in ["rankings", "ratings", "watchlist"])


# ---------------------------------------------------------------------------
def test_public_everything_on():
    db.update_privacy(owner, is_private=False, show_log=True,
                      show_ratings=True, show_watchlist=True)
    for who, viewer in viewers.items():
        html = all_tabs(browser(viewer))
        check(f"{who} sees the log", "Spirited Away" in html)
        check(f"{who} sees the rating", "9.50/10" in html)
        check(f"{who} sees the watchlist", "Howl&#39;s Moving Castle" in html)

run("Public account, everything shared", test_public_everything_on)


def test_public_some_off():
    db.update_privacy(owner, is_private=False, show_log=True,
                      show_ratings=False, show_watchlist=False)
    for who in ["logged out", "stranger"]:
        html = all_tabs(browser(viewers[who]))
        check(f"{who} still sees the log", "Spirited Away" in html)
        check(f"{who} can't see the rating", "9.50/10" not in html,
              "public_movie() should only copy my_rating when ratings are shared")
        check(f"{who} can't see the watchlist", "Howl" not in html,
              "?tab=watchlist must fall back when the watchlist isn't allowed")
    html = all_tabs(browser(owner))
    check("owner still sees rating + watchlist", "9.50/10" in html and "Howl" in html)

run("Public account, ratings + watchlist switched off", test_public_some_off)


def test_private():
    db.update_privacy(owner, is_private=True, show_log=True,
                      show_ratings=True, show_watchlist=True)
    for who in ["logged out", "stranger"]:
        html = all_tabs(browser(viewers[who]))
        check(f"{who} sees the name", "olive" in html)
        check(f"{who} sees 'private'", "This account is private" in html)
        check(f"{who} can't see the log", "Spirited Away" not in html)
        check(f"{who} can't see the watchlist", "Howl" not in html)
    html = all_tabs(browser(owner))
    check("owner sees everything on their private account",
          "Spirited Away" in html and "9.50/10" in html and "Howl" in html)

run("Private account", test_private)


def test_notes_never_leak():
    db.update_privacy(owner, is_private=False, show_log=True,
                      show_ratings=True, show_watchlist=True)
    for who, viewer in viewers.items():
        check(f"{who}: note not on any profile tab", SECRET not in all_tabs(browser(viewer)))

run("Private notes never on a profile", test_notes_never_leak)


def test_profile_urls():
    client = browser()
    r = client.get("/u/OLIVE")
    check("capitals redirect to the real name", r.status_code == 302
          and r.headers["Location"].endswith("/u/olive"))
    check("unknown user is a 404", client.get("/u/nobody").status_code == 404)

run("Profile addresses", test_profile_urls)


def test_privacy_notice():
    import re
    # An account from before Phase B: reset its flag the way migration 2 left it
    old = db.create_user("pat", "h")
    conn = db.get_connection()
    conn.execute("UPDATE users SET seen_privacy_notice = 0 WHERE id = ?", (old,))
    conn.commit()
    conn.close()

    client = browser(old)
    html = page(client, "/log")
    check("old account sees the notice", "Your account is private" in html)
    check("new account doesn't", "Your account is private" not in page(browser(stranger), "/log"))

    token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = client.post("/privacy-notice/dismiss", data={"csrf_token": token},
                    headers={"Referer": "http://localhost/log"})
    check("'Got it' goes back to the same page", r.headers["Location"].endswith("/log"))
    check("notice gone after 'Got it'", "Your account is private" not in page(client, "/log"))

run("One-time privacy notice", test_privacy_notice)


def test_stale_sessions():
    # Renamed in "another browser": this browser should catch up by itself
    quinn = db.create_user("quinn", "h")
    laptop = browser(quinn)
    db.change_username(quinn, "quinn_films")          # done on the "phone"
    html = page(laptop, "/settings")
    check("nav shows the new name", "quinn_films" in html)
    with laptop.session_transaction() as s:
        check("remembered name refreshed", s["username"] == "quinn_films")

    # Deleted in "another browser": this browser should be logged out
    db.delete_user(quinn)
    r = laptop.get("/settings")
    check("deleted account: sent to log in", r.status_code == 302
          and "/login" in r.headers["Location"])
    with laptop.session_transaction() as s:
        check("deleted account: logged out", "user_id" not in s)

run("Sessions catch up with renames and deletions", test_stale_sessions)


import re


def post(client, url, form_page):
    """Press a POST button: get a CSRF token from form_page, then post to url."""
    token = re.search(r'name="csrf_token" value="([^"]+)"', page(client, form_page)).group(1)
    return client.post(url, data={"csrf_token": token})


def test_follow_pages():
    rosa = db.create_user("rosa", "h")                       # public
    tom = db.create_user("tom", "h")
    rosa_b, tom_b = browser(rosa), browser(tom)

    check("profile shows a Follow button", 'action="/u/rosa/follow"' in page(tom_b, "/u/rosa"))
    post(tom_b, "/u/rosa/follow", "/u/rosa")
    html = page(tom_b, "/u/rosa")
    check("after following: shows 'Following'", ">Following</button>" in html)
    check("rosa's follower count is 1", "<strong>1</strong> follower<" in html)
    check("tom is on rosa's followers list", "tom" in page(browser(), "/u/rosa/followers"))

    post(rosa_b, "/u/tom/follow", "/u/tom")
    check("both follow each other: Friends badge", "friend-badge" in page(tom_b, "/u/rosa"))

    post(tom_b, "/u/rosa/unfollow", "/u/rosa")
    check("unfollow: back to a Follow button", ">Following</button>" not in page(tom_b, "/u/rosa"))

run("Follow and unfollow from a profile", test_follow_pages)


def test_request_pages():
    uma = db.create_user("uma", "h")
    db.update_privacy(uma, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
    db.add_log_entry(uma, {"tmdb_id": 8392, "title": "My Neighbor Totoro", "year": 1988,
                           "bucket": "loved", "position": 0, "my_rating": 9, "date_watched": "",
                           "notes": "", "runtime": 86, "genres": [], "cast": [], "director": "",
                           "keywords": [], "poster_path": ""})
    vic = db.create_user("vic", "h")
    uma_b, vic_b = browser(uma), browser(vic)

    check("private profile offers 'Request to follow'", "Request to follow" in page(vic_b, "/u/uma"))
    check("private followers list is hidden from strangers",
          vic_b.get("/u/uma/followers").status_code == 404)
    post(vic_b, "/u/uma/follow", "/u/uma")
    check("after asking: shows 'Requested'", ">Requested</button>" in page(vic_b, "/u/uma"))
    check("still can't see the log", "Totoro" not in page(vic_b, "/u/uma"))
    check("uma sees a request count in the menu", 'class="count-bubble">1<' in page(uma_b, "/log"))
    check("uma sees vic on the requests page", "vic" in page(uma_b, "/follow-requests"))

    post(uma_b, f"/follow-requests/{vic}/approve", "/follow-requests")
    check("approved: vic now sees the private log", "Totoro" in page(vic_b, "/u/uma"))
    check("approved: vic can see uma's followers list",
          vic_b.get("/u/uma/followers").status_code == 200)

    wes = db.create_user("wes", "h")
    wes_b = browser(wes)
    post(wes_b, "/u/uma/follow", "/u/uma")
    post(uma_b, f"/follow-requests/{wes}/decline", "/follow-requests")
    check("declined: wes is back to 'Request to follow'", "Request to follow" in page(wes_b, "/u/uma"))

run("Follow requests to a private account", test_request_pages)


def test_block_pages():
    xia = db.create_user("xia", "h")
    yan = db.create_user("yan", "h")
    xia_b, yan_b = browser(xia), browser(yan)
    db.follow(yan, xia)

    post(xia_b, "/u/yan/block", "/u/yan")
    check("blocked person gets 'not found' typing the URL", yan_b.get("/u/xia").status_code == 404)
    check("blocker can't open their profile either", xia_b.get("/u/yan").status_code == 404)
    check("blocked person can't follow by posting directly",
          post(yan_b, "/u/xia/follow", "/log").status_code == 404)
    check("their follow was removed", db.follow_status(yan, xia) is None)
    check("blocked person is in xia's Settings block list", "yan" in page(xia_b, "/settings"))
    check("other people still see xia", browser().get("/u/xia").status_code == 200)

    post(xia_b, f"/blocked/{yan}/unblock", "/settings")
    check("after unblock: profile visible again", yan_b.get("/u/xia").status_code == 200)

run("Blocking from a profile", test_block_pages)


def test_match_card():
    def log(uid, movies):
        for pos, (tmdb_id, title) in enumerate(movies):
            db.add_log_entry(uid, {"tmdb_id": tmdb_id, "title": title, "year": 2000,
                                   "bucket": "loved", "position": pos, "my_rating": None,
                                   "date_watched": "", "notes": "secret note " + title,
                                   "runtime": 90, "genres": [], "cast": [], "director": "",
                                   "keywords": [], "poster_path": ""})
    zoe, ana = db.create_user("zoe", "h"), db.create_user("ana", "h")
    for uid in (zoe, ana):
        db.update_privacy(uid, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
    films = [(900 + i, f"Film {i}") for i in range(4)]
    log(zoe, films)
    log(ana, films)
    zoe_b = browser(zoe)
    html = page(zoe_b, "/u/ana")
    check("4 shared: asks to log more", "Log more movies together" in html and "% match" not in html)

    log(zoe, [(950, "Film X")])
    log(ana, [(950, "Film X")])
    html = page(zoe_b, "/u/ana")
    check("5 shared, same order: 100% match", "<strong>100%</strong> match" in html)
    check("shows Movies you both loved", "Movies you both loved" in html and "Film X" in html)
    check("no notes in the match card", "secret note" not in html)
    check("logged-out visitors see no match", "match-card" not in page(browser(), "/u/ana"))
    check("no match on your own profile", "match-card" not in page(zoe_b, "/u/zoe"))

    # Ana hides her log: the match needs both people's rankings
    db.update_privacy(ana, is_private=False, show_log=False, show_ratings=False, show_watchlist=True)
    check("hidden log: no match", "match-card" not in page(zoe_b, "/u/ana"))
    db.update_privacy(ana, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
    db.update_privacy(zoe, is_private=False, show_log=False, show_ratings=False, show_watchlist=True)
    check("viewer hides their log: no match either", "match-card" not in page(zoe_b, "/u/ana"))

run("Match score on profiles", test_match_card)


# ---------------------------------------------------------------------------
print(f"\n{passed} passed, {failed} failed")
if failed == 0:
    print("All page tests pass!")
os.remove(db.DB_FILE)

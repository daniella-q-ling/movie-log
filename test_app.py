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
                   for t in ["posts", "ratings", "watchlist", "diary"])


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
    check("approved: vic now sees the private log", "Totoro" in page(vic_b, "/u/uma?tab=ratings"))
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
    check("score shown, details folded under More info",
          "<summary>More info</summary>" in html and "You both loved" in html and "Film X" in html)
    check("no notes in the match card", "secret note" not in html)
    check("logged-out visitors see no match", "match-card" not in page(browser(), "/u/ana"))
    check("no match on your own profile", "match-card" not in page(zoe_b, "/u/zoe"))

    # Ana hides her log: the match needs both people's rankings
    db.update_privacy(ana, is_private=False, show_log=False, show_ratings=False, show_watchlist=True)
    check("hidden log: no match", "match-card" not in page(zoe_b, "/u/ana"))
    db.update_privacy(ana, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
    db.update_privacy(zoe, is_private=False, show_log=False, show_ratings=False, show_watchlist=True)
    check("viewer hides their log: no match either", "match-card" not in page(zoe_b, "/u/ana"))

    # Friends-only setting, saved through the Settings form
    db.update_privacy(zoe, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
    check("anyone (default): match shows", "match-card" in page(zoe_b, "/u/ana"))
    ana_b = browser(ana)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page(ana_b, "/settings")).group(1)
    ana_b.post("/settings", data={"csrf_token": token, "show_log": "on", "show_ratings": "on",
                                  "show_watchlist": "on", "match_with": "friends"})
    check("settings form saves friends only", db.get_user_by_id(ana)["match_friends_only"] == 1)
    check("friends only: stranger sees no match", "match-card" not in page(zoe_b, "/u/ana"))
    ana_b.post("/settings", data={"csrf_token": token, "show_log": "on", "show_ratings": "on",
                                  "show_watchlist": "on"})   # an old form, no match choice
    check("a form without the match choice leaves it alone",
          db.get_user_by_id(ana)["match_friends_only"] == 1)
    db.follow(zoe, ana)
    db.follow(ana, zoe)
    check("friends only: friends see it", "match-card" in page(zoe_b, "/u/ana"))

run("Match score on profiles", test_match_card)


def test_ranking_places():
    def add(uid, tmdb_id, title, bucket, pos, rating, genres=(), watched=""):
        db.add_log_entry(uid, {"tmdb_id": tmdb_id, "title": title, "year": 2001, "bucket": bucket,
                               "position": pos, "my_rating": rating, "date_watched": watched,
                               "notes": "", "runtime": 90, "genres": list(genres), "cast": [],
                               "director": "", "keywords": [], "poster_path": ""})
    titles = lambda html: re.findall(r'title="([^"(]+?)(?: \(\d+\))?"', html.split('class="binder"')[1]) \
        if 'class="binder"' in html else []
    rows = lambda html: re.findall(r'<a href="/movie/\d+">([^<]+)</a>', html)
    pia = db.create_user("pia", "h")
    db.update_privacy(pia, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
    add(pia, 3000, "Cozy Comedy", "loved", 0, 8.0, ["Comedy"], "2026-03-01")
    add(pia, 3001, "Big Drama", "loved", 1, 9.5, ["Drama"], "2026-01-01")
    add(pia, 3002, "Never Rated", "loved", 2, None, ["Comedy", "Drama"], "2026-05-01")
    add(pia, 3100, "Just Okay", "fine", 0, 6.0, ["Comedy"], "2026-02-01")
    add(pia, 3200, "Terrible But Loved", "disliked", 0, 9.75, ["Horror"], "2026-04-01")
    for i in range(10):                                          # plenty to need Show more
        add(pia, 3300 + i, f"Meh {i}", "disliked", i + 1, 1.0 + i / 10, ["Horror"], f"2025-01-{i + 10}")

    # Tabs: Posts first (Phase E), then Ratings, Watchlist, Diary. No Rankings tab any more.
    html = page(browser(), "/u/pia")
    tab_names = re.findall(r'tab=(\w+)"', html.split('class="profile-tabs"')[1].split("</nav>")[0])
    check("tabs are Posts, Ratings, Watchlist, Diary", tab_names == ["posts", "ratings", "watchlist", "diary"],
          str(tab_names))

    # Ratings tab: everything ranked by rating
    html = page(browser(), "/u/pia?tab=ratings")
    got = rows(html)
    check("ratings: every movie is in the page", len(got) == 15, str(len(got)))
    check("ratings: ranked by rating across buckets",
          got[:3] == ["Terrible But Loved", "Big Drama", "Cozy Comedy"], str(got[:3]))
    check("ratings: unrated movie last, 'not rated'", got[-1] == "Never Rated" and "not rated" in html)
    check("ratings: #place and exact rating", ">#1 · 9.75/10<" in html)
    check("ratings: every movie has its icon", html.count('class="bucket-icon"') == 15)
    check("ratings: set to show 5, then 10 more", 'data-show-first="5" data-show-step="10"' in html)

    # Diary: a binder of every movie, newest watched first
    html = page(browser(), "/u/pia?tab=diary")
    got = titles(html)
    check("diary: every movie, newest watched first",
          len(got) == 15 and got[:3] == ["Never Rated", "Terrible But Loved", "Cozy Comedy"], str(got[:3]))
    check("diary: filter by feeling",
          titles(page(browser(), "/u/pia?tab=diary&bucket=fine")) == ["Just Okay"])
    check("diary: filter by genre",
          sorted(titles(page(browser(), "/u/pia?tab=diary&genre=Drama"))) == ["Big Drama", "Never Rated"])
    check("diary: filter by rating",
          titles(page(browser(), "/u/pia?tab=diary&min_rating=9&sort=rating")) == ["Terrible But Loved", "Big Drama"])
    check("diary: filters combine",
          titles(page(browser(), "/u/pia?tab=diary&bucket=loved&genre=Comedy&sort=title"))
          == ["Cozy Comedy", "Never Rated"])
    html = page(browser(), "/u/pia?tab=diary&bucket=fine&genre=Horror")
    check("diary: nothing matches -> friendly message", "No movies match these filters." in html)
    check("diary: made-up filter values are ignored",
          len(titles(page(browser(), "/u/pia?tab=diary&bucket=<script>&genre=Nope&sort=x"))) == 15)

    # Ratings hidden: no Ratings tab, and the diary can't sort or filter by rating
    db.update_privacy(pia, is_private=False, show_log=True, show_ratings=False, show_watchlist=True)
    html = page(browser(), "/u/pia")
    check("ratings hidden: opens on Watchlist, no Ratings tab", "tab=ratings" not in html)
    html = page(browser(), "/u/pia?tab=diary&min_rating=9&sort=rating")
    check("ratings hidden: rating filter ignored", len(titles(html)) == 15)
    check("ratings hidden: no rating filter or numbers shown",
          'name="min_rating"' not in html and "pocket-rating" not in html and "9.75" not in html)

run("Ratings, Watchlist and Diary tabs", test_ranking_places)


def test_delete_from_movie_page():
    # The movie page normally asks TMDB for details; use made-up ones instead
    # so the test works offline
    import app as app_module
    fake = {"id": 2001, "title": "Fake Film", "overview": "", "poster_path": "",
            "backdrop_path": "", "release_date": "2001-01-01", "runtime": 90,
            "genres": [], "rating": 7.0, "year": 2001}
    saved = {name: getattr(app_module, name)
             for name in ("get_details", "get_cast", "get_reviews", "get_keywords")}
    app_module.get_details = lambda movie_id: fake
    app_module.get_cast = lambda movie_id: []
    app_module.get_reviews = lambda movie_id: []
    app_module.get_keywords = lambda movie_id: []
    try:
        ivy, other = db.create_user("ivy", "h"), db.create_user("ivy_friend", "h")
        db.add_log_entry(ivy, {"tmdb_id": 2001, "title": "Fake Film", "year": 2001,
                               "bucket": "loved", "position": 0, "my_rating": 8.0,
                               "date_watched": "", "notes": "", "runtime": 90, "genres": [],
                               "cast": [], "director": "", "keywords": [], "poster_path": ""})
        entry_id = db.get_log_entry(ivy, 2001)["id"]
        ivy_b, other_b = browser(ivy), browser(other)

        html = page(ivy_b, "/movie/2001")
        check("logged movie shows a Delete from log button", "Delete from log" in html)
        check("it asks before deleting", "data-confirm=" in html)
        check("not shown to someone who hasn't logged it",
              "Delete from log" not in page(other_b, "/movie/2001"))

        token = re.search(r'name="csrf_token" value="([^"]+)"', page(other_b, "/log")).group(1)
        other_b.post(f"/log/delete/{entry_id}", data={"csrf_token": token})
        check("nobody else can delete your entry", db.get_log_entry(ivy, 2001) is not None)

        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        r = ivy_b.post(f"/log/delete/{entry_id}", data={"csrf_token": token},
                       headers={"Referer": "http://localhost/movie/2001"})
        check("deleted", db.get_log_entry(ivy, 2001) is None)
        check("goes back to the movie page", r.headers["Location"].endswith("/movie/2001"))
        check("movie page offers to log it again", "Delete from log" not in page(ivy_b, "/movie/2001"))
    finally:
        for name, f in saved.items():
            setattr(app_module, name, f)

run("Delete from log on a movie page", test_delete_from_movie_page)


def test_make_admin_command():
    import app as app_module
    db.create_user("tess", "h")
    runner = app_module.app.test_cli_runner()
    result = runner.invoke(args=["make-admin", "TESS"])
    check("make-admin says it worked", "tess is now an admin." in result.output, result.output)
    check("make-admin really sets it", db.get_user_by_username("tess")["is_admin"] == 1)
    result = runner.invoke(args=["make-admin", "tess", "--remove"])
    check("--remove takes it away", db.get_user_by_username("tess")["is_admin"] == 0
          and "no longer an admin" in result.output)
    result = runner.invoke(args=["make-admin", "no_such_person"])
    check("unknown name: clear message", "No user called" in result.output and result.exit_code == 1)

run("make-admin terminal command", test_make_admin_command)


def token_from(client, url):
    return re.search(r'name="csrf_token" value="([^"]+)"', page(client, url)).group(1)


def test_admin_and_reports():
    boss, rex, sam = db.create_user("boss", "h"), db.create_user("rex", "h"), db.create_user("sam", "h")
    db.set_admin("boss")
    boss_b, rex_b, sam_b = browser(boss), browser(rex), browser(sam)

    check("logged out: /admin is 'not found'", browser().get("/admin").status_code == 404)
    check("non-admin: /admin is 'not found'", rex_b.get("/admin").status_code == 404)
    check("admin: /admin opens", boss_b.get("/admin").status_code == 200)
    check("Admin link only in an admin's menu",
          ">Admin</a>" in page(boss_b, "/log") and ">Admin</a>" not in page(rex_b, "/log"))
    check("non-admin can't ban by posting directly",
          rex_b.post(f"/admin/users/{sam}/ban", data={"csrf_token": token_from(rex_b, "/log")}).status_code == 404
          and db.get_user_by_id(sam)["banned_at"] is None)

    # Reporting a profile
    check("profile has a Report button", f'/report/user/{sam}"' in page(rex_b, "/u/sam"))
    check("report form lists the reasons", "Spoilers not tagged" in page(rex_b, f"/report/user/{sam}"))
    t = token_from(rex_b, f"/report/user/{sam}")
    rex_b.post(f"/report/user/{sam}", data={"csrf_token": t, "reason": "made_up"})
    check("made-up reason refused", not db.get_open_reports() or
          all(r["reporter_id"] != rex for r in db.get_open_reports()))
    r = rex_b.post(f"/report/user/{sam}", data={"csrf_token": t, "reason": "spam", "details": "buy my stuff"})
    check("report saved, back to the profile", r.headers["Location"].endswith("/u/sam")
          and any(x["reporter_id"] == rex and x["target_id"] == sam for x in db.get_open_reports()))
    rex_b.post(f"/report/user/{sam}", data={"csrf_token": t, "reason": "spam"})
    check("second report from the same person isn't added",
          sum(x["reporter_id"] == rex and x["target_id"] == sam for x in db.get_open_reports()) == 1)
    check("can't report what you can't see",
          browser(db.create_user("blocked_bea", "h")).get(f"/report/user/{sam}").status_code == 200
          and (db.block(sam, rex) or rex_b.get(f"/report/user/{sam}").status_code == 404))
    db.unblock(sam, rex)

    html = page(boss_b, "/admin")
    check("admin sees the report with reason, reporter and note",
          "Spam" in html and "rex" in html and "buy my stuff" in html)

    # Reporting a review (reviews arrive in the next step: write one directly)
    db.add_log_entry(sam, {"tmdb_id": 5001, "title": "Review Film", "year": 2000, "bucket": "loved",
                           "position": 0, "my_rating": 8, "date_watched": "", "notes": "",
                           "runtime": 90, "genres": [], "cast": [], "director": "",
                           "keywords": [], "poster_path": ""})
    entry_id = db.get_log_entry(sam, 5001)["id"]
    conn = db.get_connection()
    conn.execute("UPDATE log_entries SET review = 'The twist is that he was a ghost' WHERE id = ?", (entry_id,))
    conn.commit()
    conn.close()
    rex_b.post(f"/report/review/{entry_id}",
               data={"csrf_token": token_from(rex_b, f"/report/review/{entry_id}"), "reason": "spoilers"})
    review_report = [x for x in db.get_open_reports() if x["target_type"] == "review"][0]
    check("admin sees the review text", "he was a ghost" in page(boss_b, "/admin"))
    boss_b.post(f"/admin/reports/{review_report['id']}/hide", data={"csrf_token": token_from(boss_b, "/admin")})
    check("Hide review: hidden, not deleted",
          db.get_entry_by_id(entry_id)["hidden_at"] is not None and db.get_entry_by_id(entry_id)["review"])
    check("its report is closed", db.get_report(review_report["id"])["status"] == "hidden")

    # Dismiss
    user_report = [x for x in db.get_open_reports() if x["target_type"] == "user" and x["target_id"] == sam][0]
    boss_b.post(f"/admin/reports/{user_report['id']}/dismiss", data={"csrf_token": token_from(boss_b, "/admin")})
    check("Dismiss closes the report", db.get_report(user_report["id"])["status"] == "dismissed")

    # Ban
    boss_b.post(f"/admin/users/{boss}/ban", data={"csrf_token": token_from(boss_b, "/admin")})
    check("an admin can't ban themselves", db.get_user_by_id(boss)["banned_at"] is None)
    boss_b.post(f"/admin/users/{sam}/ban", data={"csrf_token": token_from(boss_b, "/admin")})
    check("ban sets banned_at", db.get_user_by_id(sam)["banned_at"] is not None)
    check("banned user is logged out on their next page",
          sam_b.get("/settings").status_code == 302)
    with sam_b.session_transaction() as sess:
        check("banned user's session is cleared", "user_id" not in sess)
    check("banned profile is 'not found' for others", rex_b.get("/u/sam").status_code == 404)
    check("admin page lists them as banned", "Banned accounts" in page(boss_b, "/admin")
          and 'action="/admin/users/%d/unban"' % sam in page(boss_b, "/admin"))
    boss_b.post(f"/admin/users/{sam}/unban", data={"csrf_token": token_from(boss_b, "/admin")})
    check("unban brings the profile back", rex_b.get("/u/sam").status_code == 200)

run("Admin page and reports", test_admin_and_reports)


def test_login_when_banned():
    from werkzeug.security import generate_password_hash
    uid = db.create_user("banned_ben", generate_password_hash("secret123"))
    db.ban_user(uid)
    c = browser()
    t = token_from(c, "/login")
    html = c.post("/login", data={"csrf_token": t, "username": "banned_ben",
                                  "password": "secret123"}).get_data(as_text=True)
    check("banned user can't log in (right password)", "suspended" in html)
    with c.session_transaction() as sess:
        check("no session for a banned user", "user_id" not in sess)
    html = c.post("/login", data={"csrf_token": t, "username": "banned_ben",
                                  "password": "wrong"}).get_data(as_text=True)
    check("wrong password doesn't reveal the ban", "suspended" not in html)

run("Banned users can't log in", test_login_when_banned)


def test_rate_limited_routes():
    conn = db.get_connection()
    conn.execute("DELETE FROM rate_events")
    conn.commit()
    conn.close()

    # Signup: 5 per IP per hour
    made = 0
    for i in range(6):
        c = browser()
        t = token_from(c, "/signup")
        r = c.post("/signup", data={"csrf_token": t, "username": f"spammy{i}",
                                    "password": "pw123456", "age_ok": "on"})
        if db.get_user_by_username(f"spammy{i}"):
            made += 1
        else:
            last = r.get_data(as_text=True)
    check("first 5 signups from one IP work", made == 5, f"made {made}")
    check("the 6th gets 'Slow down a little'", "Slow down a little" in last)

    # Follow: 30 per hour
    fan = db.create_user("busy_fan", "h")
    fan_b = browser(fan)
    stars = [db.create_user(f"star{i}", "h") for i in range(31)]
    t = token_from(fan_b, "/log")
    for i in range(31):
        r = fan_b.post(f"/u/star{i}/follow", data={"csrf_token": t})
    check("30 follows in an hour work", db.count_following(fan) == 30)
    check("the 31st is refused", db.follow_status(fan, stars[30]) is None)
    check("and says 'Slow down a little'", "Slow down a little" in page(fan_b, "/log"))

run("Rate limits on signup and follow", test_rate_limited_routes)


class FakeTMDB:
    """Swap the TMDB calls for made-up movies, so tests work offline."""
    def __enter__(self):
        import app as app_module
        self.app = app_module
        self.saved = {n: getattr(app_module, n) for n in
                      ("get_details", "get_cast", "get_reviews", "get_keywords")}
        app_module.get_details = lambda movie_id: {
            "id": movie_id, "title": f"Movie {movie_id}", "overview": "", "poster_path": "",
            "backdrop_path": "", "release_date": "2001-01-01", "runtime": 90,
            "genres": ["Drama"], "rating": 7.0, "year": 2001}
        app_module.get_cast = lambda movie_id: {"cast": [], "director": ""}
        app_module.get_reviews = lambda movie_id: []
        app_module.get_keywords = lambda movie_id: []
        return self

    def __exit__(self, *exc):
        for name, f in self.saved.items():
            setattr(self.app, name, f)


def test_reviews_pages():
    with FakeTMDB():
        rhea, kai, pri = db.create_user("rhea", "h"), db.create_user("kai", "h"), db.create_user("pri", "h")
        for uid in (rhea, kai):
            db.update_privacy(uid, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
        db.update_privacy(pri, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
        rhea_b, kai_b, pri_b = browser(rhea), browser(kai), browser(pri)

        html = page(rhea_b, "/movie/6001")
        check("log form: private notes box, clearly labelled", "Notes (only you)" in html)
        check("log form: shared review box, clearly labelled", "Review (shared)" in html)
        check("log form: spoilers checkbox", 'name="has_spoilers"' in html)
        check("log form: 2,000 character limit", 'maxlength="2000"' in html)

        # Log with a spoiler review. Rhea already has Loved movies, so she has
        # to rank it: the movie waits in the database meanwhile.
        for i in range(3):
            db.add_log_entry(rhea, {"tmdb_id": 6100 + i, "title": f"Old {i}", "year": 2000,
                                    "bucket": "loved", "position": i, "my_rating": 8, "date_watched": "",
                                    "notes": "", "runtime": 90, "genres": [], "cast": [],
                                    "director": "", "keywords": [], "poster_path": ""})
        long_review = "字" * 1989 + " Snape dies"   # exactly 2,000 characters
        t = token_from(rhea_b, "/movie/6001")
        r = rhea_b.post("/log/add/6001", data={"csrf_token": t, "bucket": "loved", "my_rating": "9",
                                               "notes": "my secret note", "review": long_review,
                                               "has_spoilers": "on"})
        check("needs ranking: sent to the questions", r.headers["Location"].endswith("/rank"))
        with rhea_b.session_transaction() as sess:
            check("the movie isn't in the cookie any more", "pending" not in sess)
        for _ in range(5):
            if db.get_log_entry(rhea, 6001):
                break
            rhea_b.post("/rank", data={"csrf_token": token_from(rhea_b, "/rank"), "choice": "new"})
        entry = db.get_log_entry(rhea, 6001)
        check("after ranking: logged with the full review", entry and entry["review"] == long_review)
        check("spoilers flag kept", entry and entry["has_spoilers"] == 1)
        check("nothing left waiting", db.get_pending(rhea) is None)

        html = page(kai_b, "/movie/6001")
        check("others see it under Reviews on Mochiroll", "Reviews on Mochiroll" in html and "Snape dies" in html)
        check("spoiler review is blurred with a Show button",
              'class="review-text spoiler-text" aria-hidden="true"' in html and "Contains spoilers · Show" in html)
        check("the private note is never shown", "my secret note" not in html)
        check("others get a Report link", f"/report/review/{entry['id']}" in html)
        check("no Report link on your own review", f"/report/review/{entry['id']}" not in page(rhea_b, "/movie/6001"))

        # A plain review, written afterwards on a logged movie
        db.add_log_entry(kai, {"tmdb_id": 6001, "title": "Movie 6001", "year": 2001, "bucket": "fine",
                               "position": 0, "my_rating": 6, "date_watched": "", "notes": "",
                               "runtime": 90, "genres": [], "cast": [], "director": "",
                               "keywords": [], "poster_path": ""})
        kai_entry = db.get_log_entry(kai, 6001)["id"]
        html = page(kai_b, "/movie/6001")
        check("logged movie: review form to add one", f"/log/{kai_entry}/review" in html)
        t = token_from(kai_b, "/movie/6001")
        kai_b.post(f"/log/{kai_entry}/review", data={"csrf_token": t, "review": "Pretty good"})
        html = page(rhea_b, "/movie/6001")
        check("plain review shown without blur", '<p class="review-text">Pretty good</p>' in html)
        check("can't post to someone else's review", rhea_b.post(
            f"/log/{kai_entry}/review", data={"csrf_token": token_from(rhea_b, "/log"), "review": "hi"}
        ).status_code == 404 and db.get_entry_by_id(kai_entry)["review"] == "Pretty good")
        kai_b.post(f"/log/{kai_entry}/review", data={"csrf_token": t, "review": "x" * 2001})
        check("over 2,000 characters refused", db.get_entry_by_id(kai_entry)["review"] == "Pretty good")
        check("and says why", "up to 2,000 characters" in page(kai_b, "/movie/6001"))

        # Privacy: a private account's review only for approved followers
        db.add_log_entry(pri, {"tmdb_id": 6001, "title": "Movie 6001", "year": 2001, "bucket": "fine",
                               "position": 0, "my_rating": 5, "date_watched": "", "notes": "",
                               "runtime": 90, "genres": [], "cast": [], "director": "",
                               "keywords": [], "poster_path": "", "review": "Private opinion"})
        check("private account's review hidden from strangers", "Private opinion" not in page(kai_b, "/movie/6001"))
        check("and from logged-out visitors", "Private opinion" not in page(browser(), "/movie/6001"))
        db.follow(kai, pri)
        db.approve_request(pri, kai)
        check("approved followers see it", "Private opinion" in page(kai_b, "/movie/6001"))

        # Blocks, hiding and bans make reviews disappear
        db.block(rhea, kai)
        check("blocked: reviews hidden both ways", "Snape dies" not in page(kai_b, "/movie/6001")
              and "Pretty good" not in page(rhea_b, "/movie/6001"))
        db.unblock(rhea, kai)
        db.hide_review(kai_entry)
        check("hidden review disappears for others", "Pretty good" not in page(rhea_b, "/movie/6001"))
        check("the writer is told it was hidden", "An admin hid this review" in page(kai_b, "/movie/6001"))
        db.unhide_review(kai_entry)
        db.ban_user(kai)
        check("banned writer's review disappears", "Pretty good" not in page(rhea_b, "/movie/6001"))
        db.unban_user(kai)

        # Reporting a review goes to the admin page
        t = token_from(rhea_b, f"/report/review/{kai_entry}")
        rhea_b.post(f"/report/review/{kai_entry}", data={"csrf_token": t, "reason": "spoilers"})
        check("review report reaches the admin list",
              any(r["target_type"] == "review" and r["target_id"] == kai_entry for r in db.get_open_reports()))

run("Reviews and spoilers", test_reviews_pages)


def test_review_fixes():
    with FakeTMDB():
        lu = db.create_user("lu", "h")
        lu_b = browser(lu)
        # A review of exactly 2,000 characters with line breaks (sent as \\r\\n)
        review = ("line\r\n" * 400)[:-2]               # 400 lines = 1,999 chars once \\r\\n -> \\n
        t = token_from(lu_b, "/movie/6201")
        lu_b.post("/log/add/6201", data={"csrf_token": t, "bucket": "fine", "my_rating": "6",
                                         "review": review + "!"})
        entry = db.get_log_entry(lu, 6201)
        check("2,000 characters with line breaks is accepted", entry is not None
              and len(entry["review"]) == 2000, str(entry and len(entry["review"])))
        check("can't report your own review", lu_b.get(f"/report/review/{entry['id']}").status_code == 404)
        check("can't report yourself", lu_b.get(f"/report/user/{lu}").status_code == 404)

run("Review fixes: line breaks, own reports", test_review_fixes)


def test_rank_resume():
    with FakeTMDB():
        mo = db.create_user("mo", "h")
        mo_b = browser(mo)
        for i in range(3):
            db.add_log_entry(mo, {"tmdb_id": 6300 + i, "title": f"Old {i}", "year": 2000, "bucket": "loved",
                                  "position": i, "my_rating": 8, "date_watched": "", "notes": "",
                                  "runtime": 90, "genres": [], "cast": [], "director": "",
                                  "keywords": [], "poster_path": ""})
        t = token_from(mo_b, "/movie/6310")
        mo_b.post("/log/add/6310", data={"csrf_token": t, "bucket": "loved", "my_rating": "9"})
        # Log out and back in (a fresh cookie), then come back to the questions
        mo_b = browser(mo)
        check("after logging out and in, /rank still works", mo_b.get("/rank").status_code == 200)
        for _ in range(5):
            if db.get_log_entry(mo, 6310):
                break
            mo_b.post("/rank", data={"csrf_token": token_from(mo_b, "/rank"), "choice": "old"})
        check("and ranking finishes", db.get_log_entry(mo, 6310) is not None)

        # Start ranking 6311, abandon it, then log 6311 into an empty bucket
        mo_b.post("/log/add/6311", data={"csrf_token": token_from(mo_b, "/movie/6311"),
                                         "bucket": "loved", "my_rating": "9"})
        mo_b.post("/log/add/6311", data={"csrf_token": token_from(mo_b, "/movie/6311"),
                                         "bucket": "disliked", "my_rating": "2"})
        check("logging straight into an empty bucket forgets the half-done ranking",
              db.get_pending(mo) is None)
        r = mo_b.get("/rank")
        check("/rank then just goes home (no crash)", r.status_code == 302)

        # An old half-done ranking for a movie that's since been logged: cleared, no crash
        db.save_pending(mo, {"tmdb_id": 6310, "bucket": "loved", "lo": 0, "hi": 2})
        r = mo_b.get("/rank")
        check("stale ranking for an already-logged movie: cleared", r.status_code == 302
              and db.get_pending(mo) is None)

run("Ranking survives logout and stale data", test_rank_resume)


def test_bio_pages():
    bo, viewer, boss = db.create_user("bo", "h"), db.create_user("bo_fan", "h"), db.create_user("bo_admin", "h")
    db.set_admin("bo_admin")
    db.update_privacy(bo, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
    bo_b, viewer_b, boss_b = browser(bo), browser(viewer), browser(boss)

    form = {"csrf_token": token_from(bo_b, "/settings"), "show_log": "on", "show_ratings": "on",
            "show_watchlist": "on", "match_with": "everyone"}
    check("settings has a bio box with the 160 limit", 'name="bio" maxlength="160"' in page(bo_b, "/settings"))
    bo_b.post("/settings", data=dict(form, bio="Cozy movie nights <b>only</b>"))
    html = page(viewer_b, "/u/bo")
    check("bio shows on the profile", "Cozy movie nights" in html)
    check("bio is shown as text, not HTML", "&lt;b&gt;only&lt;/b&gt;" in html)

    bo_b.post("/settings", data=dict(form, bio="x" * 161, show_log=None))
    check("over 160 characters: refused, nothing changes",
          db.get_user_by_id(bo)["bio"] == "Cozy movie nights <b>only</b>"
          and db.get_user_by_id(bo)["show_log"] == 1)
    check("and says why", "up to 160 characters" in page(bo_b, "/settings"))

    db.update_privacy(bo, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
    check("private account: bio hidden from strangers", "Cozy movie nights" not in page(viewer_b, "/u/bo"))
    check("and from logged-out visitors", "Cozy movie nights" not in page(browser(), "/u/bo"))
    check("but the owner still sees it", "Cozy movie nights" in page(bo_b, "/u/bo"))
    db.update_privacy(bo, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)

    # Report the profile, admin hides the bio, then restores it
    t = token_from(viewer_b, f"/report/user/{bo}")
    viewer_b.post(f"/report/user/{bo}", data={"csrf_token": t, "reason": "spam"})
    html = page(boss_b, "/admin")
    check("admin sees the bio in the report", "Cozy movie nights" in html and "Hide bio" in html)
    rep = [r for r in db.get_open_reports() if r["target_type"] == "user" and r["target_id"] == bo][0]
    boss_b.post(f"/admin/reports/{rep['id']}/hide_bio", data={"csrf_token": token_from(boss_b, "/admin")})
    check("hidden bio disappears for others", "Cozy movie nights" not in page(viewer_b, "/u/bo"))
    check("the owner is told", "An admin hid your bio" in page(bo_b, "/u/bo")
          and "An admin hid your bio" in page(bo_b, "/settings"))
    check("admin can restore it from Hidden content",
          f'action="/admin/restore/bio/{bo}"' in page(boss_b, "/admin"))
    boss_b.post(f"/admin/restore/bio/{bo}", data={"csrf_token": token_from(boss_b, "/admin")})
    check("restored bio is back", "Cozy movie nights" in page(viewer_b, "/u/bo"))
    check("non-admins can't restore", viewer_b.post(
        f"/admin/restore/bio/{bo}", data={"csrf_token": token_from(viewer_b, "/log")}).status_code == 404)

run("Bio on settings, profiles and the admin page", test_bio_pages)


def test_photos():
    import io, os, shutil, tempfile
    from PIL import Image
    import photos

    real_dir = photos.UPLOAD_DIR
    photos.UPLOAD_DIR = tempfile.mkdtemp()     # test photos never touch the real uploads
    try:
        def image_bytes(fmt, size=(800, 400), mode="RGB", **save_args):
            buf = io.BytesIO()
            Image.new(mode, size, (217, 108, 138) if mode == "RGB" else 0).save(buf, fmt, **save_args)
            return buf.getvalue()

        # A JPEG with hidden data: camera make + a GPS position
        exif = Image.Exif()
        exif[0x010F] = "SecretCameraCo"                      # camera make
        exif[0x8825] = {1: "N", 2: (51.0, 30.0, 0.0)}         # GPS: latitude
        jpeg_with_gps = image_bytes("JPEG", exif=exif.tobytes())

        name = photos.save_photo(jpeg_with_gps)
        saved = os.path.join(photos.UPLOAD_DIR, name)
        with Image.open(saved) as out:
            check("saved as a 256 x 256 WebP", out.size == (256, 256) and out.format == "WEBP")
            check("hidden photo data (EXIF, GPS) removed", len(out.getexif()) == 0)
        with open(saved, "rb") as f:
            check("camera name is nowhere in the file", b"SecretCameraCo" not in f.read())
        check("random file name", len(name) == 32 + 5 and name.endswith(".webp"))

        for fmt, extra in [("PNG", {}), ("WEBP", {}), ("GIF", {})]:
            ok = True
            try:
                photos.save_photo(image_bytes(fmt, mode="RGBA" if fmt == "PNG" else "RGB", **extra))
            except photos.PhotoError:
                ok = False
            check(f"{fmt} accepted", ok)

        def refused(data, words):
            try:
                photos.save_photo(data)
                return False
            except photos.PhotoError as e:
                return words in str(e)

        check("BMP refused", refused(image_bytes("BMP"), "JPEG, PNG, WebP or GIF"))
        check("a text file pretending to be a photo is refused",
              refused(b"hello, I am not a picture", "isn't a photo we can read"))
        check("over 5 MB refused", refused(b"x" * (5 * 1024 * 1024 + 1), "bigger than 5 MB"))
        check("a decompression bomb (tiny file, giant image) is refused",
              refused(image_bytes("PNG", size=(10000, 5000), mode="1"), "too large"))
        check("empty upload refused", refused(b"", "choose a photo"))

        # Cropping: red on the left half, blue on the right half
        two_tone = Image.new("RGB", (400, 200), (255, 0, 0))
        two_tone.paste((0, 0, 255), (200, 0, 400, 200))
        buf = io.BytesIO()
        two_tone.save(buf, "PNG")
        two_tone_png = buf.getvalue()

        def middle_colour(crop):
            out = photos.process_photo(two_tone_png, crop)
            return out.size, out.convert("RGB").getpixel((128, 128)), out.convert("RGB").getpixel((5, 128))

        size, middle, edge = middle_colour((0.5, 0.0, 0.5))      # the right half
        check("crop: the chosen square is used (all blue)", size == (256, 256)
              and middle[2] > 200 and edge[2] > 200 and middle[0] < 60, f"{middle} {edge}")
        size, middle, edge = middle_colour((0.0, 0.0, 0.5))      # the left half
        check("crop: left half is all red", middle[0] > 200 and edge[0] > 200 and middle[2] < 60)
        size, middle, edge = middle_colour(None)                  # no crop: the middle square
        check("no crop: the middle square (red edge, blue middle)", edge[0] > 200 and middle[2] > 150)
        check("a crop that runs off the edge is kept inside the photo",
              middle_colour((0.9, 0.5, 1.0))[0] == (256, 256))

        form = lambda **kw: {k: str(v) for k, v in kw.items()}
        check("read_crop: a rounding overshoot like 1.0000000000000002 is kept (trimmed to 1)",
              photos.read_crop(form(crop_x=0, crop_y=0, crop_size="1.0000000000000002")) == (0.0, 0.0, 1.0))
        edge = photos.process_photo(two_tone_png, (0.999, 0.0, 0.5))
        check("a crop at the very edge isn't see-through", edge.getpixel((128, 128))[3] == 255)
        check("read_crop: good numbers", photos.read_crop(form(crop_x=0.25, crop_y=0, crop_size=0.5)) == (0.25, 0.0, 0.5))
        check("read_crop: missing -> middle", photos.read_crop({}) is None)
        check("read_crop: nonsense -> middle", photos.read_crop(form(crop_x="abc", crop_y=0, crop_size=1)) is None)
        check("read_crop: out of range -> middle", photos.read_crop(form(crop_x=-1, crop_y=0, crop_size=2)) is None)
        check("read_crop: 'nan' -> middle", photos.read_crop(form(crop_x="nan", crop_y=0, crop_size=0.5)) is None)

        # Through the website
        pia_id, viewer_id, admin_id = (db.create_user("photo_pia", "h"), db.create_user("photo_viewer", "h"),
                                       db.create_user("photo_admin", "h"))
        db.set_admin("photo_admin")
        db.update_privacy(pia_id, is_private=False, show_log=True, show_ratings=True, show_watchlist=True)
        pia_b, viewer_b, admin_b = browser(pia_id), browser(viewer_id), browser(admin_id)

        def upload(data, filename="me.jpg"):
            t = token_from(pia_b, "/settings")
            return pia_b.post("/settings/photo", data={"csrf_token": t, "photo": (io.BytesIO(data), filename)},
                              content_type="multipart/form-data")

        html = page(pia_b, "/settings")
        check("settings has the cropper pop-up", 'id="crop-dialog"' in html and 'name="crop_size"' in html)
        t = token_from(pia_b, "/settings")
        pia_b.post("/settings/photo", data={"csrf_token": t, "photo": (io.BytesIO(two_tone_png), "two.png"),
                                            "crop_x": "0.5", "crop_y": "0", "crop_size": "0.5"},
                   content_type="multipart/form-data")
        cropped = db.get_user_by_id(pia_id)["photo"]
        with Image.open(os.path.join(photos.UPLOAD_DIR, cropped)) as out:
            check("upload with a crop saves the chosen square", out.convert("RGB").getpixel((128, 128))[2] > 200)

        upload(jpeg_with_gps)
        first = db.get_user_by_id(pia_id)["photo"]
        check("upload saves the photo", first and os.path.exists(os.path.join(photos.UPLOAD_DIR, first)))
        url = f"/avatars/{first}"
        check("profile shows the photo", url in page(viewer_b, "/u/photo_pia"))
        r = viewer_b.get(url)
        check("photo is served as an image", r.status_code == 200 and r.mimetype == "image/webp")

        upload(image_bytes("PNG", mode="RGBA"), "new.png")
        second = db.get_user_by_id(pia_id)["photo"]
        check("a new photo replaces the old one", second != first)
        check("the old file is deleted", not os.path.exists(os.path.join(photos.UPLOAD_DIR, first)))
        check("old address no longer works", viewer_b.get(url).status_code == 404)

        upload(b"not an image", "evil.jpg")
        check("bad upload: says why, keeps the current photo",
              "a photo we can read" in page(pia_b, "/settings")
              and db.get_user_by_id(pia_id)["photo"] == second)
        r = upload(b"x" * (7 * 1024 * 1024), "huge.jpg")
        check("way over the limit: stopped kindly", r.status_code == 302
              and "bigger than 5 MB" in page(pia_b, "/settings"))

        url = f"/avatars/{second}"
        html = page(pia_b, "/log")
        check("with a photo: the menu shows just the photo, not the name",
              'class="profile-summary-photo"' in html and f'src="{url}" alt="" class="nav-photo"' in html
              and "<summary>photo_pia</summary>" not in html and "nav-person" not in html)
        check("and still says whose menu it is to screen readers", 'aria-label="Profile menu for photo_pia"' in html)
        check("without a photo: the name as before", "<summary>photo_viewer</summary>" in page(viewer_b, "/log"))
        db.block(pia_id, viewer_id)
        check("blocked: photo not found", viewer_b.get(url).status_code == 404)
        db.unblock(pia_id, viewer_id)

        # Report -> admin hides the photo -> restore
        viewer_b.post(f"/report/user/{pia_id}",
                      data={"csrf_token": token_from(viewer_b, f"/report/user/{pia_id}"), "reason": "hateful"})
        rep = [x for x in db.get_open_reports() if x["target_type"] == "user" and x["target_id"] == pia_id][0]
        check("admin sees the photo and a Hide photo button",
              url in page(admin_b, "/admin") and "Hide photo" in page(admin_b, "/admin"))
        admin_b.post(f"/admin/reports/{rep['id']}/hide_photo", data={"csrf_token": token_from(admin_b, "/admin")})
        check("hidden photo: not found for others", viewer_b.get(url).status_code == 404)
        check("profile falls back to the emoji", url not in page(viewer_b, "/u/photo_pia"))
        check("admin can still see it", admin_b.get(url).status_code == 200)
        check("the owner can still see their own hidden photo", pia_b.get(url).status_code == 200)
        check("owner is told", "An admin hid your photo" in page(pia_b, "/settings"))
        admin_b.post(f"/admin/restore/photo/{pia_id}", data={"csrf_token": token_from(admin_b, "/admin")})
        check("restored photo is back", viewer_b.get(url).status_code == 200)

        db.ban_user(pia_id)
        check("banned owner: photo not found", viewer_b.get(url).status_code == 404)
        db.unban_user(pia_id)

        # The avatar picker: camera circle first, then your photo, then the emoji
        html = page(pia_b, "/settings")
        check("camera circle is the first choice",
              html.index('id="photo-file"') < html.index('value="photo"') < html.index('value="mochi"'))
        check("your photo is picked", 'value="photo" checked' in html)
        check("no separate photo card any more", "Or use your own photo" not in html)
        base = {"show_log": "on", "show_ratings": "on", "show_watchlist": "on", "match_with": "everyone"}
        pia_b.post("/settings", data=dict(base, csrf_token=token_from(pia_b, "/settings"),
                                          avatar="photo", avatar_color="#f6c6d3"))
        check("saving with your photo picked keeps it", db.get_user_by_id(pia_id)["photo"] == second)
        pia_b.post("/settings", data=dict(base, csrf_token=token_from(pia_b, "/settings"),
                                          avatar="bunny", avatar_color="#f6c6d3"))
        check("picking an emoji switches back: photo and file removed",
              db.get_user_by_id(pia_id)["photo"] is None and db.get_user_by_id(pia_id)["avatar"] == "bunny"
              and not os.path.exists(os.path.join(photos.UPLOAD_DIR, second)))
        check("then the emoji is picked again", 'value="bunny"\n                   checked' in page(pia_b, "/settings")
              or 'value="bunny" checked' in " ".join(page(pia_b, "/settings").split()))

        upload(jpeg_with_gps)
        last = db.get_user_by_id(pia_id)["photo"]
        pia_b.post("/settings/delete", data={"csrf_token": token_from(pia_b, "/settings"), "confirm": "photo_pia"})
        check("deleting the account deletes the photo file",
              not os.path.exists(os.path.join(photos.UPLOAD_DIR, last)))
    finally:
        shutil.rmtree(photos.UPLOAD_DIR, ignore_errors=True)
        photos.UPLOAD_DIR = real_dir

run("Profile photos", test_photos)


def post_entry(uid, tmdb_id, title, review=None, has_spoilers=False):
    """Log the movie (with a secret note), then make a post about it. Returns the post id."""
    movie = {"tmdb_id": tmdb_id, "title": title, "year": 2001, "bucket": "loved", "position": 0,
             "my_rating": 8.5, "date_watched": "", "notes": "secret note", "runtime": 90,
             "genres": [], "cast": [], "director": "", "keywords": [], "poster_path": ""}
    db.add_log_entry(uid, movie)
    return db.create_post(uid, {"tmdb_id": tmdb_id, "title": title, "year": "2001", "poster_path": ""},
                          review, has_spoilers)


def test_feed_pages():
    fay, gus, hal = db.create_user("fay", "h"), db.create_user("gus", "h"), db.create_user("hal", "h")
    db.update_privacy(hal, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
    gus_post = post_entry(gus, 7001, "Gus Pick", review="big twist", has_spoilers=True)
    hal_post = post_entry(hal, 7002, "Hal Secret")
    db.follow(fay, gus)
    fay_b = browser(fay)

    html = page(fay_b, "/feed")
    check("feed shows a followed person's post", "Gus Pick" in html)
    check("...with the spoiler blurred", "data-spoiler" in html and "Contains spoilers" in html)
    check("private notes never appear", "secret note" not in html)
    check("a private account you don't follow isn't in the feed", "Hal Secret" not in html)
    check("Feed is in the nav", 'href="/feed"' in html)
    check("logged out: /feed asks you to log in", browser().get("/feed").status_code == 302)

    check("post page opens", "Gus Pick" in page(fay_b, f"/post/{gus_post}"))
    check("a private post you can't see is a 404", fay_b.get(f"/post/{hal_post}").status_code == 404)
    check("a post that doesn't exist is a 404", fay_b.get("/post/999999").status_code == 404)

    # Liking
    t = token_from(fay_b, "/feed")
    r = fay_b.post(f"/post/{gus_post}/like", data={"csrf_token": t},
                   headers={"Referer": "http://localhost/feed"})
    check("like goes back to the same post", r.status_code == 302 and r.location.endswith(f"/feed#post-{gus_post}"),
          r.location)
    fay_b.post(f"/post/{gus_post}/like", data={"csrf_token": t})
    check("liking twice still counts one", db.get_post(fay, gus_post)["like_count"] == 1)
    html = page(fay_b, f"/post/{gus_post}")
    check("the heart shows as liked", 'aria-pressed="true"' in html)
    check("someone else's post: no like count or Liked by list",
          'class="post-likers"' not in html and "1 like" not in html
          and '<span>1</span>' not in html.split('class="like-button')[1].split("</button>")[0])
    gus_html = page(browser(gus), f"/post/{gus_post}")
    check("the owner sees the count", "(1 like)" in gus_html)
    check("...and who liked it", "/u/fay" in gus_html.split('class="post-likers"')[1])
    check("logged out: no count either", "(1 like)" not in page(browser(), f"/post/{gus_post}"))
    db.add_comment(gus, gus_post, "first!")
    others = page(fay_b, f"/post/{gus_post}").split('class="post-count"')[1].split("</a>")[0]
    check("someone else's post: no comment count", 'aria-label="Comments"' in others and "<span>" not in others)
    owners = page(browser(gus), f"/post/{gus_post}").split('class="post-count"')[1].split("</a>")[0]
    check("the author sees the comment count", "1 comment" in owners and "<span>1</span>" in owners)
    check("can't like a private post you can't see",
          fay_b.post(f"/post/{hal_post}/like", data={"csrf_token": t}).status_code == 404)
    check("liking without the CSRF token is refused",
          fay_b.post(f"/post/{gus_post}/unlike").status_code == 400)
    fay_b.post(f"/post/{gus_post}/unlike", data={"csrf_token": t})
    check("unlike works", db.get_post(fay, gus_post)["like_count"] == 0)

    # Load more: 21 posts -> a second page
    for i in range(21):
        post_entry(fay, 7100 + i, f"Fay {i}")
    first = page(fay_b, "/feed")
    check("page 1 has a Load more link", "/feed?page=2" in first)
    second = page(fay_b, "/feed?page=2")
    check("page 2 has the rest and no Load more", "/feed?page=3" not in second and "post-card" in second)
    check("a silly page number doesn't crash", fay_b.get("/feed?page=abc").status_code == 200
          and fay_b.get("/feed?page=-4").status_code == 200
          and fay_b.get("/feed?page=99999999999999999999").status_code == 200)
    check("time_ago shrugs at an odd date", appmod.time_ago("11/22/2026") == "")

run("Feed, post page and likes", test_feed_pages)


def test_new_post_pages():
    with FakeTMDB():
        appmod.search_movie, saved_search = (lambda q: [{"id": 8001, "title": f"Found {q}", "year": "1999",
                                                         "poster_path": ""}]), appmod.search_movie
        try:
            rae, sid = db.create_user("rae_p", "h"), db.create_user("sid_p", "h")
            db.update_privacy(rae, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
            rae_b = browser(rae)

            check("feed has a + New post button", 'href="/post/new"' in page(rae_b, "/feed"))
            check("movie page has Post about this movie", "/post/new?movie_id=8001" in page(rae_b, "/movie/8001"))
            check("step 1: search for the movie", "Which movie is it about?" in page(rae_b, "/post/new"))
            html = page(rae_b, "/post/new?q=dune")
            check("search results link to the form", "Found dune" in html and "/post/new?movie_id=8001" in html)
            html = page(rae_b, "/post/new?movie_id=8001")
            check("step 2: the form shows the movie", "Movie 8001" in html and 'name="caption"' in html)

            t = token_from(rae_b, "/post/new?movie_id=8001")
            r = rae_b.post("/post/new", data={"csrf_token": t, "movie_id": "8001",
                                              "caption": "at the <b>cinema</b>!", "has_spoilers": "on",
                                              "title": "Fake Title"})
            post = db.get_feed(rae)[0][0]
            check("posting goes to the new post", r.status_code == 302 and r.location.endswith(f"/post/{post['id']}"))
            check("the title comes from TMDB, not the form", post["title"] == "Movie 8001")
            check("spoilers saved", post["has_spoilers"] == 1)
            html = page(rae_b, f"/post/{post['id']}")
            check("caption shown safely (HTML as text) and blurred",
                  "&lt;b&gt;cinema&lt;/b&gt;" in html and "data-spoiler" in html)
            check("the author sees Delete post", "Delete post" in html)

            r = rae_b.post("/post/new", data={"csrf_token": t, "movie_id": "8001", "caption": "x" * 1001})
            check("too-long caption: friendly message, text kept",
                  r.status_code == 200 and "up to 1000 characters" in r.get_data(as_text=True)
                  and len(db.get_feed(rae)[0]) == 1)
            check("logged out: New post asks you to log in", browser().get("/post/new").status_code == 302)
            check("a private account's post: hidden from logged-out visitors",
                  browser().get(f"/post/{post['id']}").status_code == 404)

            # Only the author can delete; others get 404 and no button
            db.follow(sid, rae); db.approve_request(rae, sid)
            sid_b = browser(sid)
            html = page(sid_b, f"/post/{post['id']}")
            check("a follower can see it, without Delete post", "Movie 8001" in html and "Delete post" not in html)
            ts = token_from(sid_b, f"/post/{post['id']}")
            check("someone else can't delete it",
                  sid_b.post(f"/post/{post['id']}/delete", data={"csrf_token": ts}).status_code == 404)

            # Report -> admin hides -> restore
            sid_b.post(f"/report/post/{post['id']}", data={"csrf_token": ts, "reason": "spam"})
            check("can't report your own post", rae_b.get(f"/report/post/{post['id']}").status_code == 404)
            boss = db.create_user("boss_p", "h"); db.set_admin("boss_p")
            boss_b = browser(boss)
            admin_html = page(boss_b, "/admin")
            check("admin sees the reported post", "Post by" in admin_html and "Hide post" in admin_html)
            report_id = [r for r in db.get_open_reports() if r["target_type"] == "post"][0]["id"]
            tb = token_from(boss_b, "/admin")
            boss_b.post(f"/admin/reports/{report_id}/hide", data={"csrf_token": tb})
            check("hidden post: gone for everyone", sid_b.get(f"/post/{post['id']}").status_code == 404)
            boss_b.post(f"/admin/restore/post/{post['id']}", data={"csrf_token": tb})
            check("Restore brings it back", sid_b.get(f"/post/{post['id']}").status_code == 200)

            tr = token_from(rae_b, f"/post/{post['id']}")
            r = rae_b.post(f"/post/{post['id']}/delete", data={"csrf_token": tr})
            check("the author can delete it", r.status_code == 302 and db.get_post(rae, post["id"]) is None)
        finally:
            appmod.search_movie = saved_search

run("New post page, delete, report", test_new_post_pages)


def test_post_photos():
    import io, shutil, tempfile, sqlite3
    from PIL import Image
    import photos

    real_dir = photos.POST_UPLOAD_DIR
    photos.POST_UPLOAD_DIR = tempfile.mkdtemp()     # test photos never touch the real uploads
    try:
        def image_bytes(fmt="JPEG", size=(2400, 1200), **save_args):
            buf = io.BytesIO()
            Image.new("RGB", size, (217, 108, 138)).save(buf, fmt, **save_args)
            return buf.getvalue()

        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (51.0, 30.0, 0.0)}         # GPS: latitude
        with_gps = image_bytes(exif=exif.tobytes())

        with FakeTMDB():
            tia, uma = db.create_user("tia_ph", "h"), db.create_user("uma_ph", "h")
            db.update_privacy(tia, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
            tia_b, uma_b = browser(tia), browser(uma)
            t = token_from(tia_b, "/post/new?movie_id=8101")
            check("the form can send files", 'enctype="multipart/form-data"' in page(tia_b, "/post/new?movie_id=8101"))

            def share(client, files, caption="cinema!"):
                return client.post("/post/new", content_type="multipart/form-data", data={
                    "csrf_token": t, "movie_id": "8101", "caption": caption,
                    "photos": [(io.BytesIO(b), f"p{i}.jpg") for i, b in enumerate(files)]})

            r = share(tia_b, [with_gps, image_bytes("PNG", (300, 300))])
            post = db.get_feed(tia)[0][0]
            check("a post with 2 photos", r.status_code == 302 and len(post["photos"]) == 2)
            saved = os.path.join(photos.POST_UPLOAD_DIR, post["photos"][0])
            with Image.open(saved) as out:
                check("shrunk to fit 1080, shape kept, WebP", out.size == (1080, 540) and out.format == "WEBP")
                check("location data (GPS) removed", len(out.getexif()) == 0)
            html = page(tia_b, f"/post/{post['id']}")
            check("the post shows a 2-photo grid", "post-photos-2" in html and post["photos"][1] in html)

            url = f"/post-photos/{post['photos'][0]}"
            check("the author can see the photo", tia_b.get(url).status_code == 200)
            check("not following a private account: photo is a 404", uma_b.get(url).status_code == 404)
            check("logged out: 404", browser().get(url).status_code == 404)
            db.follow(uma, tia); db.approve_request(tia, uma)
            check("an approved follower can see it", uma_b.get(url).status_code == 200)
            db.hide_post(post["id"])
            check("hidden post: its photos are a 404 too", uma_b.get(url).status_code == 404)
            check("...but the author still sees their own", tia_b.get(url).status_code == 200)
            db.unhide_post(post["id"])
            check("a made-up photo name is a 404", uma_b.get("/post-photos/nope.webp").status_code == 404)

            before = len(os.listdir(photos.POST_UPLOAD_DIR))
            r = share(tia_b, [image_bytes()] * 5)
            check("5 photos refused", "up to 4 photos" in r.get_data(as_text=True)
                  and len(os.listdir(photos.POST_UPLOAD_DIR)) == before)
            r = share(tia_b, [image_bytes(), b"not a photo at all"])
            body = r.get_data(as_text=True)
            check("a fake file: says which photo, and saves nothing",
                  "Photo 2:" in body and "choose your photos again" in body
                  and len(os.listdir(photos.POST_UPLOAD_DIR)) == before
                  and len(db.get_feed(tia)[0]) == 1)

            check("the form's address keeps the movie (for a too-big upload)",
                  'action="/post/new?movie_id=8101"' in page(tia_b, "/post/new?movie_id=8101"))
            with appmod.app.test_request_context("/post/new?movie_id=8101", method="POST"):
                from flask import request as req
                req.url_rule = appmod.app.url_map.bind("localhost").match("/post/new", method="POST", return_rule=True)[0]
                r = appmod.too_big(None)
            check("too big: back to the same movie's form", r.location.endswith("/post/new?movie_id=8101"))

            # A bad photo doesn't use up the post limit
            conn = db.get_connection(); conn.execute("DELETE FROM rate_events"); conn.commit(); conn.close()
            share(tia_b, [b"junk"])
            conn = db.get_connection()
            used = conn.execute("SELECT COUNT(*) FROM rate_events WHERE action = 'post'").fetchone()[0]
            conn.close()
            check("a refused photo doesn't count toward the 20 posts an hour", used == 0)

            # Saving the post fails after the photos are written: no files left behind
            real_create = db.create_post
            def broken_create(*args, **kwargs):
                raise sqlite3.OperationalError("database is locked")
            db.create_post = broken_create
            before = set(os.listdir(photos.POST_UPLOAD_DIR))
            appmod.app.config["PROPAGATE_EXCEPTIONS"] = False
            try:
                r = share(tia_b, [image_bytes()])
            finally:
                db.create_post = real_create
                appmod.app.config["PROPAGATE_EXCEPTIONS"] = None
            check("saving the post failed: its photo files are deleted again",
                  r.status_code == 500 and set(os.listdir(photos.POST_UPLOAD_DIR)) == before)

            names = list(post["photos"])
            tp = token_from(tia_b, f"/post/{post['id']}")
            tia_b.post(f"/post/{post['id']}/delete", data={"csrf_token": tp})
            check("deleting the post deletes its photo files",
                  not any(os.path.exists(os.path.join(photos.POST_UPLOAD_DIR, n)) for n in names))

            share(tia_b, [image_bytes()])
            left = db.get_user_post_photos(tia)
            td = token_from(tia_b, "/settings")
            tia_b.post("/settings/delete", data={"csrf_token": td, "confirm": "tia_ph"})
            check("deleting the account deletes their post photo files",
                  left and not any(os.path.exists(os.path.join(photos.POST_UPLOAD_DIR, n)) for n in left))
    finally:
        shutil.rmtree(photos.POST_UPLOAD_DIR)
        photos.POST_UPLOAD_DIR = real_dir

run("Post photos", test_post_photos)


def test_profile_posts_grid():
    import io, shutil, tempfile
    from PIL import Image
    import photos
    real_dir = photos.POST_UPLOAD_DIR
    photos.POST_UPLOAD_DIR = tempfile.mkdtemp()
    try:
        vic, wes = db.create_user("vic_g", "h"), db.create_user("wes_g", "h")
        buf = io.BytesIO(); Image.new("RGB", (500, 500), "pink").save(buf, "PNG")
        names = photos.save_post_photos([buf.getvalue(), buf.getvalue()])
        with_photos = db.create_post(vic, {"tmdb_id": 8201, "title": "Two Pics", "year": "2020",
                                           "poster_path": "/p.jpg"}, "fun", False, names)
        no_photos = db.create_post(vic, {"tmdb_id": 8202, "title": "Just Words", "year": "2020",
                                         "poster_path": "/q.jpg"}, "hi")
        hidden = db.create_post(vic, {"tmdb_id": 8203, "title": "Hidden One", "year": "2020",
                                      "poster_path": ""})
        db.hide_post(hidden)

        html = page(browser(wes), "/u/vic_g")
        check("Posts is the first tab, open by default",
              re.search(r'tab=posts"\s+aria-current="page"', html) is not None)
        grid = html.split('class="posts-grid"')[1]
        check("newest first: the poster tile before the photo tile",
              grid.index(f"#post-{no_photos}") < grid.index(f"#post-{with_photos}"))
        check("a photo post shows its first photo, with the 'several photos' icon",
              f"/post-photos/{names[0]}" in grid and f"/post-photos/{names[1]}" not in grid
              and "posts-tile-many" in grid and "2 photos" in grid)
        check("a post without photos shows the poster and title", "/q.jpg" in grid and "Just Words" in grid)
        check("hidden posts aren't in the grid", "Hidden One" not in grid)

        db.update_privacy(vic, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
        html = page(browser(wes), "/u/vic_g")
        check("private account: no posts grid for non-followers",
              "posts-grid" not in html and "can see their posts" in html)
        check("...and ?tab=posts can't sneak in", "posts-grid" not in page(browser(wes), "/u/vic_g?tab=posts"))
        check("the owner still sees theirs", "posts-grid" in page(browser(vic), "/u/vic_g"))
        empty = page(browser(wes), "/u/wes_g")
        check("no posts yet: a friendly line, with a link for the owner", "No posts yet." in empty
              and "Share your first one" in empty)
    finally:
        shutil.rmtree(photos.POST_UPLOAD_DIR)
        photos.POST_UPLOAD_DIR = real_dir

run("Posts grid on profiles", test_profile_posts_grid)


def test_comments_panel_and_posts_page():
    xan, yuki, zed = db.create_user("xan_c", "h"), db.create_user("yuki_c", "h"), db.create_user("zed_c", "h")
    db.update_privacy(xan, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
    db.follow(yuki, xan); db.approve_request(xan, yuki)
    older = db.create_post(xan, {"tmdb_id": 8301, "title": "Older Post", "year": "2020", "poster_path": ""}, "one")
    newer = db.create_post(xan, {"tmdb_id": 8302, "title": "Newer Post", "year": "2020", "poster_path": ""}, "two")
    yuki_b, xan_b = browser(yuki), browser(xan)
    js = {"X-Requested-With": "fetch"}

    # Profile grid -> all their posts, opened at the tapped one
    grid = page(yuki_b, "/u/xan_c").split('class="posts-grid"')[1]
    check("grid tiles open the posts page at that post", f'href="/u/xan_c/posts#post-{older}"' in grid)
    html = page(yuki_b, "/u/xan_c/posts")
    check("the posts page shows all their posts, newest first, as full cards",
          html.index("Newer Post") < html.index("Older Post") and f'id="post-{older}"' in html
          and "like-button" in html)
    check("private account: the posts page is a 404 for non-followers",
          browser(zed).get("/u/xan_c/posts").status_code == 404 and browser().get("/u/xan_c/posts").status_code == 404)
    check("capitals in the name redirect", yuki_b.get("/u/XAN_C/posts").status_code == 302)

    # The speech bubble knows where the panel is
    check("speech bubbles point comments.js at the panel",
          f'data-comments-url="/post/{newer}/comments"' in html)
    check("the panel lives in every page", 'id="comments-sheet"' in html)
    check("...with a spot for the post (wide screens) and the comments side",
          'class="comments-sheet-post"' in html and 'class="comments-sheet-side"' in html)

    # The panel itself: just the comments, no page around it
    panel = page(yuki_b, f"/post/{newer}/comments")
    check("the panel is just the comments + box", "comments-panel" in panel and "<html" not in panel
          and 'name="body"' in panel and "No comments yet" in panel)
    check("a private post's panel is a 404 for non-followers", browser(zed).get(f"/post/{newer}/comments").status_code == 404)

    t = token_from(yuki_b, f"/post/{newer}")
    r = yuki_b.post(f"/post/{newer}/comment", data={"csrf_token": t, "body": "cute!"}, headers=js)
    body = r.get_data(as_text=True)
    cid = db.get_comments(newer)[0]["id"]
    check("posting from the panel answers with the refreshed panel",
          r.status_code == 200 and "cute!" in body and "comment-new" in body and 'data-count="1"' in body)
    r = yuki_b.post(f"/post/{newer}/comment", data={"csrf_token": t, "body": "x" * 501}, headers=js)
    body = r.get_data(as_text=True)
    check("too long from the panel: 400, the message, and the text is kept",
          r.status_code == 400 and "up to 500 characters" in body and "x" * 501 in body)
    check("posting without a CSRF token is refused",
          yuki_b.post(f"/post/{newer}/comment", data={"body": "hi"}, headers=js).status_code == 400
          and len(db.get_comments(newer)) == 1)
    r = xan_b.post(f"/comment/{cid}/delete", data={"csrf_token": token_from(xan_b, f"/post/{newer}")}, headers=js)
    check("deleting from the panel answers with the refreshed panel",
          r.status_code == 200 and "Comment deleted." in r.get_data(as_text=True) and db.get_comments(newer) == [])

    # Review fixes: only real panel answers carry the marker
    check("panel answers carry the X-Mochi-Panel marker",
          yuki_b.get(f"/post/{newer}/comments").headers.get("X-Mochi-Panel") == "1")
    r = browser().post(f"/post/{newer}/comment", data={"body": "hi"}, headers=js)
    check("a logged-out comment (login redirect / error) has no marker, so it's never shown in the panel",
          r.headers.get("X-Mochi-Panel") is None)
    db.add_comment(yuki, newer, "bye")
    gone_cid = db.get_comments(newer)[0]["id"]
    db.hide_post(newer)
    r = yuki_b.post(f"/comment/{gone_cid}/delete", data={"csrf_token": t}, headers=js)
    check("deleting a comment as its post vanishes: 200 'Comment deleted.', not a 404",
          r.status_code == 200 and "Comment deleted." in r.get_data(as_text=True)
          and r.headers.get("X-Mochi-Panel") == "1" and db.get_comment(gone_cid) is None)
    db.unhide_post(newer)

    # The comment rate limit (10 a minute): the 11th is refused, text kept
    for i in range(11):
        r = yuki_b.post(f"/post/{newer}/comment", data={"csrf_token": t, "body": f"spam {i}"}, headers=js)
    check("too many comments: 429, the slow-down message, and the text is kept",
          r.status_code == 429 and "spam 10" in r.get_data(as_text=True)
          and not any(c["body"] == "spam 10" for c in db.get_comments(newer)))

    # The post page still has its comments section (with the same box)
    post_html = page(yuki_b, f"/post/{newer}")
    check("the post page shows comments in place (marked for comments.js)",
          f'class="comments" id="comments" data-post-id="{newer}"' in post_html and 'name="body"' in post_html)

run("Comments panel and scrolling through posts", test_comments_panel_and_posts_page)


def test_scripts_dont_share_names():
    # Plain <script> files on one page share their top-level names. If two
    # files both say "const photoInput", the second file stops with an error
    # and none of it runs (that broke the profile photo cropper once).
    import re, glob
    seen = {}
    for path in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "static", "js", "*.js"))):
        with open(path) as f:
            for name in re.findall(r"^(?:const|let|var|function|async function|class)\s+([A-Za-z_$][\w$]*)", f.read(), re.M):
                seen.setdefault(name, []).append(os.path.basename(path))
    shared = {name: files for name, files in seen.items() if len(files) > 1}
    check("no two scripts declare the same top-level name", not shared, str(shared))

run("Scripts don't clash", test_scripts_dont_share_names)


def test_author_can_delete_hidden_post():
    ana, bo = db.create_user("ana_h", "h"), db.create_user("bo_h", "h")
    hidden = db.create_post(ana, {"tmdb_id": 8401, "title": "Hidden One", "year": "2020", "poster_path": ""}, "oops")
    shown = db.create_post(ana, {"tmdb_id": 8402, "title": "Shown One", "year": "2020", "poster_path": ""}, "fine")
    db.hide_post(hidden)
    ana_b, bo_b = browser(ana), browser(bo)

    grid = page(ana_b, "/u/ana_h").split('class="posts-grid"')[1]
    check("your own grid shows your hidden post, marked and linking to its page",
          f'href="/post/{hidden}"' in grid and "posts-tile-hidden" in grid and "Hidden</span>" in grid)
    other = page(bo_b, "/u/ana_h")
    check("nobody else's grid shows it", "Hidden One" not in other and "Shown One" in other)

    html = page(ana_b, f"/post/{hidden}")
    check("the author can open it, with the admin note and Delete",
          "An admin hid this post" in html and f'action="/post/{hidden}/delete"' in html)
    check("...but no heart, comments or Report on it",
          "like-button" not in html and 'id="comments"' not in html and "/report/post/" not in html)
    check("anyone else still gets 404",
          bo_b.get(f"/post/{hidden}").status_code == 404 and browser().get(f"/post/{hidden}").status_code == 404)
    check("the scroll-through page still leaves it out", "Hidden One" not in page(bo_b, "/u/ana_h/posts"))
    check("an ordinary post page still has its heart and comments",
          "like-button" in page(ana_b, f"/post/{shown}") and "An admin hid" not in page(ana_b, f"/post/{shown}"))

    t = token_from(ana_b, f"/post/{shown}")
    check("liking or commenting on a hidden post is still refused, even for its author",
          ana_b.post(f"/post/{hidden}/like", data={"csrf_token": t}).status_code == 404
          and ana_b.post(f"/post/{hidden}/comment", data={"csrf_token": t, "body": "hi"}).status_code == 404)

    r = ana_b.post(f"/post/{hidden}/delete", data={"csrf_token": t})
    check("the author can delete it", r.status_code == 302 and db.get_post_row(hidden) is None)

run("Authors can delete a post an admin hid", test_author_can_delete_hidden_post)


def test_home_genre_rows():
    import tmdb
    one = lambda title: [{"id": 9100 + len(title), "title": title, "overview": "",
                          "poster_path": "", "backdrop_path": "/b.jpg", "year": "2020"}]
    saved = {name: getattr(appmod, name) for name in
             ("get_trending", "get_popular", "get_top_rated", "get_recommended_list", "get_genre_list")}
    asked = []
    try:
        appmod.get_trending = lambda: one("Trend Film")
        appmod.get_popular = lambda: one("Pop Film")
        appmod.get_top_rated = lambda: one("Top Film")
        appmod.get_recommended_list = lambda movie_id: []
        # Mysteries (9648) has nothing: that row should be left out
        appmod.get_genre_list = lambda genre_id: (asked.append(genre_id) or
                                                  ([] if genre_id == 9648 else one(f"Genre {genre_id}")))
        html = page(browser(db.create_user("gina_g", "h")), "/")
        titles = re.findall(r'<section class="movie-row">\s*<h2>(.*?)</h2>', html)
        check("the home page asks for every genre row", asked == [g for _, g in appmod.GENRE_ROWS])
        check("genre rows come after the usual rows, in order",
              titles[:3] == ["Trending this week", "Popular", "Top rated"]
              and titles[3:] == [t for t, g in appmod.GENRE_ROWS if g != 9648], str(titles))
        check("a genre with no movies is left out", "Mysteries" not in titles)
    finally:
        for name, fn in saved.items():
            setattr(appmod, name, fn)

    # tmdb.get_genre_list: asks TMDB for popular, well-known movies in that genre, once
    class FakeResponse:
        def raise_for_status(self): pass
        def json(self): return {"results": [{"id": 1, "title": "Laughs", "release_date": "2001-02-03"}]}
    calls = []
    real_get = tmdb.requests.get
    tmdb.requests.get = lambda url, params, timeout: (calls.append((url, params, timeout)) or FakeResponse())
    try:
        first = tmdb.get_genre_list(35)
        second = tmdb.get_genre_list(35)
    finally:
        tmdb.requests.get = real_get
    url, params, timeout = calls[0]
    check("get_genre_list asks /discover/movie for that genre, popular first, 300+ votes",
          url.endswith("/discover/movie") and params["with_genres"] == 35
          and params["sort_by"] == "popularity.desc" and params["vote_count.gte"] == 300 and timeout == 10)
    check("...and saves it, so the second time doesn't call TMDB",
          len(calls) == 1 and first == second and first[0]["title"] == "Laughs" and first[0]["year"] == "2001")

run("Genre rows on the home page", test_home_genre_rows)


def test_comment_pages():
    ida, jo, kit = db.create_user("ida", "h"), db.create_user("jo", "h"), db.create_user("kit", "h")
    post = post_entry(ida, 7300, "Talky")
    jo_b, ida_b, kit_b = browser(jo), browser(ida), browser(kit)
    t = token_from(jo_b, f"/post/{post}")

    r = jo_b.post(f"/post/{post}/comment", data={"csrf_token": t, "body": "<b>so cute</b>"})
    comment = db.get_comments(post)[0]["id"]
    check("comment saved, back to it", r.status_code == 302 and r.location.endswith(f"#comment-{comment}"))
    html = page(jo_b, f"/post/{post}")
    check("comment shows, and HTML is shown as plain text",
          "&lt;b&gt;so cute&lt;/b&gt;" in html and "<b>so cute</b>" not in html)
    check("the post's owner is notified",
          [n["kind"] for n in db.get_notifications(ida)] == ["comment"])

    jo_b.post(f"/post/{post}/comment", data={"csrf_token": t, "body": "   "})
    jo_b.post(f"/post/{post}/comment", data={"csrf_token": t, "body": "x" * 501})
    check("empty and too-long comments are refused", len(db.get_comments(post)) == 1)
    check("logged out: Log in to comment, and posting asks you to log in",
          "Log in</a> to comment" in page(browser(), f"/post/{post}")
          and browser().post(f"/post/{post}/comment", data={"body": "hi"}).status_code in (302, 400))

    # Deleting: only the writer or the post owner
    tk = token_from(kit_b, f"/post/{post}")
    check("someone else can't delete it",
          kit_b.post(f"/comment/{comment}/delete", data={"csrf_token": tk}).status_code == 404)
    check("...and doesn't see a Delete button", "comment-delete" not in page(kit_b, f"/post/{post}"))
    check("the post owner sees Delete", "comment-delete" in page(ida_b, f"/post/{post}"))
    ti = token_from(ida_b, f"/post/{post}")
    ida_b.post(f"/comment/{comment}/delete", data={"csrf_token": ti})
    check("the post owner can delete it", db.get_comments(post) == [])

    # Report -> admin hides -> restore
    mine = db.add_comment(jo, post, "rude thing")
    check("can't report your own comment", jo_b.get(f"/report/comment/{mine}").status_code == 404)
    kit_b.post(f"/report/comment/{mine}", data={"csrf_token": tk, "reason": "harassment"})
    boss = db.create_user("boss_e", "h"); db.set_admin("boss_e")
    boss_b = browser(boss)
    admin_html = page(boss_b, "/admin")
    check("the admin page shows the reported comment", "rude thing" in admin_html and "Hide comment" in admin_html)
    report_id = [r for r in db.get_open_reports() if r["target_type"] == "comment"][0]["id"]
    tb = token_from(boss_b, "/admin")
    boss_b.post(f"/admin/reports/{report_id}/hide", data={"csrf_token": tb})
    check("hidden comment disappears from the post", "rude thing" not in page(kit_b, f"/post/{post}"))
    check("...and is in Hidden content", "rude thing" in page(boss_b, "/admin"))
    boss_b.post(f"/admin/restore/comment/{mine}", data={"csrf_token": tb})
    check("Restore brings it back", "rude thing" in page(kit_b, f"/post/{post}"))

    # Blocks: you don't see comments from someone with a block
    db.block(kit, jo)
    check("blocked people's comments are left out", "rude thing" not in page(kit_b, f"/post/{post}"))
    check("...and can't be reported", kit_b.get(f"/report/comment/{mine}").status_code == 404)

    # Banning someone closes reports about their comments
    db.report(ida, "comment", mine, "spam")
    db.ban_user(jo); db.resolve_reports_about_user(jo, "hidden")
    check("ban closes reports about their comments",
          not [r for r in db.get_open_reports() if r["target_type"] == "comment"])

run("Comments: write, delete, report, hide", test_comment_pages)


def test_notification_pages():
    lea, max_, ned = db.create_user("lea", "h"), db.create_user("max", "h"), db.create_user("ned", "h")
    db.update_privacy(ned, is_private=True, show_log=True, show_ratings=True, show_watchlist=True)
    post = post_entry(lea, 7400, "Bell Test")
    lea_b = browser(lea)
    check("no bubble with nothing new", "bell-bubble" not in page(lea_b, "/feed"))

    db.follow(max_, lea)
    db.like(max_, post)
    comment = db.add_comment(max_, post, "loved this one")
    html = page(lea_b, "/feed")
    check("the bell shows 3 unread", "(3 unread)" in html and '>3</span>' in html)

    html = page(lea_b, "/notifications")
    check("follow, like and comment are all listed",
          "started following you" in html and "liked your post about" in html
          and "loved this one" in html)
    check("the comment links straight to it", f"/post/{post}#comment-{comment}" in html)
    check("they're marked new this time", html.count('class="notification unread"') == 3)
    check("...and the bell is cleared on the same page", "bell-bubble" not in html)
    check("opening the page marks them read", db.count_unread_notifications(lea) == 0)
    check("next visit: no longer new", 'notification unread' not in page(lea_b, "/notifications"))

    db.follow(lea, ned)
    ned_html = page(browser(ned), "/notifications")
    check("follow request links to the requests page",
          "asked to follow you" in ned_html
          and 'href="/follow-requests"' in ned_html.split('class="notification-list"')[1])
    db.approve_request(ned, lea)
    check("accepted request shows", "accepted your follow request" in page(lea_b, "/notifications"))
    check("logged out: asks you to log in", browser().get("/notifications").status_code == 302)
    check("an empty list is friendly", "No notifications yet" in page(browser(max_), "/notifications"))

run("Notifications and the bell", test_notification_pages)


def test_like_without_reload():
    olly, pat = db.create_user("olly_e", "h"), db.create_user("pat_e", "h")
    post = post_entry(olly, 7500, "Pop")
    pat_b, olly_b = browser(pat), browser(olly)
    t = token_from(pat_b, f"/post/{post}")
    js = {"X-Requested-With": "fetch"}

    r = pat_b.post(f"/post/{post}/like", data={"csrf_token": t}, headers=js)
    check("likes.js gets a small JSON answer, no redirect",
          r.status_code == 200 and r.get_json() == {"liked": True, "like_count": None}, str(r.get_json()))
    check("...and the count stays private for non-owners", r.get_json()["like_count"] is None)
    r = pat_b.post(f"/post/{post}/unlike", data={"csrf_token": t}, headers=js)
    check("unlike answers liked: false", r.get_json()["liked"] is False)

    pat_b.post(f"/post/{post}/like", data={"csrf_token": t}, headers=js)
    to = token_from(olly_b, f"/post/{post}")
    r = olly_b.post(f"/post/{post}/like", data={"csrf_token": to}, headers=js)
    check("the owner gets the count", r.get_json() == {"liked": True, "like_count": 2})

    check("the form knows both addresses",
          f'data-unlike-url="/post/{post}/unlike"' in page(pat_b, f"/post/{post}"))
    check("no CSRF token: refused even from likes.js",
          pat_b.post(f"/post/{post}/like", headers=js).status_code == 400)

    for _ in range(61):
        r = pat_b.post(f"/post/{post}/like", data={"csrf_token": t}, headers=js)
    check("too many likes: 429 so likes.js falls back to the normal way", r.status_code == 429)

    # The post disappears between the check and the answer: a 404, not a crash
    import app as app_module
    real_get_post, calls = db.get_post, []
    def vanishing(viewer, entry):
        calls.append(1)
        return real_get_post(viewer, entry) if len(calls) == 1 else None
    db.get_post = vanishing
    db.clean_rate_events()
    conn = db.get_connection(); conn.execute("DELETE FROM rate_events"); conn.commit(); conn.close()
    try:
        r = pat_b.post(f"/post/{post}/unlike", data={"csrf_token": t}, headers=js)
    finally:
        db.get_post = real_get_post
    check("a post that vanished mid-like answers 404, not a crash", r.status_code == 404)

run("Liking without reloading", test_like_without_reload)


def test_legal_pages():
    for url, words in (("/terms", "13 or older"), ("/privacy", "one cookie")):
        r = browser().get(url)
        check(f"{url} opens for logged-out visitors", r.status_code == 200 and words in r.get_data(as_text=True))
    check("footer links to Terms and Privacy", 'href="/terms"' in page(browser(), "/login")
          and 'href="/privacy"' in page(browser(), "/login"))
    signup = page(browser(), "/signup")
    check("sign-up mentions the Terms and Privacy", "you agree to the" in signup and 'href="/privacy"' in signup)

run("Terms and Privacy pages", test_legal_pages)


def start_site(env):
    """
    Start the site in a separate Python with these settings (the production
    checks run when app.py loads). Uses a throwaway database, never the real one.
    Returns (did it start?, its output).
    """
    import subprocess, sys, tempfile
    folder = tempfile.mkdtemp()
    code = ("import db, os; db.DB_FILE = os.path.join(%r, 'x.db'); import app; "
            "print('cookie_secure', app.app.config.get('SESSION_COOKIE_SECURE'))" % folder)
    clean_env = {k: v for k, v in os.environ.items()
                 if k not in ("FLASK_SECRET_KEY", "FLASK_DEBUG", "MOCHIROLL_ENV")}
    clean_env.update(env)
    result = subprocess.run([sys.executable, "-c", code], env=clean_env, capture_output=True,
                            text=True, cwd=os.path.dirname(os.path.abspath(db.__file__)))
    return result.returncode == 0, result.stdout + result.stderr


def test_production_settings():
    check("login cookie: JavaScript can't read it", appmod.app.config["SESSION_COOKIE_HTTPONLY"] is True)
    check("login cookie: SameSite=Lax", appmod.app.config["SESSION_COOKIE_SAMESITE"] == "Lax")

    ok, out = start_site({})
    check("in the Codespace (not production): starts, no HTTPS-only cookie", ok and "cookie_secure False" in out, out[-300:])
    ok, out = start_site({"MOCHIROLL_ENV": "production"})
    check("production without a secret key: refuses to start", not ok and "FLASK_SECRET_KEY" in out)
    ok, out = start_site({"MOCHIROLL_ENV": "production", "FLASK_SECRET_KEY": "short"})
    check("production with a short secret key: refuses to start", not ok)
    good_key = "k" * 64
    ok, out = start_site({"MOCHIROLL_ENV": "production", "FLASK_SECRET_KEY": good_key, "FLASK_DEBUG": "1"})
    check("production with debug on: refuses to start", not ok and "Debug mode" in out)
    ok, out = start_site({"MOCHIROLL_ENV": "production", "FLASK_SECRET_KEY": good_key, "FLASK_DEBUG": "on"})
    check("...whatever word turns debug on", not ok and "Debug mode" in out)
    ok, out = start_site({"MOCHIROLL_ENV": "production", "FLASK_SECRET_KEY": good_key})
    check("production done right: starts, cookie only over HTTPS", ok and "cookie_secure True" in out, out[-300:])


def test_backups():
    import tempfile, shutil, sqlite3
    from datetime import datetime, timedelta
    import backup, photos
    folder = tempfile.mkdtemp()
    backup.BACKUP_DIR = folder
    saved_root = photos.UPLOADS_ROOT
    photos.UPLOADS_ROOT = tempfile.mkdtemp()
    for sub, name in (("avatars", "abc.webp"), ("posts", "def.webp")):
        os.makedirs(os.path.join(photos.UPLOADS_ROOT, sub))
        open(os.path.join(photos.UPLOADS_ROOT, sub, name), "wb").write(b"photo")
    try:
        made = backup.make_backup()
        copy = sqlite3.connect(os.path.join(made, "movielog.db"))
        users = copy.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        copy.close()
        check("backup has a working copy of the database", users > 0)
        check("...and the profile photos", os.path.exists(os.path.join(made, "uploads", "avatars", "abc.webp")))
        check("...and the post photos", os.path.exists(os.path.join(made, "uploads", "posts", "def.webp")))

        old = datetime.now() - timedelta(days=15)
        recent = datetime.now() - timedelta(days=13)
        for when in (old, recent):
            os.makedirs(os.path.join(folder, when.strftime(backup.NAME_FORMAT)))
        os.makedirs(os.path.join(folder, "my notes"))     # not a backup folder
        check("deletes only backups older than 14 days", backup.delete_old_backups() == 1)
        left = os.listdir(folder)
        check("keeps the recent ones and anything else",
              old.strftime(backup.NAME_FORMAT) not in left and recent.strftime(backup.NAME_FORMAT) in left
              and "my notes" in left)
    finally:
        photos.UPLOADS_ROOT = saved_root
        shutil.rmtree(folder)

run("Production settings", test_production_settings)
run("Backups", test_backups)


# ---------------------------------------------------------------------------
print(f"\n{passed} passed, {failed} failed")
if failed == 0:
    print("All page tests pass!")
os.remove(db.DB_FILE)

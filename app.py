"""
app.py: the Flask website.

Each "route" is a function that runs when someone visits a URL.
It usually gets some data, then returns render_template("page.html", ...)
to show an HTML page from the templates/ folder.

Run locally with:  flask --app app run --debug
(Codespaces will offer to open the page in your browser.)
"""

import os
import re
from datetime import datetime, timezone
import sqlite3
from functools import wraps

import click   # comes with Flask: it makes terminal commands like `flask make-admin`

from flask import (Flask, render_template, request, redirect, url_for, session, flash, abort, g,
                   send_from_directory, jsonify)
from werkzeug.security import generate_password_hash, check_password_hash
from flask_wtf.csrf import CSRFProtect, CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix   # comes with Flask (Werkzeug)

import db
import photos
from tmdb import (search_movie, get_details, get_cast, get_reviews, get_keywords,
                  get_genre, find_person, find_keyword, discover, POSTER_URL,
                  BACKDROP_URL, get_trending, get_popular, get_top_rated,
                  get_recommended_list, get_genre_list)
from movie_log import build_profile, score_movie, get_recommendations_for 

import requests

app = Flask(__name__)
# Signs the login cookie. Store FLASK_SECRET_KEY as a Codespaces secret (any long random string).
DEV_SECRET_KEY = "dev-only-change-me"
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or DEV_SECRET_KEY

# Login cookie safety, everywhere:
#   HTTPONLY: page JavaScript can't read the cookie (so a sneaky script can't steal it)
#   SAMESITE "Lax": other websites can't send it along with their own forms
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# =============================================================================
# Production mode (the real public site): set MOCHIROLL_ENV=production on the
# host. Here in the Codespace it's off, so nothing below changes anything.
# =============================================================================
PRODUCTION = os.environ.get("MOCHIROLL_ENV") == "production"
if PRODUCTION:
    # 1. A real secret key, or refuse to start. With the dev key (which is
    #    public on GitHub), anyone could forge a login cookie for any account.
    if app.secret_key == DEV_SECRET_KEY or len(app.secret_key) < 32:
        raise RuntimeError("Production needs FLASK_SECRET_KEY set to a long random string "
                           "(at least 32 characters). Make one with:  "
                           "python -c \"import secrets; print(secrets.token_hex(32))\"")
    # 2. Debug mode off, or refuse to start. Debug mode shows code and lets
    #    error pages run Python, which must never happen on a public site.
    # (app.debug is True for ANY FLASK_DEBUG value Flask treats as "on")
    if app.debug:
        raise RuntimeError("Debug mode must be off in production (don't use --debug).")
    # 3. Only send the login cookie over HTTPS (the padlock), never plain HTTP
    app.config["SESSION_COOKIE_SECURE"] = True
    # 4. Hosts put a "proxy" in front of the site, so every request seems to
    #    come from the proxy's address. ProxyFix reads the visitor's real
    #    address (and whether they used HTTPS) from the one proxy in front.
    #    Without this, all sign-ups would share one rate limit.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
# The biggest request Flask accepts: a post's 4 photos of up to 5 MB each,
# plus a little room for the rest of the form. Anything bigger is stopped
# before it's even read (413). Each photo is still checked for 5 MB.
app.config["MAX_CONTENT_LENGTH"] = 21 * 1024 * 1024

# CSRF protection: every POST form must include a secret hidden token
# ({{ csrf_token() }} in the template). Another website can't know the token,
# so it can't secretly submit our forms (like "delete") using a visitor's login.
# Any POST without the right token is rejected (see csrf_error below).
csrf = CSRFProtect(app)

# Make sure the tables exist and any new migrations have run, every time the
# site starts (both `flask run` and `python app.py`). Safe to run repeatedly.
db.init_db()
db.clean_rate_events()   # tidy up old rate-limit rows each time the site starts


# =============================================================================
# Terminal commands (run in the Bash terminal, not Python):
#   flask --app app make-admin USERNAME            -> make them an admin
#   flask --app app make-admin USERNAME --remove   -> take admin away
# There's no admin signup page on purpose (hard part 11 in ROADMAP.md).
# =============================================================================

@app.cli.command("make-admin")
@click.argument("username")
@click.option("--remove", is_flag=True, help="Take admin away instead.")
def make_admin_command(username, remove):
    """Make USERNAME an admin (or take it away with --remove)."""
    user = db.get_user_by_username(username)
    if user is None:
        click.echo(f"No user called {username!r}. Check the spelling and try again.")
        raise SystemExit(1)
    db.set_admin(user["username"], not remove)
    if remove:
        click.echo(f"{user['username']} is no longer an admin.")
    else:
        click.echo(f"{user['username']} is now an admin.")


# The preset avatars: name saved in the database -> the emoji shown.
# Only names in this list are accepted from the Settings form.
AVATARS = {
    "mochi": "🍡", "cat": "🐱", "bunny": "🐰", "bear": "🐻",
    "panda": "🐼", "frog": "🐸", "chick": "🐥", "fox": "🦊",
    "strawberry": "🍓", "peach": "🍑", "boba": "🧋", "cookie": "🍪",
}

# Soft background colors for the avatar circle (pastels that suit the pink theme)
AVATAR_COLORS = ["#f6c6d3", "#ffd6a5", "#fdffb6", "#caffbf",
                 "#9bf6ff", "#bdb2ff", "#ffc6ff", "#e9e3dc"]


# Usernames that could trick people (pretending to be staff) or clash with
# pages on the site. Nobody can sign up with these or change to them.
RESERVED_USERNAMES = {
    "admin", "administrator", "mod", "moderator", "staff", "support", "help",
    "mochiroll", "root", "system", "official", "null", "undefined", "me",
    "login", "logout", "signup", "settings", "search", "discover", "log", "rank",
    "watchlist", "stats", "recommend", "movie", "u", "feed", "notifications",
    "post", "about", "terms", "privacy", "api", "static",
}


def username_problem(username):
    """
    Check a username against the rules. Returns a friendly message saying
    what's wrong, or None if it's fine. Used by sign-up and change-username.
    """
    if not 3 <= len(username) <= 20:
        return "Usernames need 3 to 20 characters."
    # re.fullmatch: the WHOLE name must be letters, numbers, _ or .
    if not re.fullmatch(r"[A-Za-z0-9_.]+", username):
        return "Usernames can only use letters, numbers, _ and ."
    if username.lower() in RESERVED_USERNAMES:
        return "That username isn't available."
    return None


@app.template_filter("month_year")
def month_year(timestamp):
    """Turn "2026-12-11 01:03:09" into "December 2026" (used as {{ x | month_year }})."""
    if not timestamp:
        return ""
    return datetime.strptime(timestamp[:10], "%Y-%m-%d").strftime("%B %Y")


@app.template_filter("time_ago")
def time_ago(timestamp):
    """
    Turn a saved time into "just now", "5m ago", "3h ago", "2d ago", or a date
    for anything older than a week. Times are saved in UTC (CURRENT_TIMESTAMP);
    a few older entries only have a date, so that works too.
    """
    if not timestamp:
        return ""
    try:
        then = datetime.strptime(timestamp[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            then = datetime.strptime(timestamp[:10], "%Y-%m-%d")
        except ValueError:
            return ""                    # some other format: show nothing rather than crash
    seconds = (datetime.now(timezone.utc).replace(tzinfo=None) - then).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 60 * 60:
        return f"{int(seconds // 60)}m ago"
    if seconds < 24 * 60 * 60:
        return f"{int(seconds // 3600)}h ago"
    if seconds < 7 * 24 * 60 * 60:
        return f"{int(seconds // 86400)}d ago"
    return f"{then.day} {then:%b %Y}"


@app.context_processor
def add_globals():
    """Makes these available in every template."""
    # Should this page show the one-time privacy notice? Only for a logged-in
    # user whose account existed before Phase B and who hasn't dismissed it.
    # (g.user was already looked up by check_logged_in_user)
    user = g.get("user")
    show_privacy_notice = user is not None and not user["seen_privacy_notice"]
    # How many follow requests are waiting (a little number in the profile menu)
    request_count = db.count_follow_requests(user["id"]) if user else 0
    is_admin = bool(user and user["is_admin"])
    # The number in the pink bubble on the bell
    unread_count = db.count_unread_notifications(user["id"]) if user else 0
    return {"POSTER_URL": POSTER_URL, "BACKDROP_URL": BACKDROP_URL,
            "AVATARS": AVATARS, "AVATAR_COLORS": AVATAR_COLORS,
            "show_privacy_notice": show_privacy_notice,
            "request_count": request_count,
            "unread_count": unread_count,
            "is_admin": is_admin}


def back_or(default_url):
    """
    The page the user came from, but ONLY if it's on our own site.
    request.referrer comes from the browser, so it could point anywhere
    (e.g. a scam site); then we use default_url instead.
    """
    back = request.referrer
    if back and back.startswith(request.host_url):
        return back
    return default_url


BANNED_MESSAGE = "This account has been suspended for breaking the community rules."
SLOW_DOWN_MESSAGE = "Slow down a little! You've done that a lot just now. Try again in a bit."


def actor_for_limits():
    """Who to count for rate limits: the logged-in user, or else their IP address."""
    if session.get("user_id"):
        return f"user:{session['user_id']}"
    return f"ip:{request.remote_addr}"


@app.before_request
def check_logged_in_user():
    """
    Runs before EVERY page. The login cookie only remembers a user id and
    name, and the account may have changed since it was set (deleted or
    renamed on another device). So check it against the database each time:
      - account gone   -> log this browser out
      - account exists -> refresh the remembered username
    The user row is kept in g.user ("g" = a place for things that only last
    for this one request) so other code can reuse it without asking again.
    """
    g.user = None
    if request.endpoint == "static":
        return  # CSS, pictures and scripts don't need the user
    if "user_id" in session:
        user = db.get_user_by_id(session["user_id"])
        if user is None:
            session.clear()
            flash("Please log in again.")
        elif user["banned_at"]:
            session.clear()
            flash(BANNED_MESSAGE)
        else:
            g.user = user
            session["username"] = user["username"]


def login_required(view):
    """
    Put @login_required above a route to make it logged-in only.
    If nobody is logged in, it sends them to the login page.
    (Already done for you. Decorators are an advanced Python feature.)
    """
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped

@app.errorhandler(requests.RequestException)
def tmdb_error(e):
    """Shown whenever a TMDB request fails (slow, down, or an error response)."""
    return render_template("error.html",
                           message="We couldn't reach the movie database. Please try again in a moment."), 503

@app.errorhandler(413)
def too_big(error):
    """The upload was bigger than MAX_CONTENT_LENGTH: say so kindly."""
    flash("Those photos are too big. Each photo can be up to 5 MB.")
    if request.endpoint == "new_post":
        # The form's address carries ?movie_id=, so the chosen movie is kept
        return redirect(url_for("new_post", movie_id=request.args.get("movie_id", type=int)))
    return redirect(url_for("settings"))


@app.errorhandler(CSRFError)
def csrf_error(e):
    """Shown when a form arrives without a valid CSRF token (e.g. the page was open too long)."""
    return render_template("error.html",
                           message="That form expired. Please go back, refresh the page, and try again."), 400

@app.errorhandler(404)
def not_found(e):
    return render_template("error.html",
                           message="We couldn't find that page. It may have rolled away. 🍡"), 404

# =============================================================================
# PART 12-13: Home and search
# =============================================================================

# The genre rows on the home page, in order: (row title, TMDB's genre number).
# TMDB's genre numbers never change (see tmdb.get_genre for the full list).
GENRE_ROWS = [
    ("Action", 28),
    ("Comedies", 35),
    ("Romance", 10749),
    ("Thrillers", 53),
    ("Animated", 16),
    ("Horror", 27),
    ("Sci-fi", 878),
    ("Dramas", 18),
    ("Family movie night", 10751),
    ("Mysteries", 9648),
]


@app.route("/")
def index():
    """
    Logged in: the streaming-style home page (hero banner + side-scrolling rows).
    Logged out: the welcome page (pitch, three steps, Sign up / Log in,
    over a wall of trending posters).
    """
    if "user_id" not in session:
        trending = get_trending()  # cached, so visitors don't cost TMDB calls
        return render_template("welcome.html", trending=trending)

    user_id = session["user_id"]
    log = db.get_log(user_id)
    watchlist_items = db.get_watchlist(user_id)
    seen_ids = {m["tmdb_id"] for m in log} | {w["tmdb_id"] for w in watchlist_items}

    # Every row is a dictionary: a title + a list of movies (id, title, poster_path).
    # The TMDB lists come from the cache, so reloading doesn't call TMDB again.
    trending = get_trending()
    rows = []

    # "Because you loved X": X is your #1 movie in the Loved bucket.
    # get_log() lists Loved first, best first, so it's the first loved one.
    favorite = next((m for m in log if m["bucket"] == "loved"), None)
    picks = []
    if favorite:
        picks = [m for m in get_recommended_list(favorite["tmdb_id"])
                 if m["id"] not in seen_ids]
        if picks:
            rows.append({"title": f"Because you loved {favorite['title']}", "movies": picks})

    rows.append({"title": "Trending this week", "movies": trending})
    rows.append({"title": "Popular", "movies": get_popular()})
    rows.append({"title": "Top rated", "movies": get_top_rated()})

    if watchlist_items:
        # Watchlist rows use "tmdb_id"; the other rows use "id", so match them up
        rows.append({"title": "On your watchlist", "movies": [
            {"id": w["tmdb_id"], "title": w["title"], "poster_path": w["poster_path"]}
            for w in watchlist_items
        ]})

    # Genre rows, like Netflix (each one cached for 6 hours, like the rows above).
    # An empty list (TMDB had nothing) is simply left out.
    for title, genre_id in GENRE_ROWS:
        movies = get_genre_list(genre_id)
        if movies:
            rows.append({"title": title, "movies": movies})

    # The hero: your personal pick (first "because you loved" movie with a wide
    # picture). New users with no loved movies get the top trending movie instead.
    hero = next((m for m in picks if m["backdrop_path"]), None)
    hero_reason = f"Because you loved {favorite['title']}" if hero else "Trending this week"
    if hero is None:
        hero = next((m for m in trending if m["backdrop_path"]), None)

    hero_on_watchlist = hero is not None and hero["id"] in {w["tmdb_id"] for w in watchlist_items}
    return render_template("home.html", hero=hero, hero_reason=hero_reason,
                           hero_on_watchlist=hero_on_watchlist, rows=rows)


@app.route("/search")
def search():
    """
    Search results page. The search box sends the title as ?q=Inception in the URL.

    Steps:
      1. Read it with request.args.get("q", "").
      2. If it's empty, redirect back to the homepage.
      3. Call search_movie(q).
      4. Return render_template("search.html", query=q, results=results)
    """
    q = request.args.get("q", "")
    if not q:
        return redirect(url_for("index"))
    results = search_movie(q)
    # People too: blocked users are already left out by db.search_users
    people = db.search_users(q, session.get("user_id"))
    return render_template("search.html", query=q, results=results, people=people)


# =============================================================================
# PART 14: Movie details page
# =============================================================================

@app.route("/movie/<int:movie_id>")
def movie(movie_id):
    """
    Full info page for one movie: /movie/27205

    Steps:
      1. Call get_details, get_cast, get_reviews, and get_keywords.
      2. If someone is logged in, also check whether this movie is already in
         their log (db.get_log_entry) so the page can say "Already logged".
      3. render_template("movie.html", ...) passing everything the page needs.
    """
    try:
        details = get_details(movie_id)
    except requests.HTTPError:
        abort(404)

    details = get_details(movie_id)
    cast = get_cast(movie_id)
    reviews = get_reviews(movie_id)
    keywords = get_keywords(movie_id)
    entry = None
    if session.get("user_id"):
        entry = db.get_log_entry(session["user_id"], movie_id)

    on_watchlist = False
    if session.get("user_id"):
        on_watchlist = db.is_on_watchlist(session["user_id"], movie_id)

    # Reviews written on Mochiroll: only from people whose log this viewer
    # may see (can_view also leaves out blocks and banned accounts)
    viewer_id = session.get("user_id")
    mochi_reviews = [r for r in db.get_movie_reviews(movie_id)
                     if db.can_view(viewer_id, r["user_id"], "log")]

    return render_template("movie.html", details=details, cast=cast,
                       reviews=reviews, keywords=keywords, entry=entry,
                       on_watchlist=on_watchlist, mochi_reviews=mochi_reviews,
                       REVIEW_MAX=db.REVIEW_MAX,
                       BUCKET_NAMES={"loved": "Loved", "fine": "Fine", "disliked": "Didn't like"})

# =============================================================================
# PART 17: Accounts
# =============================================================================

@app.route("/signup", methods=["GET", "POST"])
def signup():
    """
    GET: show the sign-up form (templates/signup.html).
    POST: the form was submitted:
      1. Read username and password from request.form.
      2. Check that neither is empty and that the username isn't taken
         (db.get_user_by_username). If there's a problem, flash() a message
         and show the form again.
      3. Save the user with db.create_user(username, generate_password_hash(password)).
         Never store the plain password!
      4. Log them in: session["user_id"] = the new user's id.
      5. Redirect to the homepage.
    """
    if request.method == "POST":
        # Step 1: read the form
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        # Step 2: neither can be empty
        if not username or not password:
            flash("Please fill in both fields.")
            return render_template("signup.html")

        # Step 2a: they must confirm they're 13 or older (the checkbox is
        # "required" in the page, but anyone can remove that, so check here too)
        if "age_ok" not in request.form:
            flash("You need to be 13 or older to join Mochiroll.")
            return render_template("signup.html")

        # Step 2b: the username must follow the rules (length, letters, not reserved)
        problem = username_problem(username)
        if problem:
            flash(problem)
            return render_template("signup.html")

        # Step 3: username must not be taken
        if db.get_user_by_username(username):
            flash("That username is taken.")
            return render_template("signup.html")


        # Step 3a: at most 5 new accounts per IP address per hour (stops
        # someone making lots of accounts to spam with)
        if not db.rate_limit_ok(f"ip:{request.remote_addr}", "signup"):
            flash(SLOW_DOWN_MESSAGE)
            return render_template("signup.html")

        # Step 4: create user with hashed password. If someone took the same
        # name in the split second since step 3, the database refuses it.
        try:
            user_id = db.create_user(username, generate_password_hash(password),
                                     age_confirmed=True)
        except sqlite3.IntegrityError:
            flash("That username is taken.")
            return render_template("signup.html")

        # Step 5: log them in
        session["user_id"] = user_id
        session["username"] = username
        # Step 6: welcome and go home
        flash("Welcome to Mochiroll!")
        return redirect(url_for("index"))
    
    return render_template("signup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """
    GET: show the login form.
    POST:
      1. Look up the user by username.
      2. If there's no user, or check_password_hash(user["password_hash"], password)
         is False, flash "Wrong username or password" and show the form again.
         (Use the same message for both, so people can't guess which usernames exist.)
      3. Otherwise set session["user_id"] and session["username"], then redirect home.
    """
    if request.method == "POST":
        # Step 1: read form
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        # Step 2: look up user
        user = db.get_user_by_username(username)

        # Step 3: check password
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Wrong username or password.")
            return render_template("login.html")

        # Step 3a: a banned account can't log in. (Checked only after the
        # right password, so this can't be used to test usernames.)
        if user["banned_at"]:
            flash(BANNED_MESSAGE)
            return render_template("login.html")

        # Step 4: log in and redirect
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        flash("Welcome back!")
        return redirect(url_for("index"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    """
    Clear the session (session.clear()) and redirect to the homepage.
    POST only: logging out changes data, so it's a form button, not a link.
    """
    session.clear()
    flash("Logged out.")
    return redirect(url_for("index"))


# =============================================================================
# PART 18: The user's log
# =============================================================================

@app.route("/log")
@login_required
def my_log():
    """
    Show the logged-in user's movies (templates/log.html).

    Bonus: let the user sort with ?sort=rating or ?sort=date
    (read it from request.args, like in search).
    """
    movies = db.get_log(session["user_id"])
    return render_template("log.html", movies=movies)


@app.route("/log/add/<int:movie_id>", methods=["POST"])
@login_required
def add_to_log(movie_id):
    """
    Runs when the "Log it" form on a movie page is submitted.

    Steps:
      1. Read rating, date_watched, and notes from request.form.
      2. Fetch the movie's details, cast, and keywords from TMDB.
      3. Save it with db.add_log_entry(session["user_id"], movie_dict).
         Build movie_dict exactly like your terminal version did in Part 6,
         so your recommender code still works.
      4. flash("Added to your log!") and redirect to the movie page.
    """
    bucket = request.form.get("bucket")
    if bucket not in db.BUCKET_ORDER:
        flash("Pick Loved, Fine, or Didn't like.")
        return redirect(url_for("movie", movie_id=movie_id))

    # The shared review (optional): check its length and the rate limit
    review = request.form.get("review", "")
    problem = review_problem(review)
    if problem:
        flash(problem)
        return redirect(url_for("movie", movie_id=movie_id))

    details = get_details(movie_id)
    cast = get_cast(movie_id)
    keywords = get_keywords(movie_id)

    pending = {
        "tmdb_id": movie_id,
        "title": details["title"],
        "year": details["year"],
        "bucket": bucket,
        "my_rating": round(float(request.form.get("my_rating", 0)), 2), 
        "date_watched": request.form.get("date_watched", ""),
        "notes": request.form.get("notes", ""),
        "review": review,
        "has_spoilers": "has_spoilers" in request.form,
        "runtime": details["runtime"],
        "genres": details["genres"],
        "cast": cast["cast"],
        "director": cast["director"],
        "keywords": keywords,
        "poster_path": details["poster_path"],
    }

    others = db.get_bucket(session["user_id"], bucket)

    if not others:
        pending["position"] = 0
        db.add_log_entry(session["user_id"], pending)
        db.remove_from_watchlist(session["user_id"], pending["tmdb_id"])
        db.clear_pending(session["user_id"])   # forget any ranking left half-done
        flash("Added to your log :)")
        return redirect(url_for("movie", movie_id=movie_id))

    # Wait in the database (not the cookie: a long review could be too big).
    # lo/hi (the part of the list still to ask about) wait in the same row,
    # so they can never get out of step with the movie.
    pending["lo"] = 0
    pending["hi"] = len(others)
    db.save_pending(session["user_id"], pending)
    return redirect(url_for("rank"))

@app.route("/rank", methods=["GET", "POST"])
@login_required
def rank():
    pending = db.get_pending(session["user_id"])
    if not pending:
        return redirect(url_for("index"))

    # Logged it some other way since (e.g. into an empty bucket)? Then this
    # half-done ranking is out of date: forget it instead of logging twice.
    if db.get_log_entry(session["user_id"], pending["tmdb_id"]):
        db.clear_pending(session["user_id"])
        return redirect(url_for("movie", movie_id=pending["tmdb_id"]))

    others = db.get_bucket(session["user_id"], pending["bucket"])
    # The bucket may have changed size since (e.g. a movie was deleted), so
    # keep lo/hi inside the list
    hi = min(pending.get("hi", len(others)), len(others))
    lo = min(pending.get("lo", 0), hi)
    if not others or lo == hi:
        mid = lo
    else:
        mid = min((lo + hi) // 2, len(others) - 1)

    if request.method == "POST":
        # 1. Narrow the range based on the answer
        choice = request.form.get("choice")
        if choice == "new":
            hi = mid
        elif choice == "old":
            lo = mid + 1
        else:
            lo = mid
            hi = mid

        # 2. Down to one spot? Save it.
        if lo == hi:
            pending["position"] = lo
            db.add_log_entry(session["user_id"], pending)
            db.remove_from_watchlist(session["user_id"], pending["tmdb_id"])
            db.clear_pending(session["user_id"])
            flash(f"Ranked #{lo + 1} in {pending['bucket']}!")
            return redirect(url_for("movie", movie_id=pending["tmdb_id"]))

        # 3. Otherwise, save the new range and ask again
        pending["lo"] = lo
        pending["hi"] = hi
        db.save_pending(session["user_id"], pending)
        return redirect(url_for("rank"))

    # Nothing left to compare with (the bucket emptied since): save it here
    if not others or lo == hi:
        pending["position"] = lo
        db.add_log_entry(session["user_id"], pending)
        db.remove_from_watchlist(session["user_id"], pending["tmdb_id"])
        db.clear_pending(session["user_id"])
        flash(f"Ranked #{lo + 1} in {pending['bucket']}!")
        return redirect(url_for("movie", movie_id=pending["tmdb_id"]))

    return render_template("rank.html", pending=pending, other=others[mid])

@app.route("/log/delete/<int:entry_id>", methods=["POST"])
@login_required
def delete_from_log(entry_id):
    """
    Delete one entry, but ONLY if it belongs to the logged-in user.
    (Otherwise anyone could delete anyone's movies by guessing numbers!)
    Then go back to the page the button was on (the log page or a movie page).
    """
    db.delete_log_entry(session["user_id"], entry_id)
    flash("Removed from your log.")
    return redirect(back_or(url_for("my_log")))

def review_problem(review):
    """
    Return a message if this review can't be saved right now, or None if it's fine.
    Empty reviews are always fine (they just mean "no review").
    """
    review = db.clean_review(review) or ""   # measured the way it'll be saved
    if not review:
        return None
    if len(review) > db.REVIEW_MAX:
        return f"Reviews can be up to {db.REVIEW_MAX:,} characters. Yours is {len(review):,}."
    if not db.rate_limit_ok(actor_for_limits(), "review"):
        return SLOW_DOWN_MESSAGE
    return None


@app.route("/log/<int:entry_id>/review", methods=["POST"])
@login_required
def save_review(entry_id):
    """Write, edit or remove (empty box) the shared review on one of your log entries."""
    entry = db.get_entry_by_id(entry_id)
    if entry is None or entry["user_id"] != session["user_id"]:
        abort(404)
    review = request.form.get("review", "")
    problem = review_problem(review)
    if problem:
        flash(problem)
    else:
        db.save_review(session["user_id"], entry_id, review, "has_spoilers" in request.form)
        flash("Review saved." if review.strip() else "Review removed.")
    return redirect(url_for("movie", movie_id=entry["tmdb_id"]))


@app.route("/watchlist/add/<int:movie_id>", methods=["POST"])
@login_required
def add_watchlist(movie_id):
    details = get_details(movie_id)
    db.add_to_watchlist(session["user_id"], details)
    flash("Added to your watchlist!")
    # Go back to the page the button was on (the movie page or the home page)
    return redirect(back_or(url_for("movie", movie_id=movie_id)))

@app.route("/watchlist/remove/<int:movie_id>", methods=["POST"])
@login_required
def remove_watchlist(movie_id):
    db.remove_from_watchlist(session["user_id"], movie_id)
    flash("Removed from your watchlist.")
    return redirect(request.referrer or url_for("watchlist"))

@app.route("/watchlist")
@login_required
def watchlist():
    movies = db.get_watchlist(session["user_id"])
    return render_template("watchlist.html", movies=movies)

# =============================================================================
# PART 19: Stats, discover, recommendations
# =============================================================================

def get_stats(movies):
    """
    Returns dictionary of stats about user's log, or None if it's empty.
    """
    if not movies:
        return None

    total = len(movies)
    avg_rank = round(sum(m["rating"] for m in movies) / total, 2)

    rated = [m["my_rating"] for m in movies if m.get("my_rating")]
    avg_mine = round(sum(rated) / len(rated), 2) if rated else None

    hours = round(sum(m["runtime"] or 0 for m in movies) / 60, 1)

    genre_counts = {}
    for m in movies:
        if m["bucket"] == "loved":
            for g in m["genres"]:
                genre_counts[g] = genre_counts.get(g, 0) + 1
    favorite_genre = max(genre_counts, key=genre_counts.get) if genre_counts else "—"

    return {
        "total": total,
        "avg_rank": avg_rank,
        "avg_mine": avg_mine,
        "hours": hours,
        "favorite_genre": favorite_genre,
        "top5": movies[:5],
    }

@app.route("/stats")
@login_required
def stats():
    """
    Calculate the same stats as your terminal version (total, average rating,
    top rated), plus anything else you like (favorite genre? total hours watched?),
    and show them in templates/stats.html.

    Tip: write a helper that RETURNS the numbers instead of printing them,
    so the template can display them.
    """
    movies = db.get_log(session["user_id"])
    return render_template("stats.html", stats=get_stats(movies))


@app.route("/discover")
def discover_page():
    """
    A filter form (genre dropdown, max runtime, min year, actor, theme)
    and its results, all on one page (templates/discover.html).

    The form uses GET, so the filters arrive in request.args.
    If no filters were submitted yet, just show the empty form.
    Turn names into IDs with get_genre_list, find_person, and find_keyword,
    then call discover(...).
    """
    genres = get_genre()
    if not request.args:
        return render_template("discover.html", genres=genres, results=None)

    genre_name = request.args.get("genre", "")
    genre_id = genres.get(genre_name) if genre_name else None

    max_runtime = request.args.get("max_runtime", "")
    max_runtime = int(max_runtime) if max_runtime else None

    min_year = request.args.get("min_year", "")
    min_year = int(min_year) if min_year else None

    actor = request.args.get("actor", "").strip()
    person_id = find_person(actor) if actor else None

    theme = request.args.get("theme", "").strip()
    keyword_id = find_keyword(theme) if theme else None

    results = discover(genre_id=genre_id, max_runtime=max_runtime, min_year=min_year,
                       person_id=person_id, keyword_id=keyword_id)
    return render_template("discover.html", genres=genres, results=results)


@app.route("/recommend")
@login_required
def recommend_page():
    """
    Personalized recommendations for the logged-in user.

    Steps:
      1. movies = db.get_log(session["user_id"]). These are the same kind of
         dictionaries as your terminal version, so build_profile works unchanged.
      2. Gather candidates and score them the way your Part 9 code does.
      3. render_template("recommend.html", recs=...) where each rec includes
         its title, poster, score, and reasons.

    Note: your terminal recommend() PRINTS. Refactor the logic into a function
    that RETURNS the list, and use it both here and in the terminal version.
    If the user has fewer than ~5 movies logged, show a friendly
    "Log a few more movies first" message instead.
    """
    movies = db.get_log(session["user_id"])
    if len(movies) < 5:
        return render_template("recommend.html", recs=None, need=5 - len(movies))
    recs = get_recommendations_for(movies, 12)
    return render_template("recommend.html", recs=recs, need=0)


# =============================================================================
# PHASE B: Profiles
# =============================================================================

def visible_user_or_404(username):
    """
    Find a user by name, or stop with the "not found" page if they don't exist
    OR the viewer isn't allowed to see them (a block). Both look exactly the
    same, so a blocked person can't tell they were blocked.
    """
    owner = db.get_user_by_username(username)  # capitals don't matter
    if owner is None or not db.can_view(session.get("user_id"), owner["id"], "profile"):
        abort(404)
    return owner


def public_movie(movie, show_rating):
    """
    A copy of a log entry with ONLY the parts that may be shown to others.
    Notes are never copied, so they can't leak onto a profile page by mistake.
    The 1-10 rating is only copied when the owner shares ratings.
    """
    shown = {key: movie[key] for key in
             ["tmdb_id", "title", "year", "poster_path", "bucket", "position", "rating",
              "genres", "date_watched", "created_at"]}
    if show_rating:
        shown["my_rating"] = movie["my_rating"]
    return shown


DIARY_SORTS = {"recent": "Recently watched", "rating": "Highest rated", "title": "Title A-Z"}
DIARY_MIN_RATINGS = {"9": "9 and up", "8": "8 and up", "7": "7 and up",
                     "5": "5 and up", "under5": "Below 5"}


def filter_diary(movies, args, ratings_shown):
    """
    The Diary tab: filter and sort a profile's log from the form's choices
    (args = request.args, e.g. ?bucket=loved&genre=Comedy&min_rating=8&sort=rating).
    Anything not on our own lists is ignored. Rating filters and sorting only
    work when the owner shares ratings, so they can't be used to guess them.

    Returns a dict with the movies plus what the form needs to show.
    """
    # "or []": an old row with no genres saved can't crash the page
    genres = sorted({g for m in movies for g in (m["genres"] or [])})
    choice = {
        "bucket": args.get("bucket") if args.get("bucket") in db.BUCKET_ORDER else "",
        "genre": args.get("genre") if args.get("genre") in genres else "",
        "min_rating": args.get("min_rating") if ratings_shown and args.get("min_rating") in DIARY_MIN_RATINGS else "",
        "sort": args.get("sort") if args.get("sort") in DIARY_SORTS else "recent",
    }
    if choice["sort"] == "rating" and not ratings_shown:
        choice["sort"] = "recent"

    shown = movies
    if choice["bucket"]:
        shown = [m for m in shown if m["bucket"] == choice["bucket"]]
    if choice["genre"]:
        shown = [m for m in shown if choice["genre"] in (m["genres"] or [])]
    if choice["min_rating"] == "under5":
        shown = [m for m in shown if m.get("my_rating") is not None and m["my_rating"] < 5]
    elif choice["min_rating"]:
        low = float(choice["min_rating"])
        shown = [m for m in shown if m.get("my_rating") is not None and m["my_rating"] >= low]

    if choice["sort"] == "title":
        shown = sorted(shown, key=lambda m: m["title"].lower())
    elif choice["sort"] == "rating":
        # Unrated movies go last (-1 sorts below every real rating)
        shown = sorted(shown, key=lambda m: m.get("my_rating") if m.get("my_rating") is not None else -1,
                       reverse=True)
    else:
        # Newest first: the date watched, or when it was logged if no date was given
        shown = sorted(shown, key=lambda m: m["date_watched"] or m["created_at"] or "", reverse=True)

    return {"movies": shown, "total": len(movies), "genres": genres, "choice": choice,
            "filtered": any(choice[k] for k in ("bucket", "genre", "min_rating"))}


@app.route("/u/<username>")
def profile(username):
    """
    A user's profile. Every "may they see this?" question goes to db.can_view(),
    and only the allowed parts are passed to the template.
    """
    owner = visible_user_or_404(username)
    viewer_id = session.get("user_id")         # None if logged out

    # /u/ALICE -> /u/alice: always show the name with its real capitals
    if username != owner["username"]:
        return redirect(url_for("profile", username=owner["username"]))

    allowed = {what: db.can_view(viewer_id, owner["id"], what)
               for what in ["posts", "log", "ratings", "watchlist"]}

    # The tabs this viewer may open, in order (Posts first, like Instagram).
    # "diary" shows the whole log.
    tabs = [tab for tab, what in [("posts", "posts"), ("ratings", "ratings"),
                                  ("watchlist", "watchlist"), ("diary", "log")] if allowed[what]]
    tab = request.args.get("tab", tabs[0] if tabs else None)
    if tab not in tabs:
        tab = tabs[0] if tabs else None

    movies = []
    diary = None
    user_posts = []
    if tab == "posts":
        # Your own grid also shows posts an admin hid (marked), so you can delete them
        user_posts = db.get_user_posts(owner["id"], include_hidden=(viewer_id == owner["id"]))
    elif tab == "ratings":
        # (This tab only exists when the owner shares ratings, so sorting by
        # them gives nothing away.)
        movies = [public_movie(m, True) for m in db.get_log(owner["id"])]
        # Ranked purely by their own 1-10 rating, highest first, whatever
        # the bucket (you can love a "terrible" movie). Ties keep the
        # bucket order from get_log, because sorted() keeps equal items in
        # order. Movies with no rating go at the end, without a number.
        rated = sorted((m for m in movies if m.get("my_rating") is not None),
                       key=lambda m: m["my_rating"], reverse=True)
        unrated = [m for m in movies if m.get("my_rating") is None]
        movies = rated + unrated
        for place, m in enumerate(rated, start=1):
            m["place"] = place
        # The page shows 5 at first, then "Show more" adds 10 at a time
        # (static/js/show_more.js)
    elif tab == "diary":
        log = [public_movie(m, allowed["ratings"]) for m in db.get_log(owner["id"])]
        diary = filter_diary(log, request.args, allowed["ratings"])
        movies = diary["movies"]
    elif tab == "watchlist":
        movies = db.get_watchlist(owner["id"])

    is_me = viewer_id == owner["id"]

    # Match score: db.can_see_match checks both people's privacy, blocks and
    # their "friends only" choices. Worked out live, so it follows re-ranking.
    match = None
    if db.can_see_match(viewer_id, owner["id"]):
        match = db.match_score(viewer_id, owner["id"])
        # These are the owner's copies of the movies: strip notes like everywhere else
        match["both"] = {bucket: [public_movie(m, False) for m in movies]
                         for bucket, movies in match["both"].items()}
        for d in match["different"]:
            d["movie"] = public_movie(d["movie"], False)

    return render_template(
        "profile.html",
        owner=owner,
        is_me=is_me,
        # Following: "accepted", "pending" (requested) or None, from the viewer's side
        follow_state=db.follow_status(viewer_id, owner["id"]) if viewer_id and not is_me else None,
        is_friend=bool(viewer_id) and not is_me and db.are_friends(viewer_id, owner["id"]),
        can_see_follows=db.can_view(viewer_id, owner["id"], "follows"),
        follower_count=db.count_followers(owner["id"]),
        following_count=db.count_following(owner["id"]),
        movie_count=db.count_log(owner["id"]),
        match=match,
        # The bio: shown by the account's privacy; a hidden bio only to its owner
        show_bio=bool(owner["bio"]) and (is_me or (not owner["bio_hidden_at"]
                                                    and db.can_view(viewer_id, owner["id"], "bio"))),
        diary=diary,
        user_posts=user_posts,
        tabs=tabs,
        tab=tab,
        movies=movies,
        BUCKET_NAMES={"loved": "Loved", "fine": "Fine", "disliked": "Didn't like"},
        DIARY_SORTS=DIARY_SORTS,
        DIARY_MIN_RATINGS=DIARY_MIN_RATINGS,
        ratings_shown=allowed["ratings"],
    )


# =============================================================================
# PHASE C: Following, requests and blocking
# =============================================================================

@app.route("/u/<username>/follow", methods=["POST"])
@login_required
def follow_user(username):
    """Follow (public account) or send a follow request (private account)."""
    owner = visible_user_or_404(username)
    if not db.rate_limit_ok(actor_for_limits(), "follow"):
        flash(SLOW_DOWN_MESSAGE)
        return redirect(back_or(url_for("profile", username=owner["username"])))
    status = db.follow(session["user_id"], owner["id"])
    if status == "pending":
        flash(f"Follow request sent to {owner['username']}.")
    return redirect(back_or(url_for("profile", username=owner["username"])))


# =============================================================================
# PHASE E: Feed, posts and likes
# =============================================================================
BUCKET_NAMES = {"loved": "Loved", "fine": "Fine", "disliked": "Didn't like"}


@app.route("/feed")
@login_required
def feed():
    """Your posts + posts from people you follow, newest first, 20 at a time."""
    page = request.args.get("page", 1, type=int)   # type=int: "abc" becomes 1
    page = max(1, page)
    posts, has_more = db.get_feed(session["user_id"], page)
    return render_template("feed.html", posts=posts, page=page, has_more=has_more,
                           BUCKET_NAMES=BUCKET_NAMES)


def visible_post_or_404(post_id):
    """A post the viewer may see, or the "not found" page (same rule as profiles)."""
    post = db.get_post(session.get("user_id"), post_id)
    if post is None:
        abort(404)
    return post


@app.route("/post/<int:post_id>")
def post_page(post_id):
    """One post. Its owner also sees who liked it (like counts are private)."""
    viewer_id = session.get("user_id")
    post = db.get_post(viewer_id, post_id)
    if post is None:
        # A post an admin hid: only its author may open it (to delete it).
        # No likes or comments are shown or allowed; everyone else gets 404.
        post = db.get_hidden_post_for_author(viewer_id, post_id)
        if post is None:
            abort(404)
        return render_template("post.html", post=post, hidden=True, likers=None, comments=[],
                               COMMENT_MAX=db.COMMENT_MAX, BUCKET_NAMES=BUCKET_NAMES)
    likers = None                       # None = not shown at all
    if viewer_id == post["user_id"]:
        # Leave out anyone the owner has a block with
        likers = [u for u in db.get_likers(post_id)
                  if not db.is_blocked_between(viewer_id, u["id"])]
    return render_template("post.html", post=post, likers=likers, comments=visible_comments(post_id),
                           COMMENT_MAX=db.COMMENT_MAX, BUCKET_NAMES=BUCKET_NAMES)


def visible_comments(post_id):
    """A post's comments, minus anyone the viewer has a block with."""
    viewer_id = session.get("user_id")
    return [c for c in db.get_comments(post_id)
            if viewer_id is None or not db.is_blocked_between(viewer_id, c["user_id"])]


def comments_panel(post, message=None, draft="", status=200, new_id=None):
    """
    Just the comments + the comment box (no page around it), for the
    comments panel that opens over the page (static/js/comments.js).
    """
    html = render_template("_comments.html", post=post, comments=visible_comments(post["id"]),
                           COMMENT_MAX=db.COMMENT_MAX, message=message, draft=draft, new_id=new_id)
    # The marker tells comments.js "this really is the panel" (not, say, a
    # login page it was redirected to), so it never shows a whole page inside
    return html, status, PANEL_HEADER


PANEL_HEADER = {"X-Mochi-Panel": "1"}


def wants_panel():
    """True when comments.js asked (it sends X-Requested-With: fetch)."""
    return request.headers.get("X-Requested-With") == "fetch"


@app.route("/post/<int:post_id>/comments")
def post_comments(post_id):
    """The comments panel for one post (what comments.js shows)."""
    return comments_panel(visible_post_or_404(post_id))


@app.route("/u/<username>/posts")
def user_posts(username):
    """
    Scroll through all of someone's posts, like Instagram. The profile grid
    links here with #post-12, so the page opens at the tile you tapped.
    """
    owner = visible_user_or_404(username)
    if not db.can_view(session.get("user_id"), owner["id"], "posts"):
        abort(404)
    if username != owner["username"]:
        return redirect(url_for("user_posts", username=owner["username"]))
    return render_template("user_posts.html", owner=owner,
                           posts=db.get_posts_by(session.get("user_id"), owner["id"]),
                           BUCKET_NAMES=BUCKET_NAMES)


@app.route("/post/new", methods=["GET", "POST"])
@login_required
def new_post():
    """
    Make a post: a movie (required), a caption, and (next step) photos.
    GET without a movie:  search for the movie to post about (?q=...)
    GET ?movie_id=123:    the post form for that movie
    POST:                 save it, then show the new post
    """
    movie_id = request.values.get("movie_id", type=int)   # from the link or the form
    if movie_id is None:
        q = request.args.get("q", "").strip()
        results = search_movie(q) if q else []
        return render_template("new_post.html", movie=None, q=q, results=results,
                               CAPTION_MAX=db.CAPTION_MAX, PHOTOS_MAX=db.POST_PHOTOS_MAX)

    # The movie's title/poster come from TMDB, never from the form (so a
    # post can't pretend to be about a movie it isn't)
    try:
        details = get_details(movie_id)
    except requests.HTTPError:
        abort(404)
    movie = {"tmdb_id": movie_id, "title": details["title"], "year": details.get("year"),
             "poster_path": details.get("poster_path")}

    if request.method == "POST":
        caption = db.clean_caption(request.form.get("caption"))
        # The chosen photos (a file input with no file chosen sends one empty
        # entry, so skip those). Read at most 1 byte over the limit each.
        uploads = [f.read(photos.MAX_BYTES + 1) for f in request.files.getlist("photos")
                   if f and f.filename]
        problem = None
        if caption is not None and len(caption) > db.CAPTION_MAX:
            problem = f"Captions can be up to {db.CAPTION_MAX} characters."
        elif len(uploads) > db.POST_PHOTOS_MAX:
            problem = f"A post can have up to {db.POST_PHOTOS_MAX} photos."
        # Check the photos BEFORE counting toward the limit, so a bad photo
        # doesn't use up one of your 20 posts an hour
        checked = []
        if not problem and uploads:
            try:
                checked = photos.check_post_photos(uploads)
            except photos.PhotoError as error:
                problem = str(error)
        if not problem and not db.rate_limit_ok(actor_for_limits(), "post"):
            problem = SLOW_DOWN_MESSAGE
        names = []
        if not problem and checked:
            try:
                names = photos.save_post_images(checked)
            except photos.PhotoError as error:
                problem = str(error)
        if problem:
            if uploads:
                # Browsers can't refill a file box, so say so
                problem += " (Please choose your photos again.)"
            flash(problem)
            return render_template("new_post.html", movie=movie, caption=request.form.get("caption", ""),
                                   has_spoilers=bool(request.form.get("has_spoilers")),
                                   CAPTION_MAX=db.CAPTION_MAX, PHOTOS_MAX=db.POST_PHOTOS_MAX)
        try:
            post_id = db.create_post(session["user_id"], movie, caption,
                                     bool(request.form.get("has_spoilers")), names)
        except Exception:
            # Saving the post failed: don't leave its photo files behind
            for name in names:
                photos.delete_post_photo(name)
            raise
        flash("Posted! 🍡")
        return redirect(url_for("post_page", post_id=post_id))

    return render_template("new_post.html", movie=movie, caption="", has_spoilers=False,
                           CAPTION_MAX=db.CAPTION_MAX, PHOTOS_MAX=db.POST_PHOTOS_MAX)


@app.route("/post/<int:post_id>/delete", methods=["POST"])
@login_required
def delete_post(post_id):
    """Delete one of your own posts (and its photos)."""
    names = db.delete_post(session["user_id"], post_id)
    if names is None:
        abort(404)                       # not yours (or doesn't exist)
    for name in names:                   # the photo files aren't in the database
        photos.delete_post_photo(name)
    flash("Post deleted.")
    return redirect(url_for("feed"))


@app.route("/post/<int:post_id>/comment", methods=["POST"])
@login_required
def add_comment(post_id):
    """
    Write a comment. Anyone who can see the post can comment.
    From the comments panel (comments.js), the answer is the refreshed panel;
    from a normal form, it's the post page.
    """
    post = visible_post_or_404(post_id)
    back = url_for("post_page", post_id=post_id)
    body = db.clean_comment(request.form.get("body"))
    problem, status = None, 400
    if body is None:
        problem = "Write something first :)"
    elif len(body) > db.COMMENT_MAX:
        problem = f"Comments can be up to {db.COMMENT_MAX} characters."
    elif not db.rate_limit_ok(actor_for_limits(), "comment"):
        problem, status = SLOW_DOWN_MESSAGE, 429
    if problem:
        if wants_panel():   # keep what they typed, and say what's wrong
            return comments_panel(post, problem, request.form.get("body", ""), status)
        flash(problem)
        return redirect(back + "#comment-form")
    comment_id = db.add_comment(session["user_id"], post_id, body)
    if wants_panel():
        return comments_panel(post, new_id=comment_id)
    return redirect(back + (f"#comment-{comment_id}" if comment_id else "#comments"))


@app.route("/terms")
def terms():
    """The community rules (anyone can read them, logged in or not)."""
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    """What Mochiroll keeps and who can see it."""
    return render_template("privacy.html")


@app.route("/notifications")
@login_required
def notifications():
    """
    Your newest notifications. Opening the page marks them all as read.
    They're fetched BEFORE marking, so the page can still highlight which
    ones are new this time.
    """
    items = db.get_notifications(session["user_id"])
    db.mark_notifications_read(session["user_id"])
    return render_template("notifications.html", items=items)


@app.route("/comment/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(comment_id):
    """Delete a comment: its writer, or the owner of the post it's on."""
    comment = db.get_comment(comment_id)
    if comment is None or not db.delete_comment(session["user_id"], comment_id):
        abort(404)
    if wants_panel():
        post = db.get_post(session["user_id"], comment["post_id"])
        if post is None:
            # The comment IS deleted, but the post just vanished (hidden or
            # blocked): say so, without a "not found" page
            return ('<div class="comments-panel" data-count="0">'
                    '<p class="comments-message" role="alert">Comment deleted. '
                    "This post isn't available anymore.</p></div>"), 200, PANEL_HEADER
        return comments_panel(post, "Comment deleted.")
    flash("Comment deleted.")
    return redirect(url_for("post_page", post_id=comment["post_id"]) + "#comments")


def like_done(post_id):
    """
    What to send back after liking/unliking.
    - From likes.js (it sends the header X-Requested-With: fetch): a small
      JSON answer, so the heart changes (and pops) without reloading the page.
      The count is only included for the post's owner (counts are private).
    - From a normal form (JavaScript off): back to the same post on the page.
    """
    if request.headers.get("X-Requested-With") == "fetch":
        post = db.get_post(session["user_id"], post_id)
        if post is None:                 # it disappeared a moment ago (hidden or blocked)
            return jsonify(error="not found"), 404
        mine = post["user_id"] == session["user_id"]
        return jsonify(liked=post["liked_by_me"], like_count=post["like_count"] if mine else None)
    # #post-12 scrolls back to that post
    return redirect(back_or(url_for("post_page", post_id=post_id)) + f"#post-{post_id}")


@app.route("/post/<int:post_id>/like", methods=["POST"])
@login_required
def like_post(post_id):
    visible_post_or_404(post_id)
    if not db.rate_limit_ok(actor_for_limits(), "like"):
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify(error=SLOW_DOWN_MESSAGE), 429   # 429 = "Too Many Requests"
        flash(SLOW_DOWN_MESSAGE)
    else:
        db.like(session["user_id"], post_id)
    return like_done(post_id)


@app.route("/post/<int:post_id>/unlike", methods=["POST"])
@login_required
def unlike_post(post_id):
    visible_post_or_404(post_id)
    db.unlike(session["user_id"], post_id)
    return like_done(post_id)


@app.route("/u/<username>/unfollow", methods=["POST"])
@login_required
def unfollow_user(username):
    """Unfollow, or cancel a request that's still waiting."""
    owner = visible_user_or_404(username)
    db.unfollow(session["user_id"], owner["id"])
    return redirect(back_or(url_for("profile", username=owner["username"])))


@app.route("/u/<username>/block", methods=["POST"])
@login_required
def block_user(username):
    """Block someone. They aren't told. Afterwards you can't see each other."""
    owner = visible_user_or_404(username)
    if owner["id"] == session["user_id"]:
        abort(404)
    db.block(session["user_id"], owner["id"])
    flash(f"You blocked {owner['username']}. They won't be told. "
          "You can unblock them in Settings.")
    # Their profile is hidden from you now, so go home instead
    return redirect(url_for("index"))


@app.route("/blocked/<int:user_id>/unblock", methods=["POST"])
@login_required
def unblock_user(user_id):
    """Unblock someone from the block list in Settings."""
    db.unblock(session["user_id"], user_id)
    flash("Unblocked.")
    return redirect(url_for("settings"))


@app.route("/follow-requests")
@login_required
def follow_requests():
    """People waiting for you to approve their follow request."""
    return render_template("follow_requests.html",
                           requests=db.get_follow_requests(session["user_id"]))


@app.route("/follow-requests/<int:user_id>/approve", methods=["POST"])
@login_required
def approve_follow(user_id):
    db.approve_request(session["user_id"], user_id)
    return redirect(url_for("follow_requests"))


@app.route("/follow-requests/<int:user_id>/decline", methods=["POST"])
@login_required
def decline_follow(user_id):
    db.decline_request(session["user_id"], user_id)
    return redirect(url_for("follow_requests"))


def show_follow_list(username, showing):
    """
    Someone's followers or following list. Shown according to the account's
    privacy (can_view "follows"), and anyone the viewer has a block with is
    left out of the list.
    """
    owner = visible_user_or_404(username)
    viewer_id = session.get("user_id")
    if not db.can_view(viewer_id, owner["id"], "follows"):
        abort(404)
    people = (db.get_followers(owner["id"]) if showing == "followers"
              else db.get_following(owner["id"]))
    people = [p for p in people if db.can_view(viewer_id, p["id"], "profile")]
    return render_template("follow_list.html", owner=owner, showing=showing, people=people)


@app.route("/u/<username>/followers")
def followers_list(username):
    return show_follow_list(username, "followers")


@app.route("/u/<username>/following")
def following_list(username):
    return show_follow_list(username, "following")


# =============================================================================
# PHASE D: Reports and the admin page
# =============================================================================

def report_target(target_type, target_id):
    """
    Find the thing being reported, or None if it doesn't exist, the
    reporter can't see it (you can only report what you can see), or it's
    their own.
    Returns a dict: {"label": what to call it, "back": where to go after}.
    """
    viewer_id = session.get("user_id")
    if target_type == "user":
        user = db.get_user_by_id(target_id)
        if user and user["id"] != viewer_id and db.can_view(viewer_id, user["id"], "profile"):
            return {"label": f"{user['username']}'s profile",
                    "back": url_for("profile", username=user["username"])}
    elif target_type == "review":
        entry = db.get_entry_by_id(target_id)
        if (entry and entry["review"] and entry["user_id"] != viewer_id
                and db.can_view(viewer_id, entry["user_id"], "log")):
            return {"label": f"a review of {entry['title']}",
                    "back": url_for("movie", movie_id=entry["tmdb_id"])}
    elif target_type == "comment":
        comment = db.get_comment(target_id)
        if (comment and not comment["hidden_at"] and comment["user_id"] != viewer_id
                and db.get_post(viewer_id, comment["post_id"])
                and not db.is_blocked_between(viewer_id, comment["user_id"])):
            writer = db.get_user_by_id(comment["user_id"])
            return {"label": f"a comment by {writer['username']}",
                    "back": url_for("post_page", post_id=comment["post_id"]) + "#comments"}
    elif target_type == "post":
        post = db.get_post(viewer_id, target_id)
        if post and post["user_id"] != viewer_id:
            return {"label": f"{post['username']}'s post about {post['title']}",
                    "back": url_for("post_page", post_id=target_id)}
    return None


@app.route("/report/<target_type>/<int:target_id>", methods=["GET", "POST"])
@login_required
def report(target_type, target_id):
    """
    GET: a small form with the reasons to choose from.
    POST: save the report (one per person per item, 10 per day).
    """
    target = report_target(target_type, target_id)
    if target is None:
        abort(404)

    if request.method == "POST":
        reason = request.form.get("reason")
        if reason not in db.REPORT_REASONS:
            flash("Please pick a reason.")
            return render_template("report.html", target=target, target_type=target_type,
                                   target_id=target_id, REPORT_REASONS=db.REPORT_REASONS)
        if not db.rate_limit_ok(actor_for_limits(), "report"):
            flash(SLOW_DOWN_MESSAGE)
            return redirect(target["back"])
        if db.report(session["user_id"], target_type, target_id, reason,
                     request.form.get("details", "")):
            flash("Thanks for telling us. We'll take a look.")
        else:
            flash("You've already reported this. We'll take a look.")
        return redirect(target["back"])

    return render_template("report.html", target=target, target_type=target_type,
                           target_id=target_id, REPORT_REASONS=db.REPORT_REASONS)


def admin_required(view):
    """
    Like login_required, but only for admins. Everyone else gets the normal
    "not found" page, so the admin page doesn't even look like it exists.
    """
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not db.is_admin(session.get("user_id")):
            abort(404)
        return view(*args, **kwargs)
    return wrapper


@app.route("/admin")
@admin_required
def admin():
    """Open reports (with what they're about), banned users, and the actions."""
    db.clean_rate_events()
    reports = []
    for r in db.get_open_reports():
        item = {"report": r, "reason": db.REPORT_REASONS[r["reason"]]}
        if r["target_type"] == "user":
            item["user"] = db.get_user_by_id(r["target_id"])
        elif r["target_type"] == "review":
            item["entry"] = db.get_entry_by_id(r["target_id"])
            item["user"] = db.get_user_by_id(item["entry"]["user_id"]) if item["entry"] else None
        elif r["target_type"] == "comment":
            item["comment"] = db.get_comment(r["target_id"])
            if item["comment"]:
                item["user"] = db.get_user_by_id(item["comment"]["user_id"])
                item["post"] = db.get_post_row(item["comment"]["post_id"])
        elif r["target_type"] == "post":
            item["post"] = db.get_post_row(r["target_id"])
            item["user"] = db.get_user_by_id(item["post"]["user_id"]) if item["post"] else None
            item["photos"] = db.get_photos_for([r["target_id"]])[r["target_id"]] if item["post"] else []
        reports.append(item)
    return render_template("admin.html", reports=reports, banned=db.get_banned_users(),
                           hidden=db.get_hidden_content())


@app.route("/admin/restore/<kind>/<int:item_id>", methods=["POST"])
@admin_required
def admin_restore(kind, item_id):
    """Undo a hide: kind is "review" (a log entry id), "comment", or "bio" / "photo" (a user id)."""
    if kind == "review":
        db.unhide_review(item_id)
    elif kind == "comment":
        db.unhide_comment(item_id)
    elif kind == "post":
        db.unhide_post(item_id)
    elif kind == "bio":
        db.unhide_bio(item_id)
    elif kind == "photo":
        db.unhide_photo(item_id)
    else:
        abort(404)
    flash("Restored.")
    return redirect(url_for("admin"))


@app.route("/admin/reports/<int:report_id>/<action>", methods=["POST"])
@admin_required
def admin_report_action(report_id, action):
    """
    hide:     hide the reported review, comment or post (not deleted) and close its reports
    hide_bio: hide a reported profile's bio (not deleted) and close its reports
    hide_photo: hide a reported profile's photo (not deleted) and close its reports
    dismiss: nothing wrong; close every open report about the same item
    """
    r = db.get_report(report_id)
    if r is None or action not in ("hide", "hide_bio", "hide_photo", "dismiss"):
        abort(404)
    if action == "hide_photo":
        if r["target_type"] != "user":
            abort(404)
        db.hide_photo(r["target_id"])
        db.resolve_reports("user", r["target_id"], "hidden")
        flash("Photo hidden. Its reports are closed.")
        return redirect(url_for("admin"))
    if action == "hide_bio":
        if r["target_type"] != "user":
            abort(404)
        db.hide_bio(r["target_id"])
        db.resolve_reports("user", r["target_id"], "hidden")
        flash("Bio hidden. Its reports are closed.")
    elif action == "hide":
        # Reviews and comments can be hidden; profiles use Hide bio/photo or Ban
        if r["target_type"] == "review":
            db.hide_review(r["target_id"])
        elif r["target_type"] == "comment":
            db.hide_comment(r["target_id"])
        elif r["target_type"] == "post":
            db.hide_post(r["target_id"])
        else:
            abort(404)
        db.resolve_reports(r["target_type"], r["target_id"], "hidden")
        flash(f"{r['target_type'].capitalize()} hidden. Its reports are closed.")
    else:
        db.resolve_reports(r["target_type"], r["target_id"], "dismissed")
        flash("Report dismissed.")
    return redirect(url_for("admin"))


@app.route("/admin/users/<int:user_id>/<action>", methods=["POST"])
@admin_required
def admin_user_action(user_id, action):
    """ban: they can't log in and their content is hidden.  unban: undo it."""
    user = db.get_user_by_id(user_id)
    if user is None or action not in ("ban", "unban"):
        abort(404)
    if user_id == session["user_id"]:
        flash("You can't ban yourself.")
        return redirect(url_for("admin"))
    if action == "ban":
        db.ban_user(user_id)
        # Close reports about them AND their reviews: it's all hidden now
        db.resolve_reports_about_user(user_id, "hidden")
        flash(f"{user['username']} is banned.")
    else:
        db.unban_user(user_id)
        flash(f"{user['username']} is unbanned.")
    return redirect(url_for("admin"))


# =============================================================================
# PHASE D: Profile photos (the image work itself is in photos.py)
# =============================================================================

@app.route("/avatars/<name>")
def avatar_photo(name):
    """
    Show one uploaded photo. Checked every time: a hidden photo, a banned
    owner or a block means "not found" (admins can still see it, to review).
    """
    owner = db.get_user_by_photo(name)
    if owner is None:
        abort(404)
    viewer_id = session.get("user_id")
    # Owners and admins can always see it (owners see their own hidden photo in Settings)
    if viewer_id != owner["id"] and not db.is_admin(viewer_id):
        if owner["photo_hidden_at"] or not db.can_view(viewer_id, owner["id"], "profile"):
            abort(404)
    return send_from_directory(photos.UPLOAD_DIR, owner["photo"])


@app.route("/post-photos/<name>")
def post_photo(name):
    """
    Show one photo from a post. Checked every time, with the same rule as
    the post itself: hidden post, banned author, block or private account
    means "not found" (the author and admins can still see it).
    """
    post = db.get_post_by_photo(name)
    if post is None:
        abort(404)
    viewer_id = session.get("user_id")
    if viewer_id != post["user_id"] and not db.is_admin(viewer_id):
        if post["hidden_at"] or not db.can_view(viewer_id, post["user_id"], "posts"):
            abort(404)
    return send_from_directory(photos.POST_UPLOAD_DIR, name)


@app.route("/settings/photo", methods=["POST"])
@login_required
def upload_photo():
    """Upload a new profile photo (replaces the old one)."""
    if not db.rate_limit_ok(actor_for_limits(), "photo"):
        flash(SLOW_DOWN_MESSAGE)
        return redirect(url_for("settings"))
    upload = request.files.get("photo")
    # Read at most 1 byte more than allowed: enough to know it's too big
    data = upload.read(photos.MAX_BYTES + 1) if upload else b""
    try:
        name = photos.save_photo(data, photos.read_crop(request.form))
    except photos.PhotoError as problem:
        flash(str(problem))
        return redirect(url_for("settings"))
    old = db.set_photo(session["user_id"], name)
    photos.delete_photo(old)
    flash("New photo saved!")
    return redirect(url_for("settings"))


@app.route("/settings/photo/remove", methods=["POST"])
@login_required
def remove_photo():
    """Go back to the emoji avatar (the photo file is deleted)."""
    old = db.set_photo(session["user_id"], None)
    photos.delete_photo(old)
    flash("Photo removed. You're back to your emoji avatar.")
    return redirect(url_for("settings"))


@app.route("/privacy-notice/dismiss", methods=["POST"])
@login_required
def dismiss_privacy_notice():
    """The "Got it" button on the one-time privacy notice."""
    db.mark_privacy_notice_seen(session["user_id"])
    return redirect(back_or(url_for("index")))


# =============================================================================
# PHASE B: Settings
# =============================================================================

@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    """
    GET: show the settings page.
    POST: save the privacy switches and the avatar, then come back here.
    """
    user_id = session["user_id"]

    if request.method == "POST":
        # Bio: checked first, so a too-long bio doesn't half-save the page.
        # (Only if the form sent it, like the match choice below.)
        if "bio" in request.form:
            bio = db.clean_bio(request.form["bio"]) or ""
            if len(bio) > db.BIO_MAX:
                flash(f"Your bio can be up to {db.BIO_MAX} characters. Yours is {len(bio)}.")
                return redirect(url_for("settings"))
            db.update_bio(user_id, bio)

        # A checkbox only appears in request.form when it's ticked
        db.update_privacy(
            user_id,
            is_private="is_private" in request.form,
            show_log="show_log" in request.form,
            show_ratings="show_ratings" in request.form,
            show_watchlist="show_watchlist" in request.form,
        )

        # Only accept avatars and colors from our own lists: the form could
        # be edited by someone to send anything
        avatar = request.form.get("avatar")
        color = request.form.get("avatar_color")
        # avatar == "photo" means "keep using my uploaded photo"
        if avatar in AVATARS and color in AVATAR_COLORS:
            db.update_avatar(user_id, avatar, color)
            # Picking an emoji switches back from a photo: remove it (and its file)
            if g.user["photo"]:
                photos.delete_photo(db.set_photo(user_id, None))
        elif avatar == "photo" and color in AVATAR_COLORS:
            # Still save the colour (it's used if they switch back to an emoji later)
            db.update_avatar(user_id, g.user["avatar"], color)

        # Match card: only change it if the form actually sent the choice, so
        # an old or different form can't quietly switch "friends only" off
        match_with = request.form.get("match_with")
        if match_with in ("friends", "everyone"):
            db.update_match_setting(user_id, match_with == "friends")

        flash("Settings saved!")
        return redirect(url_for("settings"))

    user = db.get_user_by_id(user_id)
    return render_template("settings.html", user=user, BIO_MAX=db.BIO_MAX,
                           can_rename=db.can_change_username(user_id),
                           blocked=db.get_blocked(user_id))


@app.route("/settings/username", methods=["POST"])
@login_required
def change_username():
    """Change the username, following the rules (hard part 8 in ROADMAP.md)."""
    user_id = session["user_id"]
    new_name = request.form.get("username", "").strip()

    if new_name == session["username"]:
        flash("That's already your username.")
        return redirect(url_for("settings"))

    problem = username_problem(new_name)
    if problem:
        flash(problem)
        return redirect(url_for("settings"))

    # Taken by SOMEONE ELSE? (Changing only the capitals of your own name is fine)
    existing = db.get_user_by_username(new_name)
    if existing and existing["id"] != user_id:
        flash("That username is taken.")
        return redirect(url_for("settings"))

    if not db.can_change_username(user_id):
        flash("You can only change your username once every 30 days.")
        return redirect(url_for("settings"))

    try:
        db.change_username(user_id, new_name)
    except sqlite3.IntegrityError:
        # Someone grabbed it in the split second since we checked
        flash("That username is taken.")
        return redirect(url_for("settings"))

    session["username"] = new_name  # so the nav shows the new name
    flash(f"You're now {new_name}!")
    return redirect(url_for("settings"))


@app.route("/settings/delete", methods=["POST"])
@login_required
def delete_account():
    """Delete the account and everything in it, after the user types their username."""
    confirm = request.form.get("confirm", "").strip()
    if confirm.lower() != session["username"].lower():
        flash("To delete your account, type your username exactly as shown.")
        return redirect(url_for("settings"))

    photo = db.get_user_by_id(session["user_id"])["photo"]
    post_photo_names = db.get_user_post_photos(session["user_id"])   # before they're gone
    db.delete_user(session["user_id"])
    # The photo files aren't in the database, so remove them too
    photos.delete_photo(photo)
    for name in post_photo_names:
        photos.delete_post_photo(name)
    session.clear()  # log them out (clear first, then flash, so the message survives)
    flash("Your account and everything in it has been deleted. Take care!")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=not PRODUCTION)   # never debug mode on the public site

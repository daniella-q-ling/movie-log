# Mochiroll Roadmap: streaming look + social app

This plan turns Mochiroll from a personal movie log into a public website
that looks like a streaming service and works like a small social app.
It's split into five phases (A to E). Each phase ends with a working site, so
it can be built, tested and committed before the next one starts.

No code has been written yet. Each phase will still be built in small steps,
one at a time, following CLAUDE.md.

---

## Decisions from the interview

| Topic | Decision |
|---|---|
| Who uses it | **Public website**: anyone can sign up |
| What a "post" is | **Made automatically from activity.** Logging or ranking a movie creates the post. A written review is optional text attached to it. |
| One post per movie | Each user has **one post per movie**. Re-ranking updates it in place. Deleting the log entry deletes the post along with its likes and comments. |
| Default privacy | New accounts are **public**, and can switch to private |
| Private profiles | Strangers see only the **username, avatar and follower counts**, plus a "Request to follow" button |
| Following | **One-way follow.** "Friends" means you follow each other. Following a private account sends a request the owner must approve. |
| What is shared | **Separate settings** for the log, the 1-10 ratings and the watchlist. Private notes are **never** shared. |
| Reviews vs notes | **Two separate fields.** `notes` stays a private diary. A new `review` field is the shared one. |
| Match score | Based on **how closely two people's scores agree on movies they've both logged**. Hidden until they share at least 5 movies. |
| Avatars | **Built-in cute presets** (emoji in a pastel circle) to pick from. **Photo uploads added in Phase D**, once reporting and the admin page exist. |
| Comments | Anyone who can see a post can comment. The post's owner can delete any comment on it. |
| Likes | Any post can be liked |
| Feed | Posts from people I follow, plus my own, **newest first**, 20 per page |
| Notifications | A simple bell page with an unread count in the nav. No emails or push. |
| Safety tools | **Block**, **Report + admin page**, **spoiler tags** and **rate limits** |
| Account controls | **Delete my account**, **change username**, **13+ age check** at signup |
| Home hero | **A personal pick**: the first movie from "Because you loved X" (TMDB's recommendations for your #1 Loved movie, cached) that you haven't logged or saved. New users see the top trending movie instead. *(Changed in Phase A: the full For You scorer makes ~50 TMDB calls, too slow for every home page load.)* |
| TMDB speed | **Cache results in SQLite** for a few hours |
| CSRF protection | **Add Flask-WTF.** This is the one new package, and you approved it. |

---

## Hard parts to solve early

1. **Existing data is private today.** Everything already logged was written
   when the site was "just me". If old accounts become public the day social
   features launch, people's logs get published without warning.
   → Phase B migration: **existing accounts start private**. New accounts
   start public. Show a one-time notice explaining the privacy settings.
2. **The database has no migration system.** `schema.sql` uses
   `CREATE TABLE IF NOT EXISTS`, so it can add new tables but can't add
   columns to tables that already exist.
   → Phase A adds a small numbered-migration system in `db.py`. It uses SQLite's
   `PRAGMA user_version` and `ALTER TABLE`, so every later phase can change the
   database safely without wiping `movielog.db`.
3. **SQLite ignores foreign keys unless you turn them on.** Without
   `PRAGMA foreign_keys = ON`, deleting a user leaves their likes and
   comments behind as "orphans".
   → Phase A turns it on in `get_connection()`. New tables use
   `ON DELETE CASCADE`, so deleting a user or log entry also deletes their
   likes, comments and other linked rows.
4. **Privacy must be checked in exactly one place.** If every route does its
   own "can this person see this?" check, one will eventually be forgotten
   and leak a private log.
   → Phase B adds one `can_view(viewer_id, owner_id, what)` function. Every
   profile, feed, comment and match route goes through it, and so does each
   later feature. Phase C extends it to handle blocks.
5. **Scores change when you rank more movies.** A rank score comes from
   `bucket` + `position`, so adding one movie shifts the scores of others.
   → Posts and the match score **work out the score live** with
   `score_for()` instead of storing it.
6. **Logout is a link today** (`GET /logout`). That breaks the "data-changing
   routes use POST" rule, and any website could log you out.
   → Phase A changes it to a POST form.
7. **CSRF attacks.** Once the site is public, another website could secretly
   submit "follow", "like" or "delete" forms using a visitor's login.
   → Phase A adds Flask-WTF's CSRF token to every POST form.
8. **Usernames appear in URLs** (`/u/<username>`). Changing a username breaks
   old links, and someone could grab a name like `admin` or `login`.
   → Profile links still use the username, but everything in the database
   points to `user_id`. The plan reserves certain names, allows a username
   change only once every 30 days, and makes usernames case-insensitive and
   unique.
9. **Blocking has to cover everything.** When someone is blocked, follows in
   both directions are removed. The blocked person can't see the profile,
   posts, comments or match score, can't follow, like or comment, and doesn't
   show up in search. The block is silent: they aren't told.
10. **Side-scrolling rows vs Lenis smooth scroll.** Horizontal rows need native
    sideways scrolling with touch, trackpad and keyboard, and must work on
    phones. Lenis uses `allowNestedScroll: true`, so sideways swipes scroll the
    row and up/down still scrolls the page with the mouse over a row.
    (`data-lenis-prevent` was tried first, but it blocks up/down scrolling over
    the rows.) Arrow buttons are added for mouse users.
11. **Reports need an admin, without an admin signup page.** An `is_admin`
    flag is set from the terminal (`python movie_log.py` or a small script).
    It's never settable through the website.
12. **Running SQLite on a public site.** SQLite is fine for a small site. Before
    launch, Phase E adds a checklist: debug mode off, secret key from an env
    var, backups of `movielog.db` **and the `uploads/` folder**, and an HTTPS host.
    - (From the Phase D review) Behind a host's proxy, `request.remote_addr`
      is the proxy's address, so every signup would share one rate limit.
      Add Werkzeug's `ProxyFix` set up for that host.

---

## Phase A: Foundations + streaming look

**Goal:** the site looks like a streaming service, and the groundwork for
going public is in place.

### Features
- **Streaming-style top nav**:
  - The logo on the left. Links: Home, Discover, My Log, Watchlist, For You.
  - A search box in the nav.
  - On the right, a profile menu with Stats, Settings and Log out. Log out
    becomes a POST form.
  - The nav stays pinned to the top with a soft cream background. It turns
    into a compact menu at phone width.
- **Home page for logged-in users**:
  - A **hero banner** showing the personal pick: a big TMDB backdrop image,
    the title, a short overview, and "More info" + "Watchlist" buttons. New
    users see the top trending movie instead.
  - **Side-scrolling rows**: Trending this week, Popular, Top rated,
    "Because you loved X" (from the recommender), and "On your watchlist".
  - Gentle GSAP fade-in for the rows and a soft lift when hovering a poster.
    All of it turns off for reduced motion.
- **Welcome page for logged-out visitors** *(changed during Phase A to a
  Netflix-style page)*:
  - One centered panel that fits a single screen (no scrolling, no nav bar):
    the pitch ("Log, rank and share the movies you love"), three short steps,
    and Sign up + Log in buttons.
  - Behind it, a tilted wall of trending posters drifting slowly sideways.
  - A pixel intro on every visit (based on Osmo's "Pixelated Image Reveal"):
    pink pixels sweep over a logo splash to reveal the page. Skipped for
    reduced motion.
- **Groundwork**:
  - The migration system.
  - Foreign keys turned on.
  - Flask-WTF CSRF on every form.
  - The TMDB cache.

### New TMDB functions (`tmdb.py`)
- `get_trending()`, `get_popular()`, `get_top_rated()`. Each uses timeout=10 +
  raise_for_status and returns `backdrop_path` as well as `poster_path`.
- Each is wrapped by the cache: look in `tmdb_cache` first, and call TMDB only
  if the saved copy is older than 6 hours.

### Database changes
```sql
-- Migration 1: TMDB cache
CREATE TABLE tmdb_cache (
    cache_key   TEXT PRIMARY KEY,      -- e.g. "trending:week"
    data_json   TEXT NOT NULL,         -- the saved TMDB results as JSON text
    fetched_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```
Plus, outside the SQL:
- `PRAGMA foreign_keys = ON` in `get_connection()`.
- `PRAGMA user_version` to track which migrations have run.

### New/changed files
- `templates/base.html`: the new nav.
- `templates/home.html`: the logged-in home page.
- `templates/welcome.html`: the welcome page.
- `static/js/animations.js`: the row and hero animations.
- `static/style.css`: styles for the rows and hero.
- `db.py`: the migration system and cache functions.
- `tmdb.py`: the new list functions.
- `app.py`: `/` shows the home page or the welcome page; logout becomes POST.
- `requirements.txt`: adds `flask-wtf`.

### Done when
- [x] The home page and welcome page work, including at phone width.
- [x] The rows scroll sideways with touch, trackpad and keyboard.
- [x] Reloading the home page doesn't call TMDB again.
- [x] Every form has a CSRF token.
- [x] `test_db.py` passes, with new tests for migrations and the cache.

---

## Phase B: Profiles, privacy and account controls

**Goal:** each user has a public profile page, and privacy works correctly
**before** anyone can follow anyone.

### Features
- **Profile page** `/u/<username>`:
  - The avatar, username and join date.
  - Counts for movies logged, followers and following.
  - Tabs for Ratings, Watchlist and Diary. Each tab shows only if the
    owner's privacy allows it.
    - **Ratings**: every movie ranked by its 1-10 rating (not by bucket: you
      can love a "terrible" movie), with #place, the exact rating and a pink
      outline icon (heart / neutral face / thumbs down). Shows 5, then
      "Show more" adds 10 at a time. Unrated movies go last.
    - **Diary**: every logged movie as cards in a binder, with filters for
      feeling, genre, rating (only if ratings are shared) and a sort order.
    - (Decision: the old Rankings tab was removed.)
  - A private profile shows only the name, avatar and counts.
- **Avatar picker**: 12 cute preset avatars (pastel animals and snacks, shown
  as emoji in a colored circle; the database stores a name like "mochi", so
  they can become image files later), plus a choice of background color.
- **Settings page** `/settings`:
  - Private account on/off.
  - Show my log / ratings / watchlist (three separate switches).
  - Avatar picker.
  - Change username.
  - Delete account.
- **Age check**: signup asks the user to confirm they're 13 or older
  (required checkbox), and the date of that confirmation is saved.
- **Delete account**:
  - The user must type their username to confirm.
  - Deleting removes the user and everything that belongs to them, using
    `ON DELETE CASCADE`.
  - The user is logged out afterwards.
- **Change username**: the rules from hard part 8 apply.
- **`can_view()` privacy function** in one place, with tests.
- **One-time privacy notice** for existing users.

### Database changes
```sql
-- Migration 2: profile + privacy columns on users
ALTER TABLE users ADD COLUMN avatar           TEXT    NOT NULL DEFAULT 'mochi';
ALTER TABLE users ADD COLUMN avatar_color     TEXT    NOT NULL DEFAULT '#f6c6d3';
ALTER TABLE users ADD COLUMN is_private       INTEGER NOT NULL DEFAULT 0;  -- 0 = public
ALTER TABLE users ADD COLUMN show_log         INTEGER NOT NULL DEFAULT 1;
ALTER TABLE users ADD COLUMN show_ratings     INTEGER NOT NULL DEFAULT 1;
ALTER TABLE users ADD COLUMN show_watchlist   INTEGER NOT NULL DEFAULT 1;
ALTER TABLE users ADD COLUMN created_at       TEXT;
ALTER TABLE users ADD COLUMN age_confirmed_at TEXT;
ALTER TABLE users ADD COLUMN username_changed_at TEXT;
ALTER TABLE users ADD COLUMN seen_privacy_notice INTEGER NOT NULL DEFAULT 0;

-- Existing accounts start PRIVATE (hard part 1)
UPDATE users SET is_private = 1;
-- Real join dates of existing accounts are unknown, so they get the migration date
UPDATE users SET created_at = CURRENT_TIMESTAMP;

-- Usernames unique regardless of capital letters
CREATE UNIQUE INDEX idx_users_username_nocase ON users(username COLLATE NOCASE);

-- Timestamps on log entries (needed for profiles now, the feed later)
ALTER TABLE log_entries ADD COLUMN created_at TEXT;
ALTER TABLE log_entries ADD COLUMN updated_at TEXT;
-- NULLIF: an empty date_watched ('') also falls back to now
UPDATE log_entries SET created_at = COALESCE(NULLIF(date_watched, ''), CURRENT_TIMESTAMP),
                       updated_at = COALESCE(NULLIF(date_watched, ''), CURRENT_TIMESTAMP);
```
Note: SQLite's `ALTER TABLE` can't add `ON DELETE CASCADE` to tables that
already exist. Deleting an account therefore deletes from `log_entries` and
`watchlist` by hand inside one transaction. All new tables use CASCADE.

### Done when
- [x] Logged out, logged in as a stranger, and logged in as the owner each see
      exactly what the privacy settings allow (each case has a test).
- [x] Private notes never appear on any page except the owner's own.
- [x] Deleting an account leaves no rows behind (tested).
- [x] The profile and settings pages work at phone width.

---

## Phase C: Following, blocking and match score

**Goal:** people can find each other, follow each other, and see how similar
their tastes are.

### Features
- **Follow / Unfollow** buttons on profiles (POST forms):
  - Following a public account works straight away.
  - Following a private account sends a **request**, and the button shows
    "Requested".
  - Requests appear on `/follow-requests`, where the owner can Approve or
    Decline.
- **Followers / Following lists** on each profile, shown according to the
  profile's privacy.
- **"Friends" badge** when two people follow each other.
- **User search**: find people by username. Blocked users never appear in it.
  Private users do appear, but only their name and avatar.
- **Block**:
  - A Block button sits next to Follow on the profile (a menu with only
    one option was just an extra click).
  - Blocking removes follows in both directions and any pending requests.
  - It hides each person from the other everywhere (hard part 9).
  - The block list is in Settings, with an Unblock option.
- **Match score**:
  - Shown on a profile as "87% match" with a cute meter. A **More info**
    button opens the details: movies you both loved, both thought were fine,
    both didn't like, and the ones you disagreed on (biggest gap first).
  - How it's worked out:
    - For each movie both people logged, take each person's live
      `score_for()` score (0-10).
    - Agreement for that movie = `1 - |a - b| / 10`.
    - Match = the average agreement × 100, rounded.
    - It only shows if they share **5 or more movies**. Otherwise it says
      "Log more movies together to see your match".
  - It needs both people's rankings to be visible to each other (through
    `can_view`), and it is never shown across a block.
  - **Decision:** it shows on any profile where both people can see each
    other's rankings, not only friends. A Settings choice ("Anyone who can
    see my rankings" / "Friends only") lets each person limit it; if either
    picks friends only, it shows just between mutual followers.
    (Migration 4: `users.match_friends_only`, default 0.)

### Database changes
```sql
-- Migration 3: follows + blocks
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
```

### Done when
- [x] Follow, request, approve, decline, unfollow and block each have tests.
- [x] A blocked user can't reach the blocker's profile, even by typing the URL.
- [x] The match score is tested with known example numbers, and it's hidden
      below 5 shared movies.

---

## Phase D: Safety tools + reviews

**Goal:** every safety tool exists **before** users can write things that
others read (reviews and comments). Reviews arrive here, together with
spoiler tags.

### Features
- **Reviews**:
  - A new "Review (shared)" box on the movie page, next to the private
    "Notes (only you)" box.
  - Clear labels so nobody publishes something by accident.
  - A limit of 2,000 characters.
- **Spoiler tag**:
  - A "Contains spoilers" checkbox on reviews.
  - Spoiler reviews are blurred until clicked. The click-to-reveal works
    without animation when reduced motion is on.
- **Short bio** on profiles (160 characters). It's added in this phase
  because it's user-written text, so it needs the report button.
- **Profile photo upload** (optional; the emoji presets stay the default):
  - Accepts JPEG, PNG, WebP and GIF, up to 5 MB.
  - Uses **Pillow** (new package, approved) to check it's a real image and
    re-save it as a 256×256 square. Re-saving also strips hidden photo data
    (EXIF), including GPS location.
  - Photos can be reported like other profile content, and an admin can hide them.
  - Saved in an uploads folder that's included in the backups (Phase E checklist).
  - **Built:** the image work is in `photos.py`. Photos are saved as WebP
    with a random name in `uploads/avatars/` (git-ignored, like the
    database) and served by `/avatars/<name>`, which says "not found" for a
    hidden photo, a banned owner or a block (admins can still see them).
    Pictures over 40 million pixels are refused (decompression bombs).
    10 uploads per hour. Migration 8 adds `photo` and `photo_hidden_at`.
- **Report button** on reviews, comments (from Phase E) and profiles:
  - The reasons to pick from are spam, harassment, hateful content, spoilers
    not tagged, and other.
  - One open report per person per item.
- **Admin page** `/admin` (only for users with `is_admin`):
  - Lists open reports.
  - Actions: **hide** the content (hidden, not deleted, so it can be
    restored), dismiss the report, or **ban** the user.
  - A banned user can't log in, and their content is hidden.
- **Rate limits**, stored in SQLite, with no new package. For example:
  - 5 signups per IP per hour.
  - 10 comments per minute.
  - 30 follows per hour.
  - 60 likes per minute.
  - 10 reports per day.

  Going over a limit shows a friendly "Slow down a little" message.
- **Making `is_admin` an admin**: a terminal command to set it.

### Database changes
```sql
-- Migration 5: reviews, bios, safety (4 went to the match setting in Phase C)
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
```
Old `rate_events` rows (older than a day) are cleaned up now and then.

**Decisions from the Phase D review:**
- Migration 9 adds `review_holds`: if an admin hid a review, deleting the
  movie and logging it again starts the review hidden too, until an admin
  restores it.
- Known gap (accepted for now): deleting a movie whose review was reported
  but **not yet hidden** also removes those reports. The review is gone at
  that point, so there's nothing left to moderate.
- The movie being ranked and its question range both wait in `pending_logs`
  (not the cookie), so logging out mid-ranking can't break `/rank`.

### Done when
- [x] Hidden reviews and banned users disappear everywhere except the admin page.
- [x] A non-admin gets a 404 on `/admin`.
- [x] Each rate limit is tested. (Database tests cover every limit; page
      tests check the comment and like routes answer 429 when it's reached.)
- [x] A review with spoilers is blurred on every page where reviews appear.

---

## Phase E: Feed, likes, comments, notifications + launch

**Goal:** the social part comes alive, and the site is ready to go public.

### What a post is
**Changed in December 2026:** posts are **their own thing**, like Instagram,
not log entries. (At first a post *was* a log entry, one per movie. The user
wanted people to make posts on purpose, with a caption and their own photos.)
- **+ New post**: pick a movie (required), write a caption (optional, up to
  1,000 characters, with a "Contains spoilers" box), add **up to 4 photos**
  (e.g. at the cinema). Post as often as you like: rewatches, trips, etc.
- Logging and ranking stay exactly as they are, separate from posts.
- **The feed shows only posts**, not logging.
- Who can see a post: like the profile's privacy (`can_view(..., "posts")`):
  public account = everyone; private = approved followers. Blocks and bans
  hide them. There's no extra switch.
- A post shows:
  - the author's avatar, username and time
  - the movie's poster and title (links to the movie page)
  - the author's bucket and rank score for that movie, if they've logged it
    and the viewer may see their log; their 1-10 rating if they share ratings
  - the photos (a grid: 1 big, 2 side by side, 3, or 2×2)
  - the caption (blurred if it has spoilers)
  - the heart and the speech bubble (their counts only for the author)
- The author can delete a post (its photos are deleted too). Posts can be
  reported; an admin can hide a whole post (with its photos) and restore it.
- Photos: re-saved by Pillow like profile photos (location data removed),
  but **not** cropped square: shrunk to fit 1080×1080, kept as WebP.
  Saved in `uploads/posts/` (backed up with `uploads/`).
- Migration 11 adds `posts` and `post_photos`, and rebuilds `likes`,
  `comments` and `notifications` to point at posts. (They were empty on the
  real database when this changed, so nothing was lost.)

**Order of work:** (1) posts without photos: database, New post page,
feed, post page, delete, report/hide; (2) photos; (3) a **Posts** grid on
profiles: the first tab, 3 square tiles per row (first photo, or the movie
poster with its title), newest first, 12 then "Show more". Same privacy as
posts; (4) Instagram-style browsing and comments (below).

**Browsing and comments, like Instagram (added Dec 2026):**
- Tapping a tile in a profile's Posts grid opens `/u/<name>/posts`: all their
  posts as full cards, newest first, opened at the tapped one.
- Tapping a post's speech bubble opens a **comments panel** over the page
  (`static/js/comments.js`, `templates/_comments.html`): read every comment,
  post your own, delete, report, all without reloading. On the post page
  itself the bubble just jumps down to the comments. Without JavaScript (or
  if anything fails) it's a normal link to the post page.
- The panel fills the screen and shows the post too: laptops put the post on
  the left and the comments on the right (50/50, one box); phones put the post
  on top (up to ~38%, with the heart and bubble always visible) and the
  comments below.
- Animation: the post flies from the page into the panel with GSAP **Flip**
  (and back home on close), the comments drift in, and little pink outline
  movie icons (popcorn, drink, candy, film reel, ticket, clapperboard, heart)
  float up. Soft easing, no bounces; all off with reduced motion.

### Features
- **Feed** `/feed`:
  - My posts plus posts from accepted follows, newest first.
  - 20 per page, with a "Load more" button.
  - Skips hidden posts, banned users and blocked users.
  - Becomes the first tab on the logged-in home page, or a nav link.
- **Post page** `/post/<entry_id>`: the full post, its likes and its comments.
- **Likes**: a heart button (POST) with a soft GSAP "pop" animation. One like
  per person per post.
- **Comments**:
  - Anyone who can see the post can comment, up to 500 characters.
  - Authors can delete their own comments, and post owners can delete any
    comment on their post.
  - Comments can be reported.
- **Notifications** `/notifications`:
  - Covers new followers, follow requests, request approved, likes and
    comments.
  - An unread count bubble on the bell in the nav. Opening the page marks
    them as read.
  - No notifications from blocked users.
- **Launch checklist** (✅ = done in the code; 🏠 = to do on the host):
  - ✅ Debug off: with `MOCHIROLL_ENV=production`, the site refuses to start
    in debug mode.
  - ✅ / 🏠 `FLASK_SECRET_KEY` and `TMDB_API_KEY` set in the host's environment.
    Production refuses to start without a real secret key (32+ characters).
  - ✅ Secure session cookie settings: HttpOnly + SameSite=Lax always;
    HTTPS-only (Secure) in production.
  - 🏠 HTTPS: the host provides it.
  - ✅ / 🏠 Backups of `movielog.db` **and `uploads/`**: `python backup.py`
    (deletes its own copies older than 14 days each time it runs). The free
    host can't schedule it, so **run it by hand regularly** (e.g. weekly) and
    download a copy now and then. The Privacy page says backups happen "from
    time to time" and old ones are deleted regularly (reworded Dec 2026; it
    used to promise daily backups deleted within 14 days).
  - ✅ ProxyFix in production, so rate limits see visitors' real addresses.
    (Assumes exactly one proxy in front, which is usual for hosts.)
  - 🏠 An admin account set up: `flask --app app make-admin USERNAME` on the host.
  - ✅ Simple Terms and Privacy pages (`/terms`, `/privacy`): what's public, the
    13+ age rule, how to report content, how to delete an account. No contact
    email on public pages (decided Dec 2026).
  - ✅ Host chosen (Dec 2026): **PythonAnywhere's free "Beginner" plan**. It
    keeps files on a real disk (512 MB), so `movielog.db` and `uploads/` are
    safe (free Render/Railway wipe new files on restart). It runs Flask
    through its own WSGI setup, so no gunicorn is needed. Address:
    `<username>.pythonanywhere.com` with HTTPS. Limits to remember:
    - click **"Run until 1 month from today"** on the Web tab every month, or
      the site stops;
    - no scheduled tasks on new free accounts (hence backups by hand);
    - free accounts can only reach allowlisted sites: check TMDB
      (`api.themoviedb.org`) works, or request it be added.
  - ✅ Set up on PythonAnywhere (Dec 2026), live at
    `https://mochiroll.pythonanywhere.com`, with an admin account. The keys
    and `MOCHIROLL_ENV=production` live only in the WSGI file on
    PythonAnywhere (never in GitHub).
  - **Updating the live site** (it does NOT update by itself when GitHub
    changes): merge the pull request, then in a PythonAnywhere Bash console
    `cd ~/movie-log` and `git pull`, then click **Reload** on the Web tab.
    If `requirements.txt` changed, first `source .venv/bin/activate` and
    `pip install -r requirements.txt`.
  - **Console commands that load the app** (like `make-admin`) need
    `export TMDB_API_KEY=not-needed` first: the real keys are only in the
    WSGI file, which consoles don't read.

### Database changes
```sql
-- Migration 10: likes, comments, notifications
CREATE TABLE likes (
    user_id     INTEGER NOT NULL REFERENCES users(id)       ON DELETE CASCADE,
    entry_id    INTEGER NOT NULL REFERENCES log_entries(id) ON DELETE CASCADE,
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, entry_id)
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
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,  -- who receives it
    actor_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,  -- who did it
    kind        TEXT    NOT NULL,   -- 'follow', 'follow_request', 'request_approved', 'like', 'comment'
    entry_id    INTEGER REFERENCES log_entries(id) ON DELETE CASCADE,
    comment_id  INTEGER REFERENCES comments(id)    ON DELETE CASCADE,
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at     TEXT
);
CREATE INDEX idx_notifications_user ON notifications(user_id, read_at, created_at);

-- Speeds up the feed: recent posts per user
CREATE INDEX idx_log_user_updated ON log_entries(user_id, updated_at);
```
`log_entries` was created before foreign keys were turned on, so deleting a
log entry from code must also clear its likes, comments and notifications.
`delete_log_entry()` in `db.py` does that in one transaction. New entries
are covered by CASCADE.

**How it was built (part 1):**
- The feed's privacy rule is written in SQL (the same rule as
  `can_view(..., "log")` for someone you follow), so "20 per page" counts only
  posts you may see. `get_post` uses `can_view` itself, so a public stranger's
  post can be opened by link even though it isn't in your feed.
- "Hidden post" = an entry whose review an admin hid: skipped in the feed and
  on the post page.
- Liking or following again replaces the old notification instead of adding
  one. Approving, declining or cancelling a request removes its notification.

### Done when
- [x] The feed never shows a post the viewer isn't allowed to see. Tests
      cover private accounts, blocks, bans and hidden posts.
- [x] Deleting a post removes its photos, likes, comments and notifications.
      (Changed Dec 2026: this used to say "a log entry", from when a post
      *was* a log entry. Logging and posts are separate now.)
- [x] Liking twice doesn't add a second like.
- [x] Every page works at phone width (checked in the browser, Dec 2026),
      with reduced motion respected (every animation checks it).
- [ ] Every item on the launch checklist is done. (The code parts are done;
      the 🏠 host parts wait until a host is chosen.)

**Hidden posts and their authors (fixed Dec 2026):** a post an admin hid
still shows in its author's own Posts grid (faded, labelled "Hidden"), and
only the author can open it: a note explains, and they can delete it. No
likes or comments on it; everyone else still gets "not found".

**Left as is for now (small):** the admin's Hidden content list doesn't show
a hidden post's photos.

---

## Order of work inside each phase
1. Migration + `db.py` functions + tests in `test_db.py`.
2. Routes in `app.py`.
3. Templates and CSS.
4. Animations last, in `static/js/animations.js`.
5. Run the code-reviewer agent, then commit.

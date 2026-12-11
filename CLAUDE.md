# Mochiroll

A cozy movie log website: search movies (TMDB API), rank them Beli-style
(Loved / Fine / Didn't like + "which did you like more?" comparisons),
add a personal 1-10 rating, keep a watchlist, see stats, and get recommendations.

## About me
- I'm a beginner (learning Python since Aug 2026). I want to learn, not just get code.
- Explain what you changed and why in plain words, in a few sentences.
- Make small changes one step at a time. Ask before rewriting a whole file
  or changing how a feature works.

## Stack
- Python + Flask, Jinja templates, SQLite (`movielog.db`), Pico CSS v2
- No React, no Tailwind, no build step. Don't add frameworks or npm packages
  without asking me first.
- Allowed: GSAP (incl. its free plugins like ScrollTrigger and SplitText) and Lenis,
  loaded with <script> tags from a CDN in base.html. Put my animation code in
  static/js/animations.js, not inline in templates.
- Animations should feel cute and soft (bouncy, gentle), never flashy or slow.
  Always respect prefers-reduced-motion (turn animations off for users who ask for less motion).

## Run and test
- Activate the virtual env first: `source .venv/bin/activate`
- Run the site: `flask --app app run --debug` (opens on port 5000)
- Database tests: `python test_db.py` (must show all passed)
- Terminal version: `python movie_log.py`
- Secrets come from env vars `TMDB_API_KEY` and `FLASK_SECRET_KEY`. Never hardcode them.

## Files
- `app.py`: Flask routes
- `db.py`: all database functions (SQL only lives here; always use `?` placeholders)
- `schema.sql`: tables (users, log_entries, watchlist)
- `tmdb.py`: all TMDB API calls (timeout=10 + raise_for_status on every request)
- `movie_log.py`: terminal app + recommender (build_profile, score_movie, get_recommendations_for)
- `templates/`: Jinja pages extending `base.html`; `static/style.css`; fonts in `static/fonts/`

## Conventions and gotchas
- Dictionary keys are lowercase snake_case (`title`, `poster_path`, `tmdb_id`).
- In templates, write comments as `{# ... #}`, never `<!-- -->` (Jinja still runs code inside HTML comments).
- Ranking: `bucket` + `position` (0 = best) per bucket; scores come from `score_for()`
  in db.py. `"rating"` = rank score, `"my_rating"` = the user's own 1-10 rating (2 decimals).
- Routes that change data use POST forms, never links.

## Design
- Feel: cozy, cute, soft. Pink accent `#d96c8a` (hover `#c25475`), cream background `#fff8f3`.
- Fonts: "Cute Dino" for the logo, nav, and movie titles; "Santa Costume" for body text.
- Keep TMDB credit in the footer of base.html.
- After any design change, tell me which page to open to check it, and check phone width too.

The plan lives in ROADMAP.md. Follow it and update it when we change decisions.
# 🎬 Mochiroll

A cozy movie log website. Search for any movie, rank what you've watched, keep a list of what you want to watch next, and get recommendations based on your own taste.

**Live site:** coming soon

## What it does
Mochiroll ranks movies the way Beli ranks restaurants. Instead of giving each movie a number out of 10, you put it in a group (**Loved**, **Fine**, or **Didn't like**). Then you answer a few "which did you like more?" questions that compare it with movies you've already ranked. Mochiroll works out each movie's score from its place in your list, so the scores stay consistent with each other. You can also give a movie your own 1–10 rating.

## Main features
- **Search:** find any movie and open its page. Each movie page shows the poster, runtime, genres, director, cast, themes, plot, TMDB rating, and reviews.
- **Accounts:** sign up and log in. Each person has their own log and watchlist.
- **Rank movies:** sort each movie into Loved / Fine / Didn't like, then answer "which did you like more?" questions to place it in your list.
- **My Log:** all your movies in ranked order, with scores, your own rating, date watched, and notes.
- **Watchlist:** save movies to a watchlist for later.
- **Stats:** total movies, average score, average personal rating, hours watched, favorite genre, and your top 5.
- **Discover:** filter movies by genre, maximum runtime, release year, actor, or theme.
- **For You:** personalized recommendations, each with the reasons it was picked.

## How the recommender works
1. **Build a taste profile.** For every movie in your log, add *(its score − 5)* to the score of each of its genres, actors, director, and keywords. Movies you loved push those scores up, and movies you didn't like pull them down.
2. **Gather candidates.** Get TMDB's recommendations for your favorite movies (score 8 or higher). Skip anything you've already logged, and keep the 15 movies that come up most often.
3. **Score each candidate.** Add up the profile scores of its genres, cast, director, and themes.
4. **Rank and explain.** Show the highest-scoring movies with the reasons behind them, for example *"director Christopher Nolan +8, genre Science Fiction +6"*.

For You unlocks after you've logged at least 5 movies.

## Run it locally
You need Python 3 and a free [TMDB API key](https://www.themoviedb.org/settings/api).

```bash
# 1. Get the code
git clone https://github.com/daniella-q-ling/movie-log.git
cd movie-log

# 2. Make a virtual environment and install packages
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Set your secrets (FLASK_SECRET_KEY can be any long random string)
export TMDB_API_KEY="your-tmdb-key"
export FLASK_SECRET_KEY="any-long-random-string"

# 4. Create the database tables (safe to run more than once)
python -c "import db; db.init_db()"

# 5. Start the site
flask --app app run --debug
```

Then open http://127.0.0.1:5000 in your browser.

To run the database tests: `python test_db.py`

## Tech stack
- **Python + Flask** for the web server and routes
- **Jinja** templates for the HTML pages
- **SQLite** for the database (users, log entries, watchlist)
- **Pico CSS v2** plus a custom stylesheet, with the "Cute Dino" and "Santa Costume" fonts
- **TMDB API** for movie data, called with the `requests` library
- **Werkzeug** (comes with Flask) for password hashing

There are no JavaScript frameworks and no build step.

## Project structure
| File | What it does |
|---|---|
| `app.py` | Flask routes: one function for each page |
| `db.py` | All database functions (SQL lives only here) |
| `schema.sql` | Database tables: users, log_entries, watchlist |
| `tmdb.py` | All TMDB API calls: search, details, cast, reviews, keywords, discover, recommendations |
| `movie_log.py` | Terminal app and the recommender (`build_profile`, `score_movie`, `get_recommendations_for`) |
| `templates/` | HTML pages, all built on `base.html` |
| `static/` | `style.css` and the fonts |
| `test_db.py` | Tests for the database functions |

## Terminal version
Mochiroll started as a command-line movie journal, and that version still works. It saves your log to a JSON file (`movie_log.json`) instead of the database. To run it:

```bash
python movie_log.py
```

## Credits
This product uses the TMDB API but is not endorsed or certified by TMDB.

Movie data from [The Movie Database (TMDB)](https://www.themoviedb.org/).

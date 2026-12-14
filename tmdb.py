"""
tmdb.py: every function that relates to TMDB API is here

API key read from TMDB_API_KEY Codespaces
Never paste key directly into this file.

Every request:
requests.get(BASE_URL + "/some/endpoints", params={"api_key": API_KEY, ...})
Then .json() turns response into a Python dictionary.
"""

import os
import requests

import db  # for the TMDB cache (get_cached / save_cache)

API_KEY = os.environ["TMDB_API_KEY"]
BASE_URL = "https://api.themoviedb.org/3"
POSTER_URL = "https://image.tmdb.org/t/p/w500"
# Backdrops are the wide pictures for the hero banner, so they need a bigger size
BACKDROP_URL = "https://image.tmdb.org/t/p/w1280"

def add_year(results):
    """
    TMDB results have "release_date" (like "2010-07-15") but no "year".
    Add "year" ("2010") to each one so templates can show {{ movie.year }}.
    Everything else in the results stays the same.
    """
    for movie in results:
        movie["year"] = (movie.get("release_date") or "")[:4]
    return results

# PHASE 2, PART 4: First API call

def search_movie(title):
    """
    Search TMDB for 'title' using the /search/movie endpoint
    (params: api_key, query)

    Returns list of dictionaries
    {"ID": 27205, "Title": "Inception", "Year": "2010"}
    """
    url = f"{BASE_URL}/search/movie"
    params = {
        "api_key": API_KEY,
        "query": title
    }

    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    return add_year(response.json().get("results", []))

# PHASE 2, PART 5: Movie details
def get_details(tmdb_id):
    """
    Call /movie/{tmdb_id},

    Returns dictionary with:
    title, year, runtime (minutes), genres (list of names),
    overview, rating (vote_average), poster_path
    """
    url = f"{BASE_URL}/movie/{tmdb_id}"
    params = {
        "api_key": API_KEY
    }

    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()

    return {
        "title": data.get("title"),
        "year": data.get("release_date", "")[:4],
        "runtime": data.get("runtime"),
        "genres": [genre["name"] for genre in data.get("genres", [])],
        "overview": data.get("overview"),
        "rating": data.get("vote_average"),
        "poster_path": data.get("poster_path"),
        "id": data.get("id")
    }

def get_cast(tmdb_id):
    """
    Call /movie/{tmdb_id}/credits

    Returns dictionary with:
    {"cast": [first topn actor names], "director": "Name" or None}
    """
    url = f"{BASE_URL}/movie/{tmdb_id}/credits"
    params = {
        "api_key": API_KEY
    }

    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()

    cast = [member["name"] for member in data.get("cast", [])[:5]]
    director = next((member["name"] for member in data.get("crew", []) if member["job"] == "Director"), None)

    return {
        "cast": cast,
        "director": director
    }

def get_reviews(tmdb_id, max_reviews = 5, max_length = 200):
    """
    Call /movie/{tmdb_id}/reviews
    Return list of up to max_reviews dictionaries
    {"author": "Name", "content": "Review text (max max_length chars)"}
    
    Movies with no reviews - return empty list, not an error.
    """
    url = f"{BASE_URL}/movie/{tmdb_id}/reviews"
    params = {
        "api_key": API_KEY
    }

    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()

    reviews = []
    for review in data.get("results", [])[:max_reviews]:
        content = review.get("content", "")
        if len(content) > max_length:
            content = content[:max_length] + "..."
        reviews.append({
            "author": review.get("author"),
            "content": content
        })
    return reviews

def get_keywords(tmdb_id):
    """
    Call /movie/{tmdb_id}/keywords
    Return list of keyword names
    """
    url = f"{BASE_URL}/movie/{tmdb_id}/keywords"
    params = {
        "api_key": API_KEY
    }
    
    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()

    return [keyword["name"] for keyword in data.get("keywords", [])]

def show_movie_page(tmdb_id):
    """
    Call get_details, get_cast, get_reviews, get_keywords 
    then print everything as a neat info page

    Inception (2010), 148 min, TMDB 8.4/10
    Genres: Action, Science Fiction, Adventure
    Director: Christopher Nolan
    Cast: Leonardo DiCaprio, Joseph Gordon-Levitt, Ellen Page, Tom Hardy, Ken Watanabe
    Themes: dream, subconscious, heist, ambiguous ending
    Plot: ...
    Reviews:
    - author: "..."
    """
    details = get_details(tmdb_id)
    cast_info = get_cast(tmdb_id)
    reviews = get_reviews(tmdb_id)
    keywords = get_keywords(tmdb_id)
    
    print(f"{details['Title']} ({details['Year']}), {details['Runtime']} min, TMDB {details['Rating']}/10")
    print(f"Genres: {', '.join(details['Genres'])}")
    print(f"Director: {cast_info['Director']}")
    print(f"Cast: {', '.join(cast_info['Cast'])}")
    print(f"Themes: {', '.join(keywords)}")
    print(f"Plot: {details['Overview']}")
    print("Reviews:")
    
    for review in reviews:
        print(f" - author: \"{review['author']}\"")

# PHASE 3, PART 7: Filtered Discover
 
def get_genre():
    """
    Call /genre/movie/list

    Return dictionary mapping genre name to ID
    {"Action": 28, "Comedy": 35, ...
    Discover needs IDs, not names.}
    """
    url = f"{BASE_URL}/genre/movie/list"
    params = {
        "api_key": API_KEY
    }
        
    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()

    return {genre["name"]: genre["id"] for genre in data.get("genres", [])}

def find_person(name):
    """Return the TMDB ID of the top person matching `name`, or None."""
    response = requests.get(BASE_URL + "/search/person",
                            params={"api_key": API_KEY, "query": name}, timeout=10)
    response.raise_for_status()
    data = response.json()
    results = data.get("results", [])
    if not results:
        return None
    return results[0].get("id")

def find_keyword(word):
    """
    Call /search/keyword with query = word
    Return ID of top result, or None if nothing is foud.
    (Used for theme filters like "time travel".)
    """
    response = requests.get(BASE_URL + "/search/keyword",
                                params={"api_key": API_KEY, "query": word}, timeout=10)
    response.raise_for_status()
    data = response.json()
    results = data.get("results", [])
    if not results:
        return None
    return results[0].get("id")
    

def discover(genre_id=None, max_runtime=None, min_year=None, 
             person_id=None, keyword_id=None):
    """
    Call /discover/movie with only the filters that aren't None"
        with_genres, with_runtime.lte, primary_release_date.gte (e.g. "2010-01-01"), 
        with_cast, with_keywords
    
    Return a list of results in the same small format as search_movie/
    """
    url = f"{BASE_URL}/discover/movie"
    params = {
        "api_key": API_KEY
    }

    if genre_id is not None:
        params["with_genres"] = genre_id

    if max_runtime is not None:
        params["with_runtime.lte"] = max_runtime

    if min_year is not None:
        params["primary_release_date.gte"] = f"{min_year}-01-01"

    if person_id is not None:
        params["with_cast"] = person_id

    if keyword_id is not None:
        params["with_keywords"] = keyword_id

    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()

    return add_year(data.get("results", []))

# PHASE 3, PART 7: Recommendations from TMDB

def get_recommended(tmdb_id):
    """
    Call /movie/{tmdb_id}/recommendations
    Returns a list of results in the same small format as search_movie.
    """
    url = f"{BASE_URL}/movie/{tmdb_id}/recommendations"
    params = {
        "api_key": API_KEY
    }
                
    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()

    return data.get("results", [])

# PHASE A: Lists for the home page rows (Trending, Popular, Top rated)
#
# These lists only change a few times a day, so we save each one in the
# tmdb_cache table and reuse it for CACHE_HOURS before asking TMDB again.
# That makes the home page fast and stays well inside TMDB's request limits.

CACHE_HOURS = 6


def small_movie(data):
    """
    Keep only the parts of a TMDB movie result the home page needs.
    (Smaller dictionaries = less to save in the cache.)
    """
    return {
        "id": data.get("id"),
        "title": data.get("title"),
        "year": (data.get("release_date") or "")[:4],
        "overview": data.get("overview"),
        "poster_path": data.get("poster_path"),
        "backdrop_path": data.get("backdrop_path"),  # the wide image for the hero banner
    }


def get_movie_list(cache_key, path, extra_params=None):
    """
    Return a list of movies from TMDB endpoint `path` (e.g. "/movie/popular"),
    using the cache when the saved copy is newer than CACHE_HOURS.
    extra_params: more settings for TMDB (e.g. which genre), if any.
    """
    cached = db.get_cached(cache_key, CACHE_HOURS)
    if cached is not None:
        return cached  # fresh enough: no need to call TMDB

    params = {"api_key": API_KEY, **(extra_params or {})}
    response = requests.get(BASE_URL + path, params=params, timeout=10)
    response.raise_for_status()
    movies = [small_movie(m) for m in response.json().get("results", [])]

    db.save_cache(cache_key, movies)
    return movies


def get_trending():
    """Movies trending on TMDB this week."""
    return get_movie_list("trending:week", "/trending/movie/week")


def get_popular():
    """Movies popular on TMDB right now."""
    return get_movie_list("popular", "/movie/popular")


def get_top_rated():
    """The highest-rated movies of all time on TMDB."""
    return get_movie_list("top_rated", "/movie/top_rated")


def get_genre_list(genre_id):
    """
    Popular movies in one genre (e.g. 35 = Comedy), cached like the other
    home page rows. Only movies with 300+ votes, so the row is full of
    movies people know rather than obscure ones.
    """
    return get_movie_list(f"genre:{genre_id}", "/discover/movie", {
        "with_genres": genre_id,
        "sort_by": "popularity.desc",
        "vote_count.gte": 300,
        "include_adult": "false",
    })


def get_recommended_list(tmdb_id):
    """
    TMDB's "if you liked this, try these" list for one movie, cached.
    (The same movie always gives the same list, so everyone can share the cache.)
    Used for the "Because you loved X" row on the home page.
    """
    return get_movie_list(f"recommended:{tmdb_id}", f"/movie/{tmdb_id}/recommendations")

# Quick Test
if __name__ == "__main__":
    print(search_movie("Inception"))
    print(get_details(27205))
    print(get_cast(27205))
    print(get_reviews(27205))
    print(get_keywords(27205))
    show_movie_page(27205)










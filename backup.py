"""
backup.py: makes a backup of everything that can't be re-downloaded:
the database (movielog.db) and uploaded profile photos (uploads/).

Run it once a day (the host's "cron job" or scheduler does this):
    python backup.py

Each run makes a dated folder like backups/2026-12-14_0300/ with:
    movielog.db       a safe copy of the database (even while the site runs)
    uploads/          a copy of every uploaded photo (profiles and posts)
Backups older than KEEP_DAYS are deleted. The Privacy page promises that
deleted accounts are gone from backups within 14 days, so keep these the same.

Backups go in the backups/ folder (git-ignored: never commit them, they hold
everyone's data). Set MOCHIROLL_BACKUP_DIR to keep them somewhere else,
ideally a different disk.
"""

import os
import shutil
from datetime import datetime, timedelta

import db
import photos

KEEP_DAYS = 14
HERE = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.environ.get("MOCHIROLL_BACKUP_DIR") or os.path.join(HERE, "backups")
NAME_FORMAT = "%Y-%m-%d_%H%M"      # folder names, e.g. 2026-12-14_0300


def make_backup(now=None):
    """Make one backup folder and return its path."""
    now = now or datetime.now()
    folder = os.path.join(BACKUP_DIR, now.strftime(NAME_FORMAT))
    # 0o700 = only this computer account can open it (it holds everyone's data)
    os.makedirs(BACKUP_DIR, mode=0o700, exist_ok=True)
    os.makedirs(folder, mode=0o700, exist_ok=True)

    db.backup_database(os.path.join(folder, "movielog.db"))
    # Every uploaded photo: profile photos (uploads/avatars) and post photos (uploads/posts)
    if os.path.isdir(photos.UPLOADS_ROOT):
        shutil.copytree(photos.UPLOADS_ROOT, os.path.join(folder, "uploads"), dirs_exist_ok=True)
    return folder


def delete_old_backups(now=None):
    """Delete backup folders older than KEEP_DAYS. Returns how many were deleted."""
    now = now or datetime.now()
    cutoff = now - timedelta(days=KEEP_DAYS)
    deleted = 0
    if not os.path.isdir(BACKUP_DIR):
        return 0
    for name in os.listdir(BACKUP_DIR):
        try:
            made = datetime.strptime(name, NAME_FORMAT)
        except ValueError:
            continue                 # not one of our folders: leave it alone
        if made < cutoff:
            shutil.rmtree(os.path.join(BACKUP_DIR, name))
            deleted += 1
    return deleted


if __name__ == "__main__":
    # Old backups are deleted FIRST, so even if today's backup fails (disk
    # full...), nothing is kept past 14 days. Same for old rate-limit notes.
    removed = delete_old_backups()
    print(f"Deleted {removed} backup(s) older than {KEEP_DAYS} days.")
    db.clean_rate_events()
    folder = make_backup()
    print(f"Backup saved in {folder}")

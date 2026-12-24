"""Pulls the 2024 season's PAST sportsbook lines for rushing yards only (10 credits per game, about 2,900 in all).

It reuses fetch_book_history.py with different settings: a different season, one market, and its own progress files.
The lines are added to data/book_history.csv, so the real-lines test picks them up with no other change.
The key is read from the GitHub secret ODDS_API_KEY. Never type it into a file in this repo."""
from datetime import datetime, timezone

import fetch_book_history as h

h.SEASON_START = datetime(2024, 9, 1, tzinfo=timezone.utc)
h.SEASON_END = datetime(2025, 2, 10, tzinfo=timezone.utc)
h.MARKETS = {"player_rush_yds": "rush_yds"}
h.EVENTS_FILE = "data/book_history_events_2024.csv"
h.DONE_FILE = "data/book_history_done_2024.csv"
# h.OUT stays data/book_history.csv on purpose

if __name__ == "__main__":
    h.main()

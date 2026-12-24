"""Pulls the 2024 season's PAST sportsbook lines for receiving yards only (10 credits per game, about 3,080 in all).

Same as fetch_book_history_2024.py but for a different market, with its own progress file. The list of 2024 games is
already saved, so finding the games costs nothing. The lines are added to data/book_history.csv.
The key is read from the GitHub secret ODDS_API_KEY. Never type it into a file in this repo."""
from datetime import datetime, timezone

import fetch_book_history as h

h.SEASON_START = datetime(2024, 9, 1, tzinfo=timezone.utc)
h.SEASON_END = datetime(2025, 2, 10, tzinfo=timezone.utc)
h.MARKETS = {"player_reception_yds": "rec_yds"}
h.EVENTS_FILE = "data/book_history_events_2024.csv"
h.DONE_FILE = "data/book_history_done_2024_rec.csv"
# h.OUT stays data/book_history.csv on purpose

if __name__ == "__main__":
    h.main()

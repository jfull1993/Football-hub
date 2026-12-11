"""Pulls sportsbook player-prop lines for each game once, shortly before kickoff (the "closing" line).

Meant to run every 30 minutes on game days. Most runs do nothing and cost nothing: listing games is free, and a
game is only priced when it kicks off within WINDOW_MIN minutes and has not been pulled before.

Writes:
  data/book_closing.csv        every closing line, kept as history (for scoring the models later)
  data/book_closing_done.csv   which games were already pulled (so no game is ever paid for twice)
  data/book_props.csv          the lines the betting page shows: this game's rows are replaced with the new ones

The key is read from the GitHub secret ODDS_API_KEY. Credits are protected three ways: one pull per game, a
per-run cap, and a reserve that is never spent (set RESERVE below).
"""
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from fetch_book_props import API, FIELDS, MARKETS, TEAMS, parse_event

REGION = "us"
WINDOW_MIN = 100        # pull a game when it kicks off within this many minutes
MAX_GAMES_PER_RUN = 10  # never price more than this many games in one run
RESERVE = 40            # credits that are never spent (keeps room for manual runs)
CLOSING = "data/book_closing.csv"
DONE = "data/book_closing_done.csv"
LIVE = "data/book_props.csv"
DONE_COLS = ["game_id", "game", "commence_time", "pulled_at", "credits", "rows"]
COST_PER_GAME = len(MARKETS) * 1     # markets x regions


def request(path, params):
    url = API + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8")), {k.lower(): v for k, v in r.headers.items()}


def read_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_rows(path, rows, cols):
    os.makedirs("data", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def to_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def main():
    key = os.environ.get("ODDS_API_KEY", "").strip()
    if not key:
        print("ODDS_API_KEY is not set. Add it as a repository secret.")
        sys.exit(1)
    try:
        events, hdr = request("/events", {"apiKey": key})
    except urllib.error.HTTPError as e:
        print(f"Could not list games: HTTP {e.code}. Check the API key.")
        sys.exit(1)
    left = to_int(hdr.get("x-requests-remaining"))
    now = datetime.now(timezone.utc)
    done = read_rows(DONE)
    done_ids = {r["game_id"] for r in done}
    due = []
    for ev in events:
        try:
            t = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        except Exception:
            continue
        mins = (t - now).total_seconds() / 60
        if 0 < mins <= WINDOW_MIN and ev["id"] not in done_ids:
            due.append((mins, ev))
    due.sort(key=lambda x: x[0])
    print(f"{len(due)} game(s) due now. Credits left: {left if left is not None else 'unknown'}.")
    if not due:
        return
    closing_new, done_new = [], []
    live = read_rows(LIVE)
    for mins, ev in due[:MAX_GAMES_PER_RUN]:
        game = "%s@%s" % (TEAMS.get(ev.get("away_team"), ev.get("away_team")),
                          TEAMS.get(ev.get("home_team"), ev.get("home_team")))
        if left is not None and left - COST_PER_GAME < RESERVE:
            print(f"  {game}: skipped, only {left} credits left and {RESERVE} are kept in reserve.")
            continue
        try:
            data, hdr = request("/events/%s/odds" % ev["id"], {
                "apiKey": key, "regions": REGION, "markets": ",".join(MARKETS), "oddsFormat": "american"})
        except urllib.error.HTTPError as e:
            print(f"  {game}: HTTP {e.code}" + (" (out of credits or not allowed, stopping)" if e.code in (401, 402, 403, 429) else " (skipped)"))
            if e.code in (401, 402, 403, 429):
                break
            continue
        used = to_int(hdr.get("x-requests-last"))
        left = to_int(hdr.get("x-requests-remaining"))
        stamp = now.strftime("%Y-%m-%d %H:%M UTC")
        rows = parse_event(ev, data, stamp)
        for r in rows:
            r["minutes_to_kickoff"] = round(mins)
        print(f"  {game}: {len(rows)} lines, {mins:.0f} min to kickoff, cost {used}, credits left {left}")
        if not rows:
            print("    (no lines yet, will try again on the next run; an empty answer costs nothing)")
            continue
        done_new.append({"game_id": ev["id"], "game": game, "commence_time": ev.get("commence_time"),
                         "pulled_at": stamp, "credits": used if used is not None else "", "rows": len(rows)})
        closing_new += rows
        live = [r for r in live if r.get("game") != game] + rows
    if done_new:
        write_rows(DONE, done + done_new, DONE_COLS)
    if closing_new:
        write_rows(CLOSING, read_rows(CLOSING) + closing_new, FIELDS + ["minutes_to_kickoff"])
        write_rows(LIVE, live, FIELDS)
    print(f"Saved {len(closing_new)} closing lines for {len(done_new)} game(s).")


if __name__ == "__main__":
    main()

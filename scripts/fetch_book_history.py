import csv
import json
import os
import statistics
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# Pulls PAST sportsbook player-prop lines (one snapshot per game, shortly before kickoff).
# The key is read from the GitHub secret ODDS_API_KEY. Never type it into a file in this repo.
# Past lines cost 10 credits per market per game. This script stops by itself before it spends
# more than MAX_SPEND in one run, or before the account drops below RESERVE credits.
API = "https://api.the-odds-api.com/v4/historical/sports/americanfootball_nfl"
EVENTS_FILE = "data/book_history_events.csv"
DONE_FILE = "data/book_history_done.csv"
OUT = "data/book_history.csv"

SEASON_START = datetime(2025, 9, 1, tzinfo=timezone.utc)
SEASON_END = datetime(2026, 2, 9, tzinfo=timezone.utc)
LIST_STEP_DAYS = 3
SNAP_HOURS_BEFORE = 2
REGION = "us"
MARKETS = {
    "player_pass_yds": "pass_yds",
    "player_rush_yds": "rush_yds",
    "player_reception_yds": "rec_yds",
    "player_receptions": "receptions",
}
MAX_SPEND = int(os.environ.get("MAX_SPEND", "4000") or 4000)
RESERVE = int(os.environ.get("RESERVE", "8000") or 8000)

TEAMS = {
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL", "Buffalo Bills": "BUF",
    "Carolina Panthers": "CAR", "Chicago Bears": "CHI", "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE",
    "Dallas Cowboys": "DAL", "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX", "Kansas City Chiefs": "KC",
    "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC", "Los Angeles Rams": "LA", "Miami Dolphins": "MIA",
    "Minnesota Vikings": "MIN", "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT", "San Francisco 49ers": "SF",
    "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB", "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}
EV_FIELDS = ["event_id", "commence_time", "away", "home"]
DONE_FIELDS = ["event_id", "game", "commence_time", "snapshot", "players", "books"]
FIELDS = ["event_id", "game", "commence_time", "snapshot", "stat", "player", "books", "line",
          "line_min", "line_max", "over_price", "under_price"]


def get(path, params):
    url = API + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=90) as r:
        left = r.headers.get("x-requests-remaining")
        last = r.headers.get("x-requests-last")
        return json.loads(r.read().decode("utf-8")), left, last


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def to_int(x):
    try:
        return int(float(x))
    except Exception:
        return None


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def append_csv(path, fields, rows):
    new = not os.path.exists(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)


def write_csv(path, fields, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def summarize(event, data, snapshot):
    """Boil every book's line for each player and stat down to one row."""
    game = "%s@%s" % (TEAMS.get(event["away"], event["away"]), TEAMS.get(event["home"], event["home"]))
    seen = {}
    for book in data.get("bookmakers", []):
        for market in book.get("markets", []):
            stat = MARKETS.get(market.get("key"))
            if not stat:
                continue
            by_player = {}
            for o in market.get("outcomes", []):
                player = o.get("description") or ""
                point = o.get("point")
                if not player or point is None:
                    continue
                side = (o.get("name") or "").lower()
                slot = by_player.setdefault(player, {}).setdefault(float(point), {"over": None, "under": None})
                if side == "over":
                    slot["over"] = to_int(o.get("price"))
                elif side == "under":
                    slot["under"] = to_int(o.get("price"))
            for player, lines in by_player.items():
                for point, prices in lines.items():
                    seen.setdefault((stat, player), []).append((book.get("key"), point, prices))
    rows = []
    books_seen = set()
    for (stat, player), items in sorted(seen.items()):
        points = [p for _, p, _ in items]
        med = statistics.median(points)
        common = {}
        for p in points:
            common[p] = common.get(p, 0) + 1
        line = sorted(common, key=lambda p: (-common[p], abs(p - med), p))[0]
        overs = [pr["over"] for _, p, pr in items if p == line and pr["over"] is not None]
        unders = [pr["under"] for _, p, pr in items if p == line and pr["under"] is not None]
        for b, _, _ in items:
            books_seen.add(b)
        rows.append({
            "event_id": event["event_id"], "game": game, "commence_time": event["commence_time"],
            "snapshot": snapshot, "stat": stat, "player": player,
            "books": len(set(b for b, _, _ in items)), "line": line,
            "line_min": min(points), "line_max": max(points),
            "over_price": int(statistics.median(overs)) if overs else "",
            "under_price": int(statistics.median(unders)) if unders else "",
        })
    return rows, len(books_seen)


def list_events(key):
    """Find every game of the season once, then remember them in a small file."""
    known = read_csv(EVENTS_FILE)
    if known:
        return known, None, 0
    found = {}
    spent = 0
    left = None
    d = SEASON_START
    while d <= SEASON_END:
        try:
            data, left, last = get("/events", {"apiKey": key, "date": iso(d)})
        except urllib.error.HTTPError as e:
            print(f"Could not list games for {d.date()}: HTTP {e.code}.")
            if e.code in (401, 402, 403, 429):
                sys.exit(1)
            d += timedelta(days=LIST_STEP_DAYS)
            continue
        spent += to_int(last) or 1
        for ev in data.get("data", []):
            try:
                t = parse_time(ev["commence_time"])
            except Exception:
                continue
            if SEASON_START <= t <= SEASON_END:
                found[ev["id"]] = {"event_id": ev["id"], "commence_time": ev["commence_time"],
                                   "away": ev.get("away_team"), "home": ev.get("home_team")}
        d += timedelta(days=LIST_STEP_DAYS)
    rows = sorted(found.values(), key=lambda r: r["commence_time"])
    if not rows:
        print("No games were found for that date range. Nothing saved.")
        sys.exit(1)
    write_csv(EVENTS_FILE, EV_FIELDS, rows)
    print(f"Found {len(rows)} games for the season. Listing them cost about {spent} credits. Credits left: {left}.")
    return rows, to_int(left), spent


def main():
    key = os.environ.get("ODDS_API_KEY", "").strip()
    if not key:
        print("ODDS_API_KEY is not set. Add it as a repository secret (Settings > Secrets and variables > Actions).")
        sys.exit(1)
    events, left, spent = list_events(key)
    done = set(r["event_id"] for r in read_csv(DONE_FILE))
    todo = [e for e in events if e["event_id"] not in done]
    cost_each = 10 * len(MARKETS)
    print(f"{len(done)} games already saved, {len(todo)} to go. Each game costs about {cost_each} credits. "
          f"This run will stop after {MAX_SPEND} credits or if fewer than {RESERVE} would be left.")
    pulled = 0
    bad = 0
    for ev in todo:
        if spent + cost_each > MAX_SPEND:
            print(f"Stopping: the {MAX_SPEND}-credit limit for this run is reached.")
            break
        if left is not None and left - cost_each < RESERVE:
            print(f"Stopping: pulling another game would leave fewer than {RESERVE} credits.")
            break
        snap_time = parse_time(ev["commence_time"]) - timedelta(hours=SNAP_HOURS_BEFORE)
        label = "%s at %s %s" % (ev["away"], ev["home"], ev["commence_time"][:10])
        try:
            data, left_s, last = get("/events/%s/odds" % ev["event_id"], {
                "apiKey": key, "date": iso(snap_time), "regions": REGION,
                "markets": ",".join(MARKETS), "oddsFormat": "american"})
        except urllib.error.HTTPError as e:
            print(f"  {label}: HTTP {e.code}")
            if e.code in (401, 402, 403, 429):
                print("  Stopping: the plan may not include past lines, or credits are out.")
                break
            bad += 1
            if bad >= 5:
                print("  Stopping: 5 games failed in a row.")
                break
            continue
        bad = 0
        left = to_int(left_s)
        spent += to_int(last) or cost_each
        snapshot = data.get("timestamp") or iso(snap_time)
        rows, nbooks = summarize(ev, data.get("data") or {}, snapshot)
        if rows:
            append_csv(OUT, FIELDS, rows)
        game = "%s@%s" % (TEAMS.get(ev["away"], ev["away"]), TEAMS.get(ev["home"], ev["home"]))
        append_csv(DONE_FILE, DONE_FIELDS, [{"event_id": ev["event_id"], "game": game,
                   "commence_time": ev["commence_time"], "snapshot": snapshot,
                   "players": len(rows), "books": nbooks}])
        pulled += 1
        print(f"  {label}: {len(rows)} player lines from {nbooks} books (credits left: {left})")
    remaining = len(todo) - pulled
    print(f"Done. Saved {pulled} games this run, about {spent} credits spent. {remaining} games still to go. "
          f"Credits left: {left}.")


if __name__ == "__main__":
    main()

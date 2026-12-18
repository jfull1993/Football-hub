import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# The key is read from a GitHub secret named ODDS_API_KEY. Never type it into a file in this repo.
API = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl"
OUT = "data/book_props.csv"
DAYS_AHEAD = 6
# Optional, set by the "Refresh game lines" workflow so one game (or tonight's games) can be pulled on demand for a few credits:
#   HOURS = only games starting within this many hours      GAME = one game like PHI@NYG, or one team like PHI
HOURS = os.environ.get("HOURS", "").strip()
GAME = os.environ.get("GAME", "").strip().upper().replace(" ", "")
REGION = "us"
# Each market costs 1 credit per game per pull. Remove a line to spend fewer credits.
MARKETS = {
    "player_pass_yds": "pass_yds",
    "player_pass_tds": "pass_tds",
    "player_rush_yds": "rush_yds",
    "player_receptions": "receptions",
    "player_reception_yds": "rec_yds",
    "player_anytime_td": "anytime_td",
    # More markets you can switch on by removing the # (each one adds about 15 credits per pull):
    # "player_pass_completions": "completions",
    # "player_rush_attempts": "carries",
}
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
FIELDS = ["fetched_at", "game", "commence_time", "book", "stat", "market", "player", "line",
          "over_price", "under_price"]


def get(path, params):
    url = API + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        left = r.headers.get("x-requests-remaining")
        return json.loads(r.read().decode("utf-8")), left


def parse_event(event, data, fetched_at):
    rows = []
    game = "%s@%s" % (TEAMS.get(event.get("away_team"), event.get("away_team")),
                      TEAMS.get(event.get("home_team"), event.get("home_team")))
    for book in data.get("bookmakers", []):
        for market in book.get("markets", []):
            stat = MARKETS.get(market.get("key"))
            if not stat:
                continue
            grouped = {}
            for o in market.get("outcomes", []):
                player = o.get("description") or ""
                if not player:
                    continue
                side = (o.get("name") or "").lower()
                point = o.get("point")
                key = (player, "" if stat == "anytime_td" else point)
                slot = grouped.setdefault(key, {"over": "", "under": ""})
                if side in ("over", "yes"):
                    slot["over"] = o.get("price", "")
                elif side in ("under", "no"):
                    slot["under"] = o.get("price", "")
            for (player, point), prices in grouped.items():
                rows.append({"fetched_at": fetched_at, "game": game, "commence_time": event.get("commence_time"),
                             "book": book.get("key"), "stat": stat, "market": market.get("key"), "player": player,
                             "line": "" if point is None else point,
                             "over_price": prices["over"], "under_price": prices["under"]})
    return rows


def main():
    key = os.environ.get("ODDS_API_KEY", "").strip()
    if not key:
        print("ODDS_API_KEY is not set. Add it as a repository secret (Settings > Secrets and variables > Actions).")
        sys.exit(1)
    try:
        events, left = get("/events", {"apiKey": key})
    except urllib.error.HTTPError as e:
        print(f"Could not list games: HTTP {e.code}. Check the API key.")
        sys.exit(1)
    now = datetime.now(timezone.utc)
    try:
        soon = now + (timedelta(hours=float(HOURS)) if HOURS else timedelta(days=DAYS_AHEAD))
    except ValueError:
        soon = now + timedelta(days=DAYS_AHEAD)
    partial = bool(HOURS or GAME)
    todo = []
    for ev in events:
        try:
            t = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        except Exception:
            continue
        gk = "%s@%s" % (TEAMS.get(ev.get("away_team"), ev.get("away_team")), TEAMS.get(ev.get("home_team"), ev.get("home_team")))
        if GAME and GAME != gk and GAME not in gk.split("@"):
            continue
        if now <= t <= soon or (GAME and not HOURS and t >= now - timedelta(hours=6) and t <= now + timedelta(days=DAYS_AHEAD)):
            todo.append(ev)
    print(f"{len(todo)} games to pull" + (f" (game {GAME})" if GAME else "") + (f" starting within {HOURS} hours" if HOURS else f" in the next {DAYS_AHEAD} days") + f". Credits left before pulling: {left}. "
          f"This pull will cost about {len(todo) * len(MARKETS)}.")
    if not todo:
        print("No games in that window, so nothing to pull and no credits spent.")
        return
    fetched_at = now.strftime("%Y-%m-%d %H:%M UTC")
    rows = []
    for ev in todo:
        try:
            data, left = get("/events/%s/odds" % ev["id"], {
                "apiKey": key, "regions": REGION, "markets": ",".join(MARKETS),
                "oddsFormat": "american"})
        except urllib.error.HTTPError as e:
            print(f"  {ev.get('away_team')} at {ev.get('home_team')}: HTTP {e.code} "
                  f"({'plan may not include player props or out of credits' if e.code in (401, 402, 403, 429) else 'skipped'})")
            if e.code in (401, 402, 403, 429):
                break
            continue
        got = parse_event(ev, data, fetched_at)
        print(f"  {ev.get('away_team')} at {ev.get('home_team')}: {len(got)} lines (credits left: {left})")
        rows += got
    if not rows:
        print("No prop lines came back; leaving the existing file untouched.")
        sys.exit(1)
    os.makedirs("data", exist_ok=True)
    if partial and os.path.exists(OUT):
        # a quick pull: swap in the new lines for these games and keep every other game's lines as they were
        pulled = {r["game"] for r in rows}
        cutoff = (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
        try:
            with open(OUT, encoding="utf-8") as f:
                old = [r for r in csv.DictReader(f) if r.get("game") not in pulled and (r.get("commence_time") or "9") >= cutoff]
        except Exception:
            old = []
        print(f"Keeping {len(old)} lines for other games.")
        rows = old + rows
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"Saved {len(rows)} sportsbook prop lines to {OUT}.")


if __name__ == "__main__":
    main()

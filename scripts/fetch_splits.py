import csv
import io
import os
import sys
import urllib.request
from collections import defaultdict
from datetime import date

GAMES_URL = "https://github.com/nflverse/nfldata/raw/master/data/games.csv"
# nflverse has renamed its player stats files before, so try each known location.
STATS_URLS = [
    "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{y}.csv",
    "https://github.com/nflverse/nflverse-data/releases/download/player_stats/player_stats_{y}.csv",
]
YEARS_BACK = 4  # this season plus the previous four
POSITIONS = {"QB", "RB", "WR", "TE"}
CONDITIONS = ["indoor", "outdoor", "cold", "warm", "windy", "grass", "turf", "home", "away"]

SPLITS_OUT = "data/player_splits.csv"
STADIUM_OUT = "data/player_stadium.csv"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def current_season():
    t = date.today()
    return t.year if t.month >= 3 else t.year - 1


def norm_team(t):
    return {"LAR": "LA", "STL": "LA", "SD": "LAC", "OAK": "LV"}.get(t, t)


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load_games():
    text = get(GAMES_URL).decode("utf-8")
    games = {}
    for g in csv.DictReader(io.StringIO(text)):
        if g.get("game_type") not in (None, "", "REG"):
            continue
        key_season, key_week = g.get("season"), g.get("week")
        for team in (norm_team(g["home_team"]), norm_team(g["away_team"])):
            games[(key_season, key_week, team)] = g
    return games


def load_stats(season):
    last_error = None
    for pattern in STATS_URLS:
        url = pattern.format(y=season)
        try:
            text = get(url).decode("utf-8")
            print(f"  {season}: loaded from {url.split('/releases/download/')[1]}")
            return list(csv.DictReader(io.StringIO(text)))
        except Exception as e:  # not found, renamed, network
            last_error = e
    print(f"  {season}: not available ({last_error})")
    return []


def conditions_for(game, team):
    roof = (game.get("roof") or "").lower()
    indoor = roof in ("dome", "closed")
    temp = to_float(game.get("temp"))
    wind = to_float(game.get("wind"))
    surface = (game.get("surface") or "").lower()
    c = set()
    c.add("indoor" if indoor else "outdoor")
    if not indoor and temp is not None:
        if temp <= 40:
            c.add("cold")
        if temp >= 60:
            c.add("warm")
    if not indoor and wind is not None and wind >= 15:
        c.add("windy")
    if surface:
        c.add("grass" if "grass" in surface else "turf")
    c.add("home" if norm_team(game.get("home_team", "")) == team else "away")
    return c


def build(games, stats_by_season, this_season):
    players = {}
    overall = defaultdict(lambda: [0, 0.0])
    cond = defaultdict(lambda: [0, 0.0])
    stadium = defaultdict(lambda: [0, 0.0])
    for season, rows in stats_by_season.items():
        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos not in POSITIONS:
                continue
            if r.get("season_type") not in (None, "", "REG"):
                continue
            pts = to_float(r.get("fantasy_points_ppr"))
            pid = r.get("player_id")
            week = r.get("week")
            team = norm_team(r.get("team") or r.get("recent_team") or "")
            if pts is None or not pid or not team:
                continue
            row_season = r.get("season") or str(season)
            game = games.get((str(row_season), str(week), team))
            if not game:
                continue
            name = r.get("player_display_name") or r.get("player_name") or pid
            prev = players.get(pid)
            stamp = (int(row_season), int(week))
            if prev is None or stamp >= prev["stamp"]:
                players[pid] = {"name": name, "pos": pos, "team": team, "stamp": stamp}
            overall[pid][0] += 1
            overall[pid][1] += pts
            for c in conditions_for(game, team):
                cond[(pid, c)][0] += 1
                cond[(pid, c)][1] += pts
            st = game.get("stadium") or ""
            if st:
                stadium[(pid, st)][0] += 1
                stadium[(pid, st)][1] += pts
    keep = {pid for pid, p in players.items() if p["stamp"][0] >= this_season - 1}
    return players, overall, cond, stadium, keep


def write_outputs(players, overall, cond, stadium, keep):
    os.makedirs("data", exist_ok=True)
    fields = ["gsis_id", "name", "position", "team", "games", "avg_ppr"]
    for c in CONDITIONS:
        fields += [c + "_games", c + "_avg"]
    rows = 0
    with open(SPLITS_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(fields)
        for pid in sorted(keep, key=lambda p: players[p]["name"]):
            p = players[pid]
            n, tot = overall[pid]
            row = [pid, p["name"], p["pos"], p["team"], n, round(tot / n, 2)]
            for c in CONDITIONS:
                cn, ct = cond.get((pid, c), (0, 0.0))
                row += [cn, round(ct / cn, 2) if cn else ""]
            w.writerow(row)
            rows += 1
    srows = 0
    with open(STADIUM_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["gsis_id", "name", "stadium", "games", "avg_ppr"])
        for (pid, st), (n, tot) in sorted(stadium.items(), key=lambda kv: (players[kv[0][0]]["name"], kv[0][1])):
            if pid in keep:
                w.writerow([pid, players[pid]["name"], st, n, round(tot / n, 2)])
                srows += 1
    return rows, srows


def main():
    this_season = current_season()
    print("Loading games...")
    games = load_games()
    stats = {}
    print("Loading player stats...")
    for season in range(this_season - YEARS_BACK, this_season + 1):
        rows = load_stats(season)
        if rows:
            stats[season] = rows
    if not stats:
        print("No player stats could be loaded; leaving existing data untouched.")
        sys.exit(1)
    players, overall, cond, stadium, keep = build(games, stats, this_season)
    if not keep:
        print("No players matched to games; leaving existing data untouched.")
        sys.exit(1)
    rows, srows = write_outputs(players, overall, cond, stadium, keep)
    print(f"{rows} players and {srows} player-stadium rows saved from seasons {min(stats)}-{max(stats)}.")


if __name__ == "__main__":
    main()

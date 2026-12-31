"""Counts every kind of penalty for each team in each game (holding, pass interference, false start, ...) from free
nflverse play-by-play data. The Dashboard page joins this file to the games file to show the numbers by referee.

Writes data/dash_penalties.csv: one row per team per game, last five seasons (regular season and playoffs).
Columns: game_id, team, flags, yds, off_hold, def_hold, dpi, opi, false_start, illegal_contact, rough_passer,
unnec_rough, face_mask, delay, neutral_zone, other, off_flags, def_flags (flags on the team that had the ball, and on the team defending).

The play-by-play file records only one penalty type per play, and flags that were declined or offset are counted too,
so treat these as tendencies rather than exact official totals. If a season cannot be loaded it is skipped."""
import csv
import gzip
import io
import os
import sys

from fetch_splits import current_season, get, norm_team, to_float

BASE = "https://github.com/nflverse/nflverse-data/releases/download/"
PBP_URLS = [BASE + "pbp/play_by_play_{y}.csv.gz", BASE + "pbp/play_by_play_{y}.csv"]
OUT = "data/dash_penalties.csv"
SEASONS_BACK = 4  # this season plus the previous four

KINDS = {
    "offensive holding": "off_hold",
    "defensive holding": "def_hold",
    "defensive pass interference": "dpi",
    "offensive pass interference": "opi",
    "false start": "false_start",
    "illegal contact": "illegal_contact",
    "roughing the passer": "rough_passer",
    "unnecessary roughness": "unnec_rough",
    "face mask": "face_mask",
    "facemask": "face_mask",
    "delay of game": "delay",
    "neutral zone infraction": "neutral_zone",
    "encroachment": "neutral_zone",
}
COUNTS = ["off_hold", "def_hold", "dpi", "opi", "false_start", "illegal_contact", "rough_passer", "unnec_rough",
          "face_mask", "delay", "neutral_zone"]
FIELDS = ["game_id", "team", "flags", "yds"] + COUNTS + ["other", "off_flags", "def_flags"]


def open_pbp(season):
    err = None
    for u in PBP_URLS:
        url = u.format(y=season)
        try:
            raw = get(url)
            if url.endswith(".gz"):
                return io.TextIOWrapper(gzip.open(io.BytesIO(raw), "rb"), encoding="utf-8", newline="")
            return io.StringIO(raw.decode("utf-8"), newline="")
        except Exception as e:
            err = e
    raise RuntimeError(str(err))


def new_row(game_id, team):
    r = {"game_id": game_id, "team": team, "flags": 0, "yds": 0, "other": 0, "off_flags": 0, "def_flags": 0}
    for c in COUNTS:
        r[c] = 0
    return r


def process(stream, games):
    """games: {(game_id, team): row}. Registers both teams of every game so quiet games show zeros."""
    for row in csv.DictReader(stream):
        gid = row.get("game_id")
        if not gid:
            continue
        for side in ("home_team", "away_team"):
            t = norm_team(row.get(side) or "")
            if t and (gid, t) not in games:
                games[(gid, t)] = new_row(gid, t)
        if row.get("penalty") != "1" or row.get("play_deleted") == "1":
            continue
        team = norm_team(row.get("penalty_team") or "")
        if not team:
            continue
        r = games.setdefault((gid, team), new_row(gid, team))
        r["flags"] += 1
        if team == norm_team(row.get("posteam") or ""):
            r["off_flags"] += 1
        elif team == norm_team(row.get("defteam") or ""):
            r["def_flags"] += 1
        yds = to_float(row.get("penalty_yards"))
        r["yds"] += abs(yds) if yds is not None else 0
        kind = KINDS.get((row.get("penalty_type") or "").strip().lower())
        if kind:
            r[kind] += 1
        else:
            r["other"] += 1


def main():
    this = current_season()
    games = {}
    loaded = 0
    for y in range(this - SEASONS_BACK, this + 1):
        try:
            stream = open_pbp(y)
            process(stream, games)
            loaded += 1
            print(f"  {y}: penalties counted")
        except Exception as e:
            print(f"  {y}: play-by-play not available ({e})")
    if not games:
        print("No play-by-play could be loaded; leaving the existing file untouched.")
        sys.exit(1)
    rows = sorted(games.values(), key=lambda r: (r["game_id"], r["team"]))
    for r in rows:
        r["yds"] = int(r["yds"])
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"Saved {len(rows)} team-games from {loaded} seasons to {OUT}.")


if __name__ == "__main__":
    main()

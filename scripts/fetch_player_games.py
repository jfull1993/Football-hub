"""Writes data/player_games.csv: one row per game for every player that has a prop line this week."""
import csv
import os
import sys

from fetch_splits import YEARS_BACK, current_season, load_games, load_stats, norm_team, to_float
from fetch_coordinators import load_stints
from fetch_props import build_logs, read_csv

PROPS = "data/props.csv"
OUT = "data/player_games.csv"

COLS = ["gsis_id", "season", "week", "gameday", "team", "opp", "home", "opp_hc", "dc", "roof", "surface",
        "temp", "wind", "team_pts", "opp_pts", "attempts", "completions", "pass_yds", "pass_tds",
        "carries", "rush_yds", "targets", "receptions", "rec_yds", "tds"]


def main():
    wanted = {r["gsis_id"] for r in read_csv(PROPS)}
    if not wanted:
        print("data/props.csv is missing or empty; run the props workflow first.")
        sys.exit(1)
    this_season = current_season()
    games = load_games()
    stats = {}
    for season in range(this_season - YEARS_BACK, this_season + 1):
        rows = load_stats(season)
        if rows:
            stats[season] = rows
    if not stats:
        print("No player stats could be loaded; leaving existing data untouched.")
        sys.exit(1)
    stints = load_stints() if os.path.exists("data/coordinators.csv") else []
    logs, _ = build_logs(games, stats, stints)

    out = []
    for pid in wanted:
        for g in logs.get(pid, []):
            game = games.get((str(g["season"]), str(g["week"]), g["team"])) or {}
            home = norm_team(game.get("home_team", "")) == g["team"]
            hs, as_ = to_float(game.get("home_score")), to_float(game.get("away_score"))
            mine, theirs = (hs, as_) if home else (as_, hs)
            out.append({
                "gsis_id": pid, "season": g["season"], "week": g["week"], "gameday": game.get("gameday", ""),
                "team": g["team"], "opp": g["opp"], "home": "Y" if g["home"] else "N",
                "opp_hc": g["opp_hc"], "dc": g["dc"] or "",
                "roof": (game.get("roof") or "").lower(), "surface": (game.get("surface") or "").lower(),
                "temp": game.get("temp") or "", "wind": game.get("wind") or "",
                "team_pts": "" if mine is None else int(mine), "opp_pts": "" if theirs is None else int(theirs),
                "attempts": g["attempts"], "completions": g["completions"], "pass_yds": g["pass_yds"],
                "pass_tds": g["pass_tds"], "carries": g["carries"], "rush_yds": g["rush_yds"],
                "targets": g["targets"], "receptions": g["receptions"], "rec_yds": g["rec_yds"], "tds": g["tds"],
            })
    if not out:
        print("No game logs were built; leaving existing data untouched.")
        sys.exit(1)
    out.sort(key=lambda r: (r["gsis_id"], r["season"], r["week"]))
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(out)
    print(f"Saved {len(out)} game rows for {len({r['gsis_id'] for r in out})} players.")


if __name__ == "__main__":
    main()

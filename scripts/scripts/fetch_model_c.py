"""Model C lines for this week's props: Model B plus the explicit game-script inputs in script_features.py
(who is favored, expected plays, expected pass share, expected touches). It does not use the extra context that
Model B+ uses, so the two can be compared cleanly.

Writes data/props_c.csv. Tracking only: it is saved and scored next to Model B and B+, and kept out of the leans and
the parlay builder until the scores say it has earned a place.
c_better = Y when the backtest says Model C scored better than Model B for that stat."""
import csv
import os
import sys

import fetch_model_b as fb

OUT = "data/props_c.csv"
SUMMARY = "data/backtest_summary.csv"
MARGIN = 0.002


def better_stats():
    out = {}
    if not os.path.exists(SUMMARY):
        return out
    brier = {}
    with open(SUMMARY, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                brier[(r["stat"], r["model"])] = float(r["brier"])
            except (KeyError, ValueError):
                pass
    for stat in fb.STATS:
        b, p = brier.get((stat, "Model B")), brier.get((stat, "Model C"))
        if b is not None and p is not None and p < b - MARGIN:
            out[stat] = True
    return out


def main():
    this_season = fb.current_season()
    games = fb.load_games()
    stats = {}
    for season in range(this_season - fb.YEARS_BACK, this_season + 1):
        r = fb.load_stats(season)
        if r:
            stats[season] = r
    if not stats:
        print("No player stats could be loaded; leaving existing data untouched.")
        sys.exit(1)
    stints = fb.load_stints() if os.path.exists("data/coordinators.csv") else []
    logs, info = fb.build_logs(games, stats, stints)
    c = fb.build_context(logs, info, games)
    if not c.ctx_ok:
        print("No context files found (data/ctx_*.csv); skipping Model C lines.")
        return
    rows = fb.dataset(c)
    print("Training Model C on all history and predicting this week...")
    preds = fb.predict_upcoming(c, rows, {s: "C" for s in fb.STATS})
    better = better_stats()
    out = []
    for p in preds:
        out.append({"gsis_id": p["gsis_id"], "stat": p["stat"], "c_mean": p["b_mean"], "c_line": p["b_line"],
                    "c_p_over": p["b_p_over"], "c_p_at_book": p["b_p_at_book"],
                    "c_better": "Y" if better.get(p["stat"]) else ""})
    if not out:
        print("Nothing to save.")
        return
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print(f"Saved Model C lines for {len(out)} props ({sum(1 for r in out if r['c_better'])} where the backtest favors it).")


if __name__ == "__main__":
    main()

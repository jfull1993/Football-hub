"""Model B+ lines for this week's props (Model B plus the extra context from fetch_context.py).

Writes data/props_bplus.csv, shown as its own column next to Model B on the betting page.
bp_better = Y when the backtest says Model B+ scored better than Model B for that stat.
"""
import csv
import os
import sys

import fetch_model_b as fb

OUT = "data/props_bplus.csv"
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
        b, p = brier.get((stat, "Model B")), brier.get((stat, "Model B+"))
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
        print("No context files found (data/ctx_*.csv); skipping Model B+ lines.")
        return
    rows = fb.dataset(c)
    print("Training Model B+ on all history and predicting this week...")
    preds = fb.predict_upcoming(c, rows, {s: "B+" for s in fb.STATS})
    better = better_stats()
    out = []
    for p in preds:
        out.append({"gsis_id": p["gsis_id"], "stat": p["stat"], "bp_mean": p["b_mean"], "bp_line": p["b_line"],
                    "bp_floor": p["b_floor"], "bp_ceiling": p["b_ceiling"], "bp_p_over": p["b_p_over"],
                    "bp_p_at_book": p["b_p_at_book"], "bp_better": "Y" if better.get(p["stat"]) else ""})
    if not out:
        print("Nothing to save.")
        return
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print(f"Saved Model B+ lines for {len(out)} props ({sum(1 for r in out if r['bp_better'])} where the backtest favors it).")


if __name__ == "__main__":
    main()

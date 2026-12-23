"""Model F lines for this week's props: Model B+ (all its context inputs) plus the role-change inputs of Model E plus the
new inputs in f_features.py (fourth-down and game-state tendencies, passing depth, red-zone share, how defenses treat his
position, offensive-line availability, kickoff slot).

Writes data/props_f.csv. Tracking only: it is saved and scored next to the other models and kept out of the leans and the
parlay builder until the scores say it has earned a place.
f_better = Y when the backtest says Model F scored better than both Model B and Model B+ for that stat (by 0.002)."""
import csv
import os
import sys

import fetch_model_b as fb

OUT = "data/props_f.csv"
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
        b, bp, p = brier.get((stat, "Model B")), brier.get((stat, "Model B+")), brier.get((stat, "Model F"))
        # Model F is the strongest candidate, so it must beat both Model B and Model B+ to be used on the pages
        rivals = [x for x in (b, bp) if x is not None]
        if rivals and p is not None and p < min(rivals) - MARGIN:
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
        print("No context files found (data/ctx_*.csv); skipping Model F lines.")
        return
    if not os.path.exists("data/ctx_extra_team.csv"):
        print("No data/ctx_extra_team.csv; skipping Model F lines.")
        return
    rows = fb.dataset(c)
    print("Training Model F on all history and predicting this week...")
    preds = fb.predict_upcoming(c, rows, {s: "F" for s in fb.STATS})
    better = better_stats()
    out = []
    for p in preds:
        out.append({"gsis_id": p["gsis_id"], "stat": p["stat"], "f_mean": p["b_mean"], "f_line": p["b_line"],
                    "f_p_over": p["b_p_over"], "f_p_at_book": p["b_p_at_book"],
                    "f_better": "Y" if better.get(p["stat"]) else ""})
    if not out:
        print("Nothing to save.")
        return
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print(f"Saved Model F lines for {len(out)} props ({sum(1 for r in out if r['f_better'])} where the backtest favors it).")


if __name__ == "__main__":
    main()

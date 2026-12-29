"""Projection ladder for this week's props: for every player and stat, the model's chance of reaching each threshold.

It trains the same model that produces data/props_b.csv (Model B+ or Model B, whichever the backtest chose for each stat) and, for each
prop, reads the chance that the player reaches each step: for example 60+ receiving yards, 5+ receptions, 2+ passing touchdowns.
The chances come from the model's own record of how far real results landed from its projection for similar players.

Writes data/props_ladder.csv with one row per player, stat and threshold: gsis_id, stat, mean, threshold, p_at_least.
The Projections page reads it. This changes nothing about the picks, lines or other pages."""
import csv
import os
import sys

import fetch_model_b as fb

OUT = "data/props_ladder.csv"
PROPS_B = "data/props_b.csv"

# thresholds are "X or more" (whole numbers), so the chance is read at X - 0.5 on the model's half-point scale
STEPS = {
    "pass_yds": list(range(150, 376, 25)),
    "completions": list(range(12, 36, 2)),
    "pass_tds": [1, 2, 3, 4],
    "rush_yds": list(range(10, 141, 10)),
    "carries": list(range(6, 31, 2)),
    "receptions": list(range(1, 12)),
    "rec_yds": list(range(10, 141, 10)),
}


def variants_in_use():
    """Per stat, which variant the live picks use (read from data/props_b.csv); defaults to Model B+."""
    out = {s: "B+" for s in fb.STATS}
    if os.path.exists(PROPS_B):
        with open(PROPS_B, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("variant"):
                    out[r["stat"]] = r["variant"]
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
    rows = fb.dataset(c)
    variants = variants_in_use()
    if not c.ctx_ok:
        variants = {s: "B" for s in fb.STATS}
    print("Training on all history and building the ladder for this week...")

    captured = []
    orig = fb.ModelB.line_and_range

    def spy(self, mu):
        captured.append((self, float(mu)))
        return orig(self, mu)

    fb.ModelB.line_and_range = spy
    try:
        preds = fb.predict_upcoming(c, rows, variants)
    finally:
        fb.ModelB.line_and_range = orig
    line_preds = [p for p in preds if p["stat"] != "anytime_td"]
    if len(line_preds) != len(captured):
        print("Could not match the model results to the props (%d vs %d); nothing saved." % (len(line_preds), len(captured)))
        sys.exit(1)
    out = []
    for p, (model, mu) in zip(line_preds, captured):
        for x in STEPS.get(p["stat"], []):
            out.append({"gsis_id": p["gsis_id"], "stat": p["stat"], "mean": p["b_mean"], "threshold": x,
                        "p_at_least": round(model.p_over(mu, x - 0.5), 3)})
    if not out:
        print("Nothing to save.")
        return
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["gsis_id", "stat", "mean", "threshold", "p_at_least"])
        w.writeheader()
        w.writerows(out)
    print("Saved %d ladder rows for %d props." % (len(out), len(line_preds)))


if __name__ == "__main__":
    main()

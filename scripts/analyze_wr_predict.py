"""Do the receiver grades and stats predict anything? A check that uses only the grade files we already build; it downloads nothing.

For each season and each checkpoint week (6, 9 and 12) it takes every receiver with enough targets, computes each stat and each grade
from weeks 1 to the checkpoint (averaged over his games, weighted by targets, catches or routes as fits the stat), and compares it with
what he did in the weeks that followed. Two things are predicted:
  1. Fantasy points per game (PPR) over the rest of the regular season.
  2. EPA per target over the rest of the regular season.
The score for each stat is the correlation between the two across receivers. Near 0 means the stat tells you nothing about the future,
0.3 is a useful signal and 0.5 is strong. The sign is flipped for stats where lower is better, so a positive number always means the
stat points the right way.

Expect usage (target share, air yards share, estimated routes, fantasy points so far) to beat skill stats for fantasy points: a receiver's
role is steadier than how efficiently he uses it. For EPA per target, the skill stats get their fair test.

Rows overlap (the same receiver appears at three checkpoints and seasons share the same league), so treat the numbers as a guide to which
stats carry signal, not as exact measurements.

Writes data/wr_predict.csv. Run as  python scripts/analyze_wr_predict.py [WR|TE]"""
import csv
import math
import os
import sys
from collections import defaultdict

from fetch_context import write_csv

POS = (sys.argv[1] if len(sys.argv) > 1 else "WR").upper()
TAG = "wr" if POS == "WR" else "te"
PLUS = "data/grades_%sp_games.csv" % TAG
STD = "data/grades_%s_games.csv" % TAG
OUT = "data/%s_predict.csv" % TAG
CHECKPOINTS = (6, 9, 12)
MIN_THROUGH = 25    # targets from week 1 to the checkpoint
MIN_AFTER = 20      # targets after the checkpoint
MIN_GAMES_AFTER = 3
if POS == "TE":
    MIN_THROUGH, MIN_AFTER = 18, 14
TARGETS = [("fppg", "Fantasy points per game, rest of season"), ("epa_target", "EPA per target, rest of season")]
# key, label, weight column, +1 higher is better / -1 lower is better, kind
STATS = [
    ("grade_std", "Standard grade", "targets", 1, "summary"),
    ("grade_plus", "Grade+ (Plus)", "targets", 1, "summary"),
    ("grade_l4", "Grade+ over his last four games", "targets", 1, "summary"),
    ("opp_grade", "Opportunity score", "targets", 1, "summary"),
    ("epa_t", "EPA per target (plain)", "targets", 1, "summary"),
    ("fp", "Fantasy points per game so far", "_one", 1, "summary"),
    ("adj_epa_t", "Opponent-adjusted EPA per target", "targets", 1, "graded"),
    ("qb_epa_t", "EPA per target above his quarterback's average", "targets", 1, "graded"),
    ("succ_t", "Success rate", "targets", 1, "graded"),
    ("cpoe_r", "Catch rate over expected", "targets", 1, "graded"),
    ("yacoe", "Yards after catch over expected", "receptions", 1, "graded"),
    ("expl_t", "Explosive catches (15+ yards)", "targets", 1, "graded"),
    ("sep", "Separation at the catch (Next Gen)", "targets", 1, "graded"),
    ("drop_rate", "Drop rate", "targets", -1, "graded"),
    ("co_catch", "Contested catch rate", "f_co", 1, "graded"),
    ("rbt_rate", "Broken tackles per catch", "receptions", 1, "graded"),
    ("tgt_share", "Share of team targets", "targets", 1, "context"),
    ("air_share", "Share of team air yards", "targets", 1, "context"),
    ("wopr", "WOPR", "targets", 1, "context"),
    ("deep_share", "Share of team deep targets", "targets", 1, "context"),
    ("rz_share", "Red-zone target share", "rz_t", 1, "context"),
    ("ez_share", "End-zone target share", "targets", 1, "context"),
    ("d3_share", "Third and fourth down target share", "d3_t", 1, "context"),
    ("snap_share", "Share of offensive snaps", "targets", 1, "context"),
    ("ps_rate", "Share of team dropbacks on the field", "targets", 1, "context"),
    ("tgt_ps", "Targets per pass snap", "targets", 1, "context"),
    ("routes", "Estimated routes run", "_one", 1, "context"),
    ("tprr", "Targets per estimated route", "routes", 1, "context"),
    ("yprr", "Yards per estimated route", "routes", 1, "context"),
    ("fdprr", "First downs per estimated route", "routes", 1, "context"),
    ("epa_pr", "EPA per estimated route", "routes", 1, "context"),
    ("fp_route", "Fantasy points per estimated route", "routes", 1, "context"),
    ("fp_tgt", "Fantasy points per target", "targets", 1, "context"),
    ("fpx_g", "Expected fantasy points per game", "_one", 1, "context"),
    ("fpoe", "Fantasy points over expected", "_one", 1, "context"),
    ("td_oe", "Touchdowns over expected", "_one", 1, "context"),
    ("adot", "Average depth of target", "targets", 1, "context"),
    ("deep_rate", "Share of targets 20+ yards downfield", "targets", 1, "context"),
    ("racr", "RACR (yards per air yard)", "targets", 1, "context"),
    ("ypt", "Yards per target", "targets", 1, "context"),
    ("td_t", "Touchdown rate per target", "targets", 1, "context"),
    ("fd_t", "First-down rate per target", "targets", 1, "context"),
    ("rating", "Passer rating when targeted", "targets", 1, "context"),
    ("expl20_t", "Catches of 20+ yards per target", "targets", 1, "context"),
    ("yac_rec", "Yards after catch per catch", "receptions", 1, "context"),
    ("ngs_yacoe", "Next Gen YAC above expectation", "receptions", 1, "context"),
    ("cushion", "Cushion at the snap", "targets", 1, "context"),
    ("co_rate", "Share of targets contested", "targets", 1, "context"),
    ("cat_rate", "Share of targets catchable", "targets", 1, "context"),
    ("epa_deep", "EPA per deep target", "deep_n", 1, "context"),
    ("epa_man", "EPA against man coverage", "man_n", 1, "context"),
    ("epa_zone", "EPA against zone coverage", "zone_n", 1, "context"),
    ("epa_press", "EPA when pressured", "pr_n", 1, "context"),
    ("epa_pa", "EPA off play action", "f_pa", 1, "context"),
    ("d3_epa", "EPA on 3rd and 4th down", "d3_t", 1, "context"),
    ("rz_epa", "Red-zone EPA per target", "rz_t", 1, "context"),
    ("lead_rate", "Share of targets while leading", "sd_n", 1, "context"),
    ("pen_100", "Penalties per 100 targets", "targets", -1, "context"),
]


def num(v):
    try:
        return float(v) if v not in ("", None) else None
    except ValueError:
        return None


def load():
    std = {}
    if os.path.exists(STD):
        for r in csv.DictReader(open(STD, encoding="utf-8")):
            std[(r["season"], r["week"], r["gsis_id"])] = num(r.get("grade"))
    games = []
    for r in csv.DictReader(open(PLUS, encoding="utf-8")):
        r = dict(r)
        r["grade_plus"] = r.get("grade")
        r["grade_std"] = std.get((r["season"], r["week"], r["gsis_id"]))
        r["_season"], r["_week"] = int(float(r["season"])), int(float(r["week"]))
        r["_one"] = 1
        games.append(r)
    return games


def wavg(rows, key, wkey):
    n = d = 0.0
    for r in rows:
        v, w = num(r.get(key)), num(r.get(wkey))
        if v is not None and w:
            n += v * w
            d += w
    return n / d if d else None


def corr(xs, ys):
    n = len(xs)
    if n < 8:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if not sx or not sy:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def main():
    if not os.path.exists(PLUS):
        print("No Plus grade file yet; run the grade workflow for this position first.")
        return
    games = load()
    by = defaultdict(list)
    for g in games:
        by[(g["_season"], g["gsis_id"])].append(g)
    have = set(games[0].keys()) if games else set()
    pairs = defaultdict(lambda: defaultdict(list))  # (target, stat) -> group -> [(x, y)]
    for (season, pl), L in by.items():
        for cp in CHECKPOINTS:
            first = [g for g in L if g["_week"] <= cp]
            after = [g for g in L if g["_week"] > cp]
            t1 = sum(num(g["targets"]) or 0 for g in first)
            t2 = sum(num(g["targets"]) or 0 for g in after)
            if t1 < MIN_THROUGH or t2 < MIN_AFTER or len(after) < MIN_GAMES_AFTER:
                continue
            ys = {"fppg": wavg(after, "fp", "_one"), "epa_target": wavg(after, "epa_t", "targets")}
            first_sorted = sorted(first, key=lambda g: g["_week"])
            for key, label, w, d, kind in STATS:
                if key == "grade_l4":
                    x = wavg(first_sorted[-4:], "grade_plus", "targets")
                else:
                    if key not in have and key not in ("grade_std", "grade_plus", "fp"):
                        continue
                    x = wavg(first, key, w)
                if x is None:
                    continue
                for tk, tlabel in TARGETS:
                    if ys[tk] is None:
                        continue
                    for grp in ("all", "week %d" % cp):
                        pairs[(tk, key)][grp].append((d * x, ys[tk]))
    rows = []
    for tk, tlabel in TARGETS:
        for key, label, w, d, kind in STATS:
            for grp in ("all", "week 6", "week 9", "week 12"):
                p = pairs[(tk, key)][grp]
                c = corr([a for a, b in p], [b for a, b in p])
                rows.append({"stat": key, "label": label, "kind": kind, "group": grp, "n": len(p), "corr": "" if c is None else round(c, 3), "target": tlabel})
    write_csv(OUT, rows, ["stat", "label", "kind", "group", "n", "corr", "target"])
    for tk, tlabel in TARGETS:
        show = sorted([r for r in rows if r["group"] == "all" and r["corr"] != "" and r["target"] == tlabel], key=lambda r: -r["corr"])
        print("Correlation with %s (all checkpoints, higher is better):" % tlabel.lower())
        for r in show:
            print("  %-52s %+.2f  (n=%d)" % (r["label"], r["corr"], r["n"]))


if __name__ == "__main__":
    main()

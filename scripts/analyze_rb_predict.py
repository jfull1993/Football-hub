"""Do the running back grades and stats predict anything? A check that uses only the grade files we already build; it downloads nothing.

For each season and each checkpoint week (6, 9 and 12) it takes every back with enough touches, computes each stat and each grade
from weeks 1 to the checkpoint (averaged over his games, weighted by carries, targets or touches as fits the stat), and compares it with
what he did in the weeks that followed. Two things are predicted:
  1. Fantasy points per game (PPR) over the rest of the regular season.
  2. EPA per touch over the rest of the regular season (carries and targets together).
The score for each stat is the correlation between the two across backs. Near 0 means the stat tells you nothing about the future,
0.3 is a useful signal and 0.5 is strong. The sign is flipped for stats where lower is better, so a positive number always means the
stat points the right way.

Expect usage (touch share, snap share, fantasy points so far) to beat skill stats for fantasy points: a back's role is steadier than how
efficiently he uses it. For EPA per touch, the skill stats get their fair test.

Rows overlap (the same back appears at three checkpoints and seasons share the same league), so treat the numbers as a guide to which
stats carry signal, not as exact measurements.

Writes data/rb_predict.csv"""
import csv
import math
import os
from collections import defaultdict

from fetch_context import write_csv

PLUS = "data/grades_rbp_games.csv"
STD = "data/grades_rb_games.csv"
OUT = "data/rb_predict.csv"
CHECKPOINTS = (6, 9, 12)
MIN_THROUGH = 60    # touches from week 1 to the checkpoint
MIN_AFTER = 40      # touches after the checkpoint
MIN_GAMES_AFTER = 3
TARGETS = [("fppg", "Fantasy points per game, rest of season"), ("epa_touch", "EPA per touch, rest of season")]
# key, label, weight column, +1 higher is better / -1 lower is better, kind
STATS = [
    ("grade_std", "Standard grade (overall)", "touches", 1, "summary"),
    ("grade_plus", "Grade+ (overall, Plus)", "touches", 1, "summary"),
    ("grade_l4", "Grade+ over his last four games", "touches", 1, "summary"),
    ("rush_grade", "Rushing grade (Plus)", "carries", 1, "summary"),
    ("rec_grade", "Receiving grade (Plus)", "targets", 1, "summary"),
    ("opp_grade", "Opportunity score", "touches", 1, "summary"),
    ("epa_touch", "EPA per touch (plain)", "touches", 1, "summary"),
    ("fp", "Fantasy points per game so far", "_one", 1, "summary"),
    ("epa_c", "EPA per carry", "carries", 1, "graded"),
    ("adj_epa_c", "Opponent-adjusted EPA per carry", "carries", 1, "graded"),
    ("succ_c", "Rushing success rate", "carries", 1, "graded"),
    ("expl_c", "Explosive runs (10+ yards)", "carries", 1, "graded"),
    ("stuff_c", "Stuff rate", "carries", -1, "graded"),
    ("fum_t", "Fumbles per touch", "touches", -1, "graded"),
    ("yoe", "Rush yards over expected (Next Gen)", "carries", 1, "graded"),
    ("yac_car", "Yards after contact per carry", "carries", 1, "graded"),
    ("bt_rate", "Broken tackles per carry", "carries", 1, "graded"),
    ("epa_t", "EPA per target", "targets", 1, "graded"),
    ("adj_epa_t", "Opponent-adjusted EPA per target", "targets", 1, "graded"),
    ("succ_t", "Receiving success rate", "targets", 1, "graded"),
    ("cpoe_r", "Catch rate over expected", "targets", 1, "graded"),
    ("yacoe", "Yards after catch over expected", "targets", 1, "graded"),
    ("expl_t", "Explosive catches (15+ yards)", "targets", 1, "graded"),
    ("drop_rate", "Drop rate", "targets", -1, "graded"),
    ("rbt_rate", "Broken tackles per catch", "targets", 1, "graded"),
    ("touch_share", "Share of team touches", "touches", 1, "context"),
    ("car_share", "Share of team carries", "carries", 1, "context"),
    ("tgt_share", "Share of team targets", "targets", 1, "context"),
    ("snap_share", "Share of offensive snaps", "touches", 1, "context"),
    ("rz_share", "Red zone share", "touches", 1, "context"),
    ("gl_share", "Goal line carry share", "carries", 1, "context"),
    ("fpx_g", "Expected fantasy points per game", "_one", 1, "context"),
    ("fpoe", "Fantasy points over expected", "_one", 1, "context"),
    ("td_oe", "Touchdowns over expected", "_one", 1, "context"),
    ("ypc", "Yards per carry", "carries", 1, "context"),
    ("bk_rate", "Breakaway rate (15+ yards)", "carries", 1, "context"),
    ("elusive_100", "Broken tackles per 100 touches", "touches", 1, "context"),
    ("stack_rate", "Share of carries into 8+ defenders (not flipped)", "carries", 1, "context"),
    ("epa_lt", "EPA against light boxes", "lt_n", 1, "context"),
    ("epa_st", "EPA against stacked boxes", "st_n", 1, "context"),
    ("epa_in", "EPA on inside runs", "in_n", 1, "context"),
    ("epa_ous", "EPA on outside runs", "ous_n", 1, "context"),
    ("d3_epa", "EPA on 3rd and 4th down carries", "d3_n", 1, "context"),
    ("sy_rate", "Short-yardage conversion", "sy_n", 1, "context"),
    ("gl_conv", "Goal-line touchdown rate", "gl_n", 1, "context"),
    ("rz_epa_c", "Red zone EPA per carry", "rzc_n", 1, "context"),
    ("adot", "Average depth of target", "targets", 1, "context"),
    ("lead_rate", "Share of carries while leading", "carries", 1, "context"),
    ("pen_100", "Penalties per 100 touches", "touches", -1, "context"),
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
        c, t = num(r.get("carries")) or 0, num(r.get("targets")) or 0
        ec, et = num(r.get("epa_c")), num(r.get("epa_t"))
        tot = (ec * c if ec is not None else 0.0) + (et * t if et is not None else 0.0)
        r["epa_touch"] = tot / (c + t) if (c + t) else None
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
        print("No Plus RB grade file yet; run Build RB grades first.")
        return
    games = load()
    by = defaultdict(list)
    for g in games:
        by[(g["_season"], g["gsis_id"])].append(g)
    have = set(games[0].keys()) if games else set()
    pairs = defaultdict(lambda: defaultdict(list))  # (target, stat) -> group -> [(x, y)]
    for (season, rb), L in by.items():
        for cp in CHECKPOINTS:
            first = [g for g in L if g["_week"] <= cp]
            after = [g for g in L if g["_week"] > cp]
            t1 = sum(num(g["touches"]) or 0 for g in first)
            t2 = sum(num(g["touches"]) or 0 for g in after)
            if t1 < MIN_THROUGH or t2 < MIN_AFTER or len(after) < MIN_GAMES_AFTER:
                continue
            ys = {"fppg": wavg(after, "fp", "_one"), "epa_touch": wavg(after, "epa_touch", "touches")}
            first_sorted = sorted(first, key=lambda g: g["_week"])
            for key, label, w, d, kind in STATS:
                if key == "grade_l4":
                    x = wavg(first_sorted[-4:], "grade_plus", "touches")
                else:
                    if key not in have and key not in ("grade_std", "grade_plus", "epa_touch", "fp"):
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

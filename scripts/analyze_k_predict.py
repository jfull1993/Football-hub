"""Do the kicker grades predict how a kicker does in the rest of the season?

For every kicker-season with enough kicks, each stat from the start of the season to week 6, 9 and 12 is compared with
what he did in the weeks that followed. A correlation near 0 means the stat says nothing about the future, about +0.30 is
a useful signal and +0.50 is strong. Kickers are mostly steady, but a season is only about 30 attempts, so low numbers
are expected and are worth knowing.

Also tests one carry-over idea: does last season's field goal result (over expected) predict this season's?

Reads data/grades_k_games.csv and data/grades_k_seasons.csv. Writes data/k_predict.csv, in the same layout the grades
page already reads for the other positions. Run as  python scripts/analyze_k_predict.py
"""
import csv
import math
import os
from collections import defaultdict

from fetch_context import write_csv

GAMES = "data/grades_k_games.csv"
SEASONS = "data/grades_k_seasons.csv"
OUT = "data/k_predict.csv"
CHECKPOINTS = (6, 9, 12)
MIN_THROUGH = 8        # field goal attempts before the checkpoint
MIN_AFTER = 6          # field goal attempts after it
MIN_GAMES_AFTER = 3
# key, label, where it is used
STATS = [
    ("grade", "Overall grade", "summary"),
    ("fg_oe", "Field goals over expected", "graded"),
    ("fg_long", "Long field goals (45+) over expected", "graded"),
    ("xp_oe", "Extra points vs the league", "graded"),
    ("ko_epa", "Kickoff EPA per kick", "graded"),
    ("grade_l4", "Overall grade, last four games", "summary"),
    ("fg_pct", "Field goal rate (plain)", "context"),
    ("avg_dist", "Average attempt distance", "context"),
    ("prev_fg_oe", "Last season's field goals over expected", "context"),
]
TARGETS = [
    ("fg_oe", "Field goals over expected, rest of season"),
    ("fg_pct", "Field goal rate, rest of season"),
    ("ko_epa", "Kickoff EPA per kick, rest of season"),
]


def num(v):
    try:
        return float(v) if v not in ("", None) else None
    except ValueError:
        return None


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


def wavg(rows, key, wkey):
    n = d = 0.0
    for r in rows:
        v, w = r.get(key), r.get(wkey)
        if v is not None and w:
            n += v * w
            d += w
    return n / d if d else None


def total(rows, key):
    return sum(r.get(key) or 0.0 for r in rows)


def load(path):
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            row = {k: (v if k in ("gsis_id", "name", "team", "opp", "game_id", "sample") else num(v)) for k, v in r.items()}
            out.append(row)
    return out


def stat_value(key, rows, prev):
    """The stat over a group of game rows (everything before the checkpoint)."""
    att = total(rows, "fg_att")
    if key == "grade":
        return wavg(rows, "grade", "fg_att")
    if key == "grade_l4":
        last = sorted(rows, key=lambda g: g["week"])[-4:]
        return wavg(last, "grade", "fg_att")
    if key == "fg_oe":
        return (total(rows, "fg_made") - total(rows, "fg_exp")) / att * 100 if att else None
    if key == "fg_long":
        la = total(rows, "long_att")
        return (total(rows, "long_made") - total(rows, "long_exp")) / la * 100 if la >= 3 else None
    if key == "xp_oe":
        return wavg(rows, "xp_oe", "xp_att")
    if key == "ko_epa":
        kn = total(rows, "ko_n")
        return total(rows, "ko_epa_sum") / kn if kn >= 10 else None
    if key == "fg_pct":
        return total(rows, "fg_made") / att if att else None
    if key == "avg_dist":
        return total(rows, "dist_sum") / att if att else None
    if key == "prev_fg_oe":
        return prev
    return None


def target_value(key, rows):
    att = total(rows, "fg_att")
    if key == "fg_oe":
        return (total(rows, "fg_made") - total(rows, "fg_exp")) / att * 100 if att else None
    if key == "fg_pct":
        return total(rows, "fg_made") / att if att else None
    if key == "ko_epa":
        kn = total(rows, "ko_n")
        return total(rows, "ko_epa_sum") / kn if kn >= 10 else None
    return None


def main():
    if not os.path.exists(GAMES) or not os.path.exists(SEASONS):
        print("No kicker grade files yet; run Build kicker grades first.")
        return
    games, seasons = load(GAMES), load(SEASONS)
    prev_oe = {}
    for s in seasons:
        if (s.get("fg_att") or 0) >= 15 and s.get("fg_oe") is not None:
            prev_oe[(int(s["season"]), s["gsis_id"])] = s["fg_oe"]
    by = defaultdict(list)
    for g in games:
        by[(int(g["season"]), g["gsis_id"])].append(g)
    pairs = defaultdict(lambda: defaultdict(list))  # (target, stat) -> group -> [(x, y)]
    for (season, pl), L in by.items():
        prev = prev_oe.get((season - 1, pl))
        for cp in CHECKPOINTS:
            first = [g for g in L if g["week"] <= cp]
            after = [g for g in L if g["week"] > cp]
            if total(first, "fg_att") < MIN_THROUGH or total(after, "fg_att") < MIN_AFTER or len(after) < MIN_GAMES_AFTER:
                continue
            ys = {tk: target_value(tk, after) for tk, _ in TARGETS}
            for key, label, kind in STATS:
                x = stat_value(key, first, prev)
                if x is None:
                    continue
                for tk, _ in TARGETS:
                    if ys[tk] is None:
                        continue
                    for grp in ("all", "week %d" % cp):
                        pairs[(tk, key)][grp].append((x, ys[tk]))
    rows = []
    for tk, tlabel in TARGETS:
        for key, label, kind in STATS:
            for grp in ("all", "week 6", "week 9", "week 12"):
                p = pairs[(tk, key)][grp]
                c = corr([a for a, b in p], [b for a, b in p])
                rows.append({"stat": key, "label": label, "kind": kind, "group": grp, "n": len(p), "corr": "" if c is None else round(c, 3), "target": tlabel})
    write_csv(OUT, rows, ["stat", "label", "kind", "group", "n", "corr", "target"])
    for tk, tlabel in TARGETS:
        show = sorted([r for r in rows if r["group"] == "all" and r["corr"] != "" and r["target"] == tlabel], key=lambda r: -r["corr"])
        print(tlabel)
        for r in show:
            print("   %+.2f  %-44s n=%d" % (r["corr"], r["label"], r["n"]))


if __name__ == "__main__":
    main()

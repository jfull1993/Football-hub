"""Do the defensive back grades predict how a player does in the rest of the season?

For every player-season with enough snaps, each stat from the start of the season to week 6, 9 and 12 is compared with what he did in the weeks that
followed (yards allowed per coverage snap, catch rate allowed, interceptions and passes defended per target, and run stop rate, all measured the same
way as in the grade). Stats where lower is better (yards allowed, catch rate, penalties) are flipped, so a positive number always means the stat points
the right way. A correlation near 0 means the stat says nothing about the future, about +0.30 is a useful signal and +0.50 is strong. Also tests whether
last season's grade predicts this season. Run once for cornerbacks and once for safeties.

Reads data/grades_cb_games.csv, data/grades_s_games.csv (and the matching seasons files). Writes data/cb_predict.csv and data/s_predict.csv, in the layout
the grades page already reads. Run as  python scripts/analyze_db_predict.py"""
import csv
import math
import os
from collections import defaultdict

from fetch_context import write_csv

GROUPS = {"CB": ("data/grades_cb_games.csv", "data/grades_cb_seasons.csv", "data/cb_predict.csv"),
          "S": ("data/grades_s_games.csv", "data/grades_s_seasons.csv", "data/s_predict.csv")}
CHECKPOINTS = (6, 9, 12)
MIN_THROUGH = 250       # defensive snaps before the checkpoint
MIN_AFTER = 250         # and after it
MIN_GAMES_AFTER = 3
MIN_PART = 50           # coverage or run snaps needed for a part to be measured
MIN_TGT = 8             # targets needed for a per-target part to be measured
# key, label, where it is used
STATS = [
    ("grade", "Overall grade", "summary"),
    ("grade_l4", "Overall grade, last four games", "summary"),
    ("cov_ys", "Yards allowed per coverage snap (lower is better)", "graded"),
    ("cov_ypt", "Yards allowed per target (lower is better)", "graded"),
    ("catch", "Catch rate allowed (lower is better)", "graded"),
    ("ball", "Interceptions and passes defended per target", "graded"),
    ("tackle_q", "Tackles not missed", "graded"),
    ("run_stop", "Run stops per run snap", "graded"),
    ("pen", "Coverage penalties per coverage snap (lower is better)", "graded"),
    ("rush", "Pressure rate", "graded"),
    ("tgt_rate", "Targets per coverage snap (lower is better)", "context"),
    ("prev_grade", "Last season's grade", "context"),
]
TARGETS = [
    ("cov_ys", "Yards allowed per coverage snap, rest of season"),
    ("catch", "Catch rate allowed, rest of season"),
    ("ball", "Interceptions and passes defended, rest of season"),
    ("run_stop", "Run stop rate, rest of season"),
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


def load(path):
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.append({k: (v if k in ("gsis_id", "name", "team", "opp", "game_id", "sample") else num(v)) for k, v in r.items()})
    return out


def total(rows, key):
    return sum(r.get(key) or 0.0 for r in rows)


def wavg(rows, key, wkey):
    n = d = 0.0
    for r in rows:
        v, w = r.get(key), r.get(wkey)
        if v is not None and w:
            n += v * w
            d += w
    return n / d if d else None


def stat(key, rows, prev):
    """A stat over a group of game rows, built the same way as the grade's own parts. Lower-is-better stats are returned flipped."""
    cov = total(rows, "cov_n") > 0
    cs, tg = total(rows, "cov_snaps"), total(rows, "tgt")
    if key == "grade":
        return wavg(rows, "grade", "def_snaps")
    if key == "grade_l4":
        return wavg(sorted(rows, key=lambda g: g["week"])[-4:], "grade", "def_snaps")
    if key == "cov_ys":
        return -total(rows, "cyd") / cs if cov and cs >= MIN_PART else None
    if key == "cov_ypt":
        return -total(rows, "cyd") / tg if cov and tg >= MIN_TGT else None
    if key == "catch":
        return -total(rows, "cmp") / tg if cov and tg >= MIN_TGT else None
    if key == "ball":
        return (total(rows, "ints") + total(rows, "pd")) / tg if cov and tg >= MIN_TGT else None
    if key == "tackle_q":
        ta = total(rows, "tk_att")
        return 1.0 - total(rows, "mt") / ta if ta >= 10 and total(rows, "prs_n") else None
    if key == "run_stop":
        return total(rows, "stop") / total(rows, "run_snaps") if total(rows, "run_snaps") >= MIN_PART else None
    if key == "pen":
        return -total(rows, "pen") / cs if cov and cs >= MIN_PART else None
    if key == "rush":
        return total(rows, "prs") / total(rows, "pr_p") if total(rows, "prs_n") and total(rows, "pr_p") >= MIN_PART else None
    if key == "tgt_rate":
        return -tg / cs if cov and cs >= MIN_PART else None
    if key == "prev_grade":
        return prev
    return None


def run(group, gpath, spath, out):
    if not (os.path.exists(gpath) and os.path.exists(spath)):
        print("%s: no grade files yet; run Build defensive back grades first." % group)
        return
    games, seasons = load(gpath), load(spath)
    prev = {}
    for s in seasons:
        if s.get("sample") == "full" and s.get("grade") is not None:
            prev[(int(s["season"]), s["gsis_id"])] = s["grade"]
    by = defaultdict(list)
    for g in games:
        by[(int(g["season"]), g["gsis_id"])].append(g)
    pairs = defaultdict(lambda: defaultdict(list))
    for (season, pl), L in by.items():
        pv = prev.get((season - 1, pl))
        for cp in CHECKPOINTS:
            first = [g for g in L if g["week"] <= cp]
            after = [g for g in L if g["week"] > cp]
            if total(first, "def_snaps") < MIN_THROUGH or total(after, "def_snaps") < MIN_AFTER or len(after) < MIN_GAMES_AFTER:
                continue
            ys = {tk: stat(tk, after, None) for tk, _ in TARGETS}
            for key, label, kind in STATS:
                x = stat(key, first, pv)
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
    write_csv(out, rows, ["stat", "label", "kind", "group", "n", "corr", "target"])
    for tk, tlabel in TARGETS:
        show = sorted([r for r in rows if r["group"] == "all" and r["corr"] != "" and r["target"] == tlabel], key=lambda r: -r["corr"])
        print("%s: %s" % (group, tlabel))
        for r in show:
            print("   %+.2f  %-36s n=%d" % (r["corr"], r["label"], r["n"]))


def main():
    for group, (g, s, o) in GROUPS.items():
        run(group, g, s, o)


if __name__ == "__main__":
    main()

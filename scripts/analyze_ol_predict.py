"""Do the offensive line grades and stats predict anything? A check that uses only the line grade file we already build; it downloads nothing.

For each season and each checkpoint week (6, 9 and 12) it takes every team's line, computes each stat and grade from weeks 1 to the checkpoint
(averaged over its games, weighted by dropbacks, rushes or plays as fits the stat), and compares it with what the line did in the weeks that followed.
Four things are predicted:
  1. Sack rate over the rest of the regular season (fewer is better).
  2. Quarterback hit rate, not counting sacks (fewer is better).
  3. EPA per dropback over the rest of the regular season.
  4. EPA per rush over the rest of the regular season.
The score for each stat is the correlation between the two across the 32 lines. Near 0 means the stat tells you nothing about the future,
0.3 is a useful signal and 0.5 is strong. The sign is flipped for stats where lower is better, and for the two targets where lower is better,
so a positive number always means the stat points the right way.

Sack rate is noisy from game to game, and a quarterback who holds the ball or runs a lot moves it as much as the line does, so expect small
numbers there and larger ones for the run game. The same lines appear at three checkpoints and across seasons, so treat the numbers as a guide
to which stats carry signal, not as exact measurements.

Writes data/olu_predict.csv. Run as  python scripts/analyze_ol_predict.py"""
import csv
import math
import os
from collections import defaultdict

from fetch_context import write_csv

GAMES = "data/grades_olu_games.csv"
OUT = "data/olu_predict.csv"
CHECKPOINTS = (6, 9, 12)
MIN_THROUGH = 200   # plays from week 1 to the checkpoint
MIN_AFTER = 120     # plays after the checkpoint
MIN_GAMES_AFTER = 3
# key, label, weight column, +1 higher is better / -1 lower is better, kind
STATS = [
    ("grade", "Overall line grade", "plays", 1, "summary"),
    ("pass_grade", "Pass blocking grade", "dropbacks", 1, "summary"),
    ("run_grade", "Run blocking grade", "rushes", 1, "summary"),
    ("grade_l4", "Overall line grade over its last four games", "plays", 1, "summary"),
    ("adj_sack", "Opponent-adjusted sack rate", "skn", -1, "graded"),
    ("adj_hit", "Opponent-adjusted QB hit rate", "htn", -1, "graded"),
    ("adj_press", "Opponent-adjusted pressure rate", "prn", -1, "graded"),
    ("adj_epa_db", "Opponent-adjusted EPA per dropback", "pen", 1, "graded"),
    ("adj_epa_r", "Opponent-adjusted EPA per rush", "ren", 1, "graded"),
    ("succ_r", "Rushing success rate", "rushes", 1, "graded"),
    ("expl_r", "Explosive runs (10+ yards)", "rushes", 1, "graded"),
    ("stuff_r", "Stuffed runs (0 or fewer yards)", "rushes", -1, "graded"),
    ("sack_rate", "Sack rate (plain)", "dropbacks", -1, "context"),
    ("hit_rate", "QB hit rate (plain)", "dropbacks", -1, "context"),
    ("press_raw", "Pressure rate (plain)", "pr_raw_n", -1, "context"),
    ("epa_db", "EPA per dropback (plain)", "dropbacks", 1, "context"),
    ("epa_r", "EPA per rush (plain)", "rushes", 1, "context"),
    ("ypc", "Yards per rush", "rushes", 1, "context"),
    ("ttt", "Time to throw", "tt_n", -1, "context"),
    ("pa_rate", "Play-action rate", "pa_n", 1, "context"),
    ("blitz_rate", "Blitz rate faced", "nb_n", -1, "context"),
    ("power", "Conversion rate on third and fourth and 2 or less (runs)", "pw_n", 1, "context"),
    ("box8_rate", "Share of rushes into 8+ defenders", "bx_n", -1, "context"),
    ("pen_100", "Line penalties per 100 plays", "plays", -1, "context"),
    ("cont", "Continuity (starters kept from the last game)", "cont_n", 1, "context"),
    ("epa_left", "EPA per rush to the left", "rl_n", 1, "context"),
    ("epa_mid", "EPA per rush up the middle", "rm_n", 1, "context"),
    ("epa_right", "EPA per rush to the right", "rr_n", 1, "context"),
]
# key, label, outcome column, weight column, +1 if higher is better, -1 if lower is better, minimum weight after
TARGETS = [("sack", "Sack rate, rest of season (fewer is better)", "sack_rate", "dropbacks", -1),
           ("hit", "QB hit rate, rest of season (fewer is better)", "hit_rate", "dropbacks", -1),
           ("epadb", "EPA per dropback, rest of season", "epa_db", "dropbacks", 1),
           ("epar", "EPA per rush, rest of season", "epa_r", "rushes", 1)]


def num(v):
    try:
        return None if v in (None, "") else float(v)
    except ValueError:
        return None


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
    if not os.path.exists(GAMES):
        print("No line grade file yet; run the Build OL grades workflow first.")
        return
    games = []
    for r in csv.DictReader(open(GAMES, encoding="utf-8")):
        r = dict(r)
        r["_season"], r["_week"] = int(float(r["season"])), int(float(r["week"]))
        games.append(r)
    by = defaultdict(list)
    for g in games:
        by[(g["_season"], g["gsis_id"])].append(g)
    have = set(games[0].keys()) if games else set()
    pairs = defaultdict(lambda: defaultdict(list))  # (target, stat) -> group -> [(x, y)]
    for (season, team), L in by.items():
        for cp in CHECKPOINTS:
            first = [g for g in L if g["_week"] <= cp]
            after = [g for g in L if g["_week"] > cp]
            p1 = sum(num(g["plays"]) or 0 for g in first)
            p2 = sum(num(g["plays"]) or 0 for g in after)
            if p1 < MIN_THROUGH or p2 < MIN_AFTER or len(after) < MIN_GAMES_AFTER:
                continue
            ys = {tk: wavg(after, col, w) for tk, label, col, w, d in TARGETS}
            first_sorted = sorted(first, key=lambda g: g["_week"])
            for key, label, w, d, kind in STATS:
                if key == "grade_l4":
                    x = wavg(first_sorted[-4:], "grade", "plays")
                else:
                    if key not in have:
                        continue
                    x = wavg(first, key, w)
                if x is None:
                    continue
                for tk, tlabel, col, tw, td_ in TARGETS:
                    if ys[tk] is None:
                        continue
                    for grp in ("all", "week %d" % cp):
                        pairs[(tk, key)][grp].append((d * x, td_ * ys[tk]))
    rows = []
    for tk, tlabel, col, tw, td_ in TARGETS:
        for key, label, w, d, kind in STATS:
            for grp in ("all", "week 6", "week 9", "week 12"):
                p = pairs[(tk, key)][grp]
                c = corr([a for a, b in p], [b for a, b in p])
                rows.append({"stat": key, "label": label, "kind": kind, "group": grp, "n": len(p), "corr": "" if c is None else round(c, 3), "target": tlabel})
    write_csv(OUT, rows, ["stat", "label", "kind", "group", "n", "corr", "target"])
    for tk, tlabel, col, tw, td_ in TARGETS:
        show = sorted([r for r in rows if r["group"] == "all" and r["corr"] != "" and r["target"] == tlabel], key=lambda r: -r["corr"])
        print("Correlation with %s (all checkpoints, higher is better):" % tlabel.lower())
        for r in show:
            print("  %-56s %+.2f  (n=%d)" % (r["label"], r["corr"], r["n"]))


if __name__ == "__main__":
    main()

"""Do the matchup edges on the Matchups pages point the right way? A check that uses only the grade files we already build; it downloads nothing.

For every past game from week 4 on, it rebuilds the edge the way the Matchups page shows it, using only what was known before that game:
  - the player's grade is his average over his earlier games that season (weighted by his usage),
  - the defense's grade is built from what it allowed in its earlier games that season: opponent-adjusted EPA allowed (per dropback, per
    carry or per target), set against the other defenses and stretched onto the same 60-is-average scale (12 points per standard deviation),
  - edge = player grade minus defense grade. 10 or more favors the offense, -10 or less favors the defense, anything between is close.
Then it checks what the player did in that game compared with his own average over his earlier games that season (fantasy points,
passing, rushing or receiving yards). If the edge works, players in "favors the offense" games should beat their own average more often
than players in "favors the defense" games.

Notes on reading it:
  - The defense grade here is simpler than the one on the page (it uses adjusted EPA allowed only, because that is the largest piece and
    the only piece the game files let us rebuild without peeking at later weeks). Treat the result as a test of the idea, not of every digit.
  - Only players with a real role that game are counted (for example 3+ targets for a receiver), and only after 3 earlier games.
  - A player's own average is a rough baseline, so even a perfect edge shows up as a small shift. "avg_diff" is in yards or fantasy points,
    "pct_above" is the share of games above his own average, "se" is the standard error of avg_diff. Compare the two outer buckets: a gap
    bigger than about twice the combined se is worth believing.

Writes data/matchup_accuracy.csv with columns position, metric, bucket (1 favors the offense, 0 close, -1 favors the defense), n,
avg_diff, pct_above, se. Run as  python scripts/analyze_matchup_edges.py"""
import csv
import math
import os
from collections import defaultdict

from fetch_context import write_csv

OUT = "data/matchup_accuracy.csv"
FIRST_WEEK = 4
LAST_WEEK = 18
MIN_PRIOR_GAMES = 3
MIN_TEAMS = 16
MIN_DEF_GAMES = 3
EDGE = 10

# position, file, grade column, usage column, minimum usage in a game, adjusted EPA column for the defense, minimum defense usage,
# [(label, outcome column)]
SPECS = [
    ("QB", "data/grades_qbp_games.csv", "grade", "dropbacks", 20, "adj_epa_db", 100,
     [("Fantasy points over his own average", "fp_g"), ("Passing yards over his own average", "yards")]),
    ("RB", "data/grades_rbp_games.csv", "rush_grade", "carries", 6, "adj_epa_c", 60,
     [("Rushing yards over his own average (run edge)", "rush_yards")]),
    ("RB", "data/grades_rbp_games.csv", "rec_grade", "targets", 2, "adj_epa_t", 15,
     [("Receiving yards over his own average (pass edge)", "rec_yards")]),
    ("WR", "data/grades_wrp_games.csv", "grade", "targets", 3, "adj_epa_t", 60,
     [("Receiving yards over his own average", "rec_yards"), ("Fantasy points over his own average", "fp")]),
    ("TE", "data/grades_tep_games.csv", "grade", "targets", 2, "adj_epa_t", 30,
     [("Receiving yards over his own average", "rec_yards"), ("Fantasy points over his own average", "fp")]),
]


def num(v):
    try:
        return float(v) if v not in ("", None) else None
    except ValueError:
        return None


def load(path):
    rows = []
    for r in csv.DictReader(open(path, encoding="utf-8")):
        s, w = num(r.get("season")), num(r.get("week"))
        if s is None or w is None:
            continue
        r["_s"], r["_w"] = int(s), int(w)
        rows.append(r)
    return rows


def defense_grades(rows, season, week, epacol, usecol, min_use):
    """Defense grade (higher is a better defense) for every team using only games before `week` of `season`."""
    tot = defaultdict(lambda: [0.0, 0.0, set()])
    for r in rows:
        if r["_s"] != season or r["_w"] >= week:
            continue
        e, u = num(r.get(epacol)), num(r.get(usecol))
        if e is None or not u or not r.get("opp"):
            continue
        t = tot[r["opp"]]
        t[0] += e * u
        t[1] += u
        t[2].add(r["_w"])
    stat = {t: v[0] / v[1] for t, v in tot.items() if v[1] >= min_use and len(v[2]) >= MIN_DEF_GAMES}
    if len(stat) < MIN_TEAMS:
        return {}
    vals = list(stat.values())
    m = sum(vals) / len(vals)
    sd = math.sqrt(sum((x - m) ** 2 for x in vals) / len(vals))
    if not sd:
        return {}
    return {t: max(20.0, min(99.0, round(60 - 12 * (x - m) / sd))) for t, x in stat.items()}


def mean_se(xs):
    n = len(xs)
    if not n:
        return None, None
    m = sum(xs) / n
    if n < 2:
        return m, None
    var = sum((x - m) ** 2 for x in xs) / (n - 1)
    return m, math.sqrt(var / n)


def run_spec(spec):
    pos, path, gcol, ucol, min_use, epacol, min_def, outcomes = spec
    if not os.path.exists(path):
        print("  %s: %s not found, skipped" % (pos, path))
        return []
    rows = load(path)
    by_player = defaultdict(list)
    for r in rows:
        by_player[(r["_s"], r["gsis_id"])].append(r)
    seasons = sorted(set(r["_s"] for r in rows))
    cache = {}
    results = {lab: {1: [], 0: [], -1: []} for lab, _ in outcomes}
    pairs = {lab: ([], []) for lab, _ in outcomes}
    for (season, pid), games in by_player.items():
        games.sort(key=lambda g: g["_w"])
        for g in games:
            w = g["_w"]
            if w < FIRST_WEEK or w > LAST_WEEK:
                continue
            u = num(g.get(ucol))
            if u is None or u < min_use:
                continue
            prior = [p for p in games if p["_w"] < w and (num(p.get(ucol)) or 0) >= min_use]
            if len(prior) < MIN_PRIOR_GAMES:
                continue
            key = (season, w)
            if key not in cache:
                cache[key] = defense_grades(rows, season, w, epacol, ucol, min_def)
            dg = cache[key].get(g.get("opp"))
            if dg is None:
                continue
            n = d = 0.0
            for p in prior:
                gv, uv = num(p.get(gcol)), num(p.get(ucol))
                if gv is not None and uv:
                    n += gv * uv
                    d += uv
            if not d:
                continue
            edge = n / d - dg
            bucket = 1 if edge >= EDGE else -1 if edge <= -EDGE else 0
            for lab, col in outcomes:
                y = num(g.get(col))
                base = [num(p.get(col)) for p in prior]
                base = [b for b in base if b is not None]
                if y is None or len(base) < MIN_PRIOR_GAMES:
                    continue
                diff = y - sum(base) / len(base)
                results[lab][bucket].append(diff)
                pairs[lab][0].append(edge)
                pairs[lab][1].append(diff)
    out = []
    print("%s (%s to %s):" % (pos, seasons[0] if seasons else "-", seasons[-1] if seasons else "-"))
    for lab, _ in outcomes:
        line = []
        for b, name in ((1, "favors offense"), (0, "close"), (-1, "favors defense")):
            xs = results[lab][b]
            m, se = mean_se(xs)
            above = sum(1 for x in xs if x > 0) / len(xs) if xs else None
            out.append({"position": pos, "metric": lab, "bucket": b, "n": len(xs), "avg_diff": "" if m is None else round(m, 2),
                        "pct_above": "" if above is None else round(above, 3), "se": "" if se is None else round(se, 2)})
            line.append("%s n=%d avg %s, above own avg %s" % (name, len(xs), "-" if m is None else "%+.1f" % m, "-" if above is None else "%.0f%%" % (above * 100)))
        ex, ey = pairs[lab]
        c = None
        if len(ex) > 20:
            mx, my = sum(ex) / len(ex), sum(ey) / len(ey)
            sx = math.sqrt(sum((x - mx) ** 2 for x in ex))
            sy = math.sqrt(sum((y - my) ** 2 for y in ey))
            c = sum((x - mx) * (y - my) for x, y in zip(ex, ey)) / (sx * sy) if sx and sy else None
        print("  %s" % lab)
        for l in line:
            print("    " + l)
        print("    correlation of edge with the difference: %s" % ("-" if c is None else "%+.3f" % c))
    return out


def main():
    all_rows = []
    for spec in SPECS:
        all_rows.extend(run_spec(spec))
    write_csv(OUT, all_rows, ["position", "metric", "bucket", "n", "avg_diff", "pct_above", "se"])


if __name__ == "__main__":
    main()

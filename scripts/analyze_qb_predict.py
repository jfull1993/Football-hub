"""Do the quarterback grades predict anything? A check that uses only the grade files we already build; it downloads nothing.

For each season and each checkpoint week (6, 9 and 12) it takes every quarterback with enough dropbacks, computes each stat and
each grade from weeks 1 to the checkpoint (averaged over his games, weighted by the right volume), and compares it with what
he did in the weeks that followed: EPA per dropback over the rest of the regular season. The score for each stat is the
correlation between the two across quarterbacks. A correlation near 0 means it tells you nothing about the future; 0.3 is a
useful signal; 0.5 is strong. The sign is flipped for stats where lower is better, so a positive number always means the
stat points the right way.

Rows overlap (the same quarterback appears at three checkpoints and seasons share the same league), so treat the numbers as a
guide to which stats carry signal, not as exact measurements.

Also tested: a last-four-games Grade+, and career-blended versions of Grade+ that mix his season so far with his previous two seasons
(the lighter the blend, the more weight on this season). The page uses the same blend.

Writes data/qb_predict.csv"""
import csv
import math
import os
from collections import defaultdict

from fetch_context import write_csv

PLUS = "data/grades_qbp_games.csv"
PLUS_SEASONS = "data/grades_qbp_seasons.csv"
STD = "data/grades_qb_games.csv"
OUT = "data/qb_predict.csv"
CHECKPOINTS = (6, 9, 12)
MIN_THROUGH = 100   # dropbacks from week 1 to the checkpoint
MIN_AFTER = 80      # dropbacks after the checkpoint
PRIOR_PAD = 150     # dropbacks of league-average play mixed into his previous seasons
PRIOR_DECAY = 0.6   # the season before last counts this much as last season
BLENDS = {"blend_150": 150, "blend_300": 300, "blend_600": 600}
GRADED = {"adj_epa_db", "cpoe", "success", "rush_epa_db", "sack_rate", "qbf_rate", "p2s_rate", "to_rate", "iw_rate", "bad_rate", "catch_rate", "expl_rate"}
# key, label, weight column, +1 higher is better / -1 lower is better, kind
STATS = [
    ("epa_db", "EPA per dropback (plain)", "dropbacks", 1, "summary"),
    ("adj_epa_db", "Opponent-adjusted EPA per dropback", "dropbacks", 1, "summary"),
    ("grade_std", "Standard grade", "dropbacks", 1, "summary"),
    ("grade_plus", "Grade+ (Plus grade)", "dropbacks", 1, "summary"),
    ("cpoe", "Completion over expected", "attempts", 1, "graded"),
    ("success", "Success rate", "dropbacks", 1, "graded"),
    ("rush_epa_db", "Rushing EPA per dropback", "dropbacks", 1, "graded"),
    ("sack_rate", "Sack rate", "dropbacks", -1, "graded"),
    ("qbf_rate", "QB-fault sack rate", "dropbacks", -1, "graded"),
    ("p2s_rate", "Pressure-to-sack rate", "dropbacks", -1, "graded"),
    ("to_rate", "Turnover rate", "dropbacks", -1, "graded"),
    ("iw_rate", "Interception-worthy rate", "attempts", -1, "graded"),
    ("bad_rate", "Bad-throw rate", "attempts", -1, "graded"),
    ("catch_rate", "Catchable-ball rate", "attempts", 1, "graded"),
    ("expl_rate", "Explosive completions", "attempts", 1, "graded"),
    ("grade_l4", "Grade+ over his last four games", "dropbacks", 1, "summary"),
    ("blend_150", "Career-blended Grade+ (light: 150)", "dropbacks", 1, "summary"),
    ("blend_300", "Career-blended Grade+ (medium: 300)", "dropbacks", 1, "summary"),
    ("blend_600", "Career-blended Grade+ (heavy: 600)", "dropbacks", 1, "summary"),
    ("hit_rate", "Hit or sack rate", "dropbacks", -1, "context"),
    ("epa_pa", "EPA with play-action", "pa_n", 1, "context"),
    ("epa_npa", "EPA without play-action", "npa_n", 1, "context"),
    ("epa_sg", "EPA from shotgun", "sg_n", 1, "context"),
    ("epa_uc", "EPA under center", "uc_n", 1, "context"),
    ("epa_oo", "EPA out of the pocket", "oo_n", 1, "context"),
    ("epa_pk", "EPA from the pocket", "pk_n", 1, "context"),
    ("epa_prs", "EPA under pressure", "prs_n", 1, "context"),
    ("epa_cln", "EPA with a clean pocket", "cln_n", 1, "context"),
    ("epa_man", "EPA against man coverage", "man_n", 1, "context"),
    ("epa_zone", "EPA against zone coverage", "zone_n", 1, "context"),
    ("line_sack_rate", "Sacks that were not his fault", "dropbacks", -1, "context"),
    ("rec_sep", "Receiver separation", "dropbacks", 1, "context"),
    ("rec_yacoe", "Receiver yards after catch over expected", "dropbacks", 1, "context"),
    ("press_rate", "Pressure rate", "dropbacks", -1, "context"),
    ("epa_blitz", "EPA against the blitz", "bl_n", 1, "context"),
    ("epa_noblitz", "EPA without a blitz", "nb_n", 1, "context"),
    ("third_epa", "Third and fourth down EPA", "third_n", 1, "context"),
    ("rz_epa", "Red zone EPA", "rz_n", 1, "context"),
    ("wpa_100", "Win probability added", "dropbacks", 1, "context"),
    ("air_epa", "Air EPA per completion", "completions", 1, "context"),
    ("yac_epa", "YAC EPA per completion", "completions", 1, "context"),
    ("epa_short", "EPA on short throws", "sh_n", 1, "context"),
    ("epa_mid", "EPA on middle throws", "md_n", 1, "context"),
    ("epa_deep", "EPA on deep throws", "dp_n", 1, "context"),
    ("fpoe", "Fantasy points over expected", "dropbacks", 1, "context"),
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
        games.append(r)
    return games


def prior_grades():
    """(season, gsis_id) -> (his previous seasons blended into one grade, using last season fully and the one before at PRIOR_DECAY)."""
    seas = defaultdict(dict)
    if os.path.exists(PLUS_SEASONS):
        for r in csv.DictReader(open(PLUS_SEASONS, encoding="utf-8")):
            g, db = num(r.get("grade")), num(r.get("dropbacks"))
            if g is not None and db and db >= 100:
                seas[r["gsis_id"]][int(float(r["season"]))] = (g, db)
    return seas


def prior_for(seas, qb, season):
    num_, den = 0.0, 0.0
    for back, wt in ((1, 1.0), (2, PRIOR_DECAY)):
        v = seas.get(qb, {}).get(season - back)
        if v:
            num_ += v[0] * v[1] * wt
            den += v[1] * wt
    return (num_ + PRIOR_PAD * 60) / (den + PRIOR_PAD)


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
        print("No Plus grade file yet; run Build QB grades plus first.")
        return
    games = load()
    by = defaultdict(list)
    for g in games:
        by[(g["_season"], g["gsis_id"])].append(g)
    seas = prior_grades()
    pairs = defaultdict(lambda: defaultdict(list))  # stat -> group -> [(x, y)]
    for (season, qb), L in by.items():
        for cp in CHECKPOINTS:
            first = [g for g in L if g["_week"] <= cp]
            after = [g for g in L if g["_week"] > cp]
            db1 = sum(num(g["dropbacks"]) or 0 for g in first)
            db2 = sum(num(g["dropbacks"]) or 0 for g in after)
            if db1 < MIN_THROUGH or db2 < MIN_AFTER:
                continue
            y = wavg(after, "epa_db", "dropbacks")
            if y is None:
                continue
            first_sorted = sorted(first, key=lambda g: g["_week"])
            for key, label, w, d, kind in STATS:
                if key in BLENDS:
                    gp = wavg(first, "grade_plus", "dropbacks")
                    x = None if gp is None else (gp * db1 + BLENDS[key] * prior_for(seas, qb, season)) / (db1 + BLENDS[key])
                elif key == "grade_l4":
                    x = wavg(first_sorted[-4:], "grade_plus", "dropbacks")
                else:
                    if key not in L[0] and key not in ("grade_std", "grade_plus"):
                        continue
                    x = wavg(first, key, w)
                if x is None:
                    continue
                for grp in ("all", "week %d" % cp):
                    pairs[key][grp].append((d * x, y))
    rows = []
    for key, label, w, d, kind in STATS:
        for grp in ("all", "week 6", "week 9", "week 12"):
            p = pairs[key][grp]
            c = corr([a for a, b in p], [b for a, b in p])
            rows.append({"stat": key, "label": label, "kind": kind, "group": grp, "n": len(p), "corr": "" if c is None else round(c, 3)})
    write_csv(OUT, rows, ["stat", "label", "kind", "group", "n", "corr"])
    show = sorted([r for r in rows if r["group"] == "all" and r["corr"] != ""], key=lambda r: -r["corr"])
    print("Correlation with rest-of-season EPA per dropback (all checkpoints, higher is better):")
    for r in show:
        print("  %-42s %+.2f  (n=%d)" % (r["label"], r["corr"], r["n"]))


if __name__ == "__main__":
    main()

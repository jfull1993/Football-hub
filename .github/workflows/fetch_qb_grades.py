"""Our own quarterback grades, built from free nflverse play-by-play. Rebuilt each run; changes nothing else in the hub.

Writes:
  data/grades_qb_games.csv    one row per quarterback per game
  data/grades_qb_seasons.csv  one row per quarterback per season (with rank)

How a grade is made. For every dropback (passes, sacks and scrambles, not spikes or kneel-downs) we measure six things:
  EPA per dropback      points the drive gained or lost on each dropback (the main measure, 40 percent)
  Completion over exp.  completion rate above what the throw's difficulty predicts (20 percent)
  Success rate          share of dropbacks that kept the offense on schedule (15 percent)
  Sack rate             sacks per dropback, lower is better (10 percent)
  Turnover rate         interceptions plus lost fumbles per dropback, lower is better (10 percent)
  Explosive rate        completions of 20+ yards per attempt (5 percent)
Each is turned into a score against all quarterbacks at that level (games with 15+ dropbacks, seasons with 150+). The six
scores are combined with the weights above, and the total is stretched onto a 0-100 scale where 60 is average, 72 is one
standard deviation better than average and 84 is two. Grades with fewer dropbacks than that cutoff are shown but flagged
'small', because they move a lot from luck.

These are results-based grades: they cannot tell how much was the quarterback and how much was his line, receivers or play
calling. The sack and turnover parts are partly his and partly not."""
import csv
import io
import math
import os
import sys
from collections import Counter, defaultdict

from fetch_context import PBP_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

OUT_GAMES = "data/grades_qb_games.csv"
OUT_SEASONS = "data/grades_qb_seasons.csv"
MIN_GAME = 15
MIN_SEASON = 150
# metric -> (weight, +1 if higher is better, -1 if lower is better)
METRICS = {"epa_db": (0.40, 1), "cpoe": (0.20, 1), "success": (0.15, 1), "sack_rate": (0.10, -1), "to_rate": (0.10, -1), "expl_rate": (0.05, 1)}
SHORT = {"epa_db": "g_epa", "cpoe": "g_cpoe", "success": "g_succ", "sack_rate": "g_sack", "to_rate": "g_to", "expl_rate": "g_expl"}
BASE = ["season", "gsis_id", "name", "team", "dropbacks", "attempts", "completions", "yards", "tds", "ints", "sacks",
        "epa_db", "cpoe", "success", "sack_rate", "to_rate", "expl_rate"]
GAME_COLS = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"] + BASE[4:] + list(SHORT.values()) + ["grade", "sample"]
SEASON_COLS = BASE[:4] + ["games"] + BASE[4:] + list(SHORT.values()) + ["grade", "rank", "sample"]


def process(text, games):
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
            continue
        if row.get("qb_dropback") != "1" or row.get("qb_spike") == "1" or row.get("qb_kneel") == "1" or row.get("two_point_attempt") == "1":
            continue
        epa = to_float(row.get("epa"))
        qb = row.get("passer_player_id") or row.get("rusher_player_id") or ""
        if epa is None or not qb:
            continue
        key = (int(float(row["season"])), int(float(row["week"])), row["game_id"], qb)
        c = games[key]
        c["name"] = row.get("passer_player_name") or row.get("rusher_player_name") or c.get("name") or qb
        c["team"] = norm_team(row.get("posteam") or "")
        c["opp"] = norm_team(row.get("defteam") or "")
        c["dropbacks"] += 1
        c["epa"] += epa
        c["success"] += 1 if row.get("success") == "1" else 0
        sack = row.get("sack") == "1"
        c["sacks"] += 1 if sack else 0
        if row.get("pass_attempt") == "1" and not sack:
            c["attempts"] += 1
            yds = to_float(row.get("yards_gained")) or 0.0
            if row.get("complete_pass") == "1":
                c["completions"] += 1
                c["yards"] += yds
                if yds >= 20:
                    c["expl"] += 1
            if row.get("pass_touchdown") == "1":
                c["tds"] += 1
            if row.get("interception") == "1":
                c["ints"] += 1
            cp = to_float(row.get("cpoe"))
            if cp is not None:
                c["cpoe_sum"] += cp
                c["cpoe_n"] += 1
        if row.get("fumble_lost") == "1" and (row.get("fumbled_1_player_id") or qb) == qb:
            c["fum"] += 1


def metrics(c):
    db = c["dropbacks"]
    return {"dropbacks": db, "attempts": c["attempts"], "completions": c["completions"], "yards": int(c["yards"]), "tds": c["tds"],
            "ints": c["ints"], "sacks": c["sacks"],
            "epa_db": c["epa"] / db if db else 0.0,
            "cpoe": c["cpoe_sum"] / c["cpoe_n"] if c["cpoe_n"] else 0.0,
            "success": c["success"] / db if db else 0.0,
            "sack_rate": c["sacks"] / db if db else 0.0,
            "to_rate": (c["ints"] + c["fum"]) / db if db else 0.0,
            "expl_rate": c["expl"] / c["attempts"] if c["attempts"] else 0.0}


def spread(vals):
    n = len(vals)
    m = sum(vals) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / max(n - 1, 1))
    return m, sd or 1.0


def to_grade(z):
    return max(20, min(99, round(60 + 12 * z)))


def grade_rows(rows, minimum):
    """rows: list of metric dicts. Adds component grades, grade and sample in place."""
    ref = [r for r in rows if r["dropbacks"] >= minimum] or rows
    stats = {m: spread([r[m] for r in ref]) for m in METRICS}

    def comp(r):
        return sum(w * d * (r[m] - stats[m][0]) / stats[m][1] for m, (w, d) in METRICS.items())
    cm, csd = spread([comp(r) for r in ref])
    for r in rows:
        for m, (w, d) in METRICS.items():
            r[SHORT[m]] = to_grade(d * (r[m] - stats[m][0]) / stats[m][1])
        r["grade"] = to_grade((comp(r) - cm) / csd)
        r["sample"] = "full" if r["dropbacks"] >= minimum else "small"


def rounded(r):
    for k in ("epa_db", "cpoe", "success", "sack_rate", "to_rate", "expl_rate"):
        r[k] = round(r[k], 4 if k != "cpoe" else 2)
    return r


def main():
    this = current_season()
    games = defaultdict(Counter)
    for y in range(this - YEARS_BACK, this + 1):
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        process(text, games)
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing files untouched.")
        sys.exit(1)

    game_rows = []
    for (season, week, gid, qb), c in games.items():
        r = metrics(c)
        r.update({"season": season, "week": week, "game_id": gid, "gsis_id": qb, "name": c["name"], "team": c["team"], "opp": c["opp"]})
        game_rows.append(r)
    grade_rows(game_rows, MIN_GAME)
    game_rows.sort(key=lambda r: (r["season"], r["week"], r["team"]), reverse=True)

    by_qb = defaultdict(lambda: defaultdict(Counter))
    teams = defaultdict(Counter)
    names = {}
    n_games = Counter()
    for (season, week, gid, qb), c in games.items():
        tot = by_qb[(season, qb)]["t"]
        for k, v in c.items():
            if isinstance(v, (int, float)):
                tot[k] += v
        teams[(season, qb)][c["team"]] += c["dropbacks"]
        names[(season, qb)] = c["name"]
        n_games[(season, qb)] += 1
    season_rows = []
    for (season, qb), d in by_qb.items():
        r = metrics(d["t"])
        r.update({"season": season, "gsis_id": qb, "name": names[(season, qb)], "team": teams[(season, qb)].most_common(1)[0][0], "games": n_games[(season, qb)]})
        season_rows.append(r)
    out_seasons = []
    for season in sorted({r["season"] for r in season_rows}, reverse=True):
        rs = [r for r in season_rows if r["season"] == season]
        grade_rows(rs, MIN_SEASON)
        rs.sort(key=lambda r: (r["sample"] != "full", -r["grade"], -r["epa_db"]))
        for i, r in enumerate(rs):
            r["rank"] = i + 1 if r["sample"] == "full" else ""
        out_seasons += rs
    write_csv(OUT_GAMES, [rounded(r) for r in game_rows], GAME_COLS)
    write_csv(OUT_SEASONS, [rounded(r) for r in out_seasons], SEASON_COLS)
    latest = [r for r in out_seasons if r["season"] == max(x["season"] for x in out_seasons) and r["sample"] == "full"][:5]
    print("Top of this season:", ", ".join("%s %d" % (r["name"], r["grade"]) for r in latest))


if __name__ == "__main__":
    main()

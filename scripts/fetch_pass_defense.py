"""Pass defense grades for every team, built from the free nflverse play-by-play. Rebuilt each run; changes nothing else in the hub.

Writes data/grades_def_seasons.csv: one row per team per season, with a grade, a rank, and the same grade over the last four games.

How a grade is made. Every dropback against the defense (passes, sacks and scrambles) is measured on seven things:
  Opponent-adjusted EPA allowed  points the offense gained per dropback, moved up or down by how good the offenses faced have been
                                 (garbage time, win probability under 5% or over 95%, is left out)           45 percent
  Success rate allowed           share of dropbacks that kept the offense on schedule                         15
  Sack rate                      sacks per dropback (higher is better)                                         8
  Quarterback hit rate           sacks plus hits per dropback (higher is better)                               7
  Completion over expected       how much the quarterback beat the expected completion rate against them      10
  Explosive rate allowed         completions of 20+ yards per attempt                                         10
  Interception rate              interceptions per attempt (higher is better)                                  5
Each is compared with the other 31 defenses that season, combined with those weights, and stretched onto a 0-100 scale where 60 is average,
72 is one standard deviation better and 84 is two. Higher is a better defense.

Shown for context but not graded: blitz rate (FTN charting), pressure rate and man-coverage rate (nflverse participation, when the season has it),
and EPA allowed against man and against zone. These are results-based grades: a defense's number also reflects its own offense (time of possession,
leads) and its injuries."""
import statistics
import sys
from collections import Counter, defaultdict
import csv
import io

import fetch_qb_grades as base
import fetch_qb_plus as plus
from fetch_context import PBP_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

OUT = "data/grades_def_seasons.csv"
MIN_SEASON = 150
MIN_L4 = 80
SHRINK = 100
# metric -> (weight, +1 higher is better / -1 lower is better, component grade name)
DEF = {"adj_epa_allowed": (0.45, -1, "g_epa"), "success_allowed": (0.15, -1, "g_succ"), "sack_rate": (0.08, 1, "g_sack"), "hit_rate": (0.07, 1, "g_hit"),
       "cpoe_allowed": (0.10, -1, "g_cpoe"), "expl_allowed": (0.10, -1, "g_expl"), "int_rate": (0.05, 1, "g_int")}
CTX = ["epa_allowed", "blitz_rate", "prs_rate", "man_rate", "epa_man", "epa_zone"]
COLS = ["season", "team", "games", "dropbacks"] + list(DEF) + CTX + [v[2] for v in DEF.values()] + ["grade", "rank", "grade_l4", "rank_l4", "sample"]
ROUND = {"cpoe_allowed": 2}


def process(text, ftn, part, games, offs, offgame, lgo):
    for row in csv.DictReader(io.StringIO(text)):
        hit = plus.qb_dropback(row)
        if hit is None:
            continue
        key, qb, epa = hit
        season, week, gid, _ = key
        dfn, off = norm_team(row.get("defteam") or ""), norm_team(row.get("posteam") or "")
        if not dfn or not off:
            continue
        c = games[(season, week, gid, dfn)]
        c["off"] = off
        c["db"] += 1
        c["epa"] += epa
        c["success"] += 1 if row.get("success") == "1" else 0
        sack = row.get("sack") == "1"
        c["sacks"] += 1 if sack else 0
        c["hits"] += 1 if (sack or row.get("qb_hit") == "1") else 0
        wp = to_float(row.get("wp"))
        if wp is None or plus.GT_LOW <= wp <= plus.GT_HIGH:
            c["cepa"] += epa
            c["cn"] += 1
            for tgt in (offs[(season, off)], offgame[(season, gid, off)], lgo[season]):
                tgt[0] += epa
                tgt[1] += 1
        if row.get("pass_attempt") == "1" and not sack:
            c["att"] += 1
            if row.get("interception") == "1":
                c["ints"] += 1
            if row.get("complete_pass") == "1" and (to_float(row.get("yards_gained")) or 0) >= 20:
                c["expl"] += 1
            cp = to_float(row.get("cpoe"))
            if cp is not None:
                c["cpoe"] += cp
                c["cpoe_n"] += 1
        f = ftn.get((row["game_id"], int(to_float(row.get("play_id")) or -1))) if ftn else None
        if f and f["nbl"] is not None:
            c["bl_col"] += 1
            c["bl"] += 1 if f["nbl"] >= 1 else 0
        pt = part.get((row["game_id"], int(to_float(row.get("play_id")) or -1))) if part else None
        if pt:
            if pt[0] is not None:
                c["p_col"] += 1
                c["prs"] += 1 if pt[0] else 0
            if pt[1] is not None:
                c[pt[1] + "_n"] += 1
                c[pt[1] + "_epa"] += epa


def adjust(c, key, offs, offgame, lgo):
    season, week, gid, dfn = key
    tot, game, league = offs[(season, c["off"])], offgame[(season, gid, c["off"])], lgo[season]
    lavg = league[0] / league[1] if league[1] else 0.0
    other_e, other_n = tot[0] - game[0], tot[1] - game[1]
    off_avg = (other_e + SHRINK * lavg) / (other_n + SHRINK)
    c["adj"] = c["cepa"] - c["cn"] * (off_avg - lavg)


def metrics(c):
    rate = lambda a, b: a / b if b else None
    db = c["db"]
    m = {"dropbacks": db,
         "adj_epa_allowed": c["adj"] / c["cn"] if c["cn"] >= 5 else None,
         "success_allowed": rate(c["success"], db), "sack_rate": rate(c["sacks"], db), "hit_rate": rate(c["hits"], db),
         "cpoe_allowed": rate(c["cpoe"], c["cpoe_n"]), "expl_allowed": rate(c["expl"], c["att"]), "int_rate": rate(c["ints"], c["att"]),
         "epa_allowed": rate(c["epa"], db),
         "blitz_rate": rate(c["bl"], c["bl_col"]) if c["bl_col"] >= 0.8 * db else None,
         "prs_rate": rate(c["prs"], c["p_col"]) if c["p_col"] >= 0.8 * db else None,
         "man_rate": rate(c["man_n"], c["man_n"] + c["zone_n"]) if (c["man_n"] + c["zone_n"]) >= 0.6 * db else None,
         "epa_man": rate(c["man_epa"], c["man_n"]), "epa_zone": rate(c["zone_epa"], c["zone_n"])}
    return m


def grade(rows, minimum):
    ref = [r for r in rows if r["dropbacks"] >= minimum] or rows
    stats = {}
    for k in DEF:
        vals = [r[k] for r in ref if r.get(k) is not None]
        stats[k] = base.spread(vals) if len(vals) >= 5 else None

    def z(r, k):
        if stats[k] is None or r.get(k) is None:
            return None
        return DEF[k][1] * (r[k] - stats[k][0]) / stats[k][1]

    def comp(r):
        num = den = 0.0
        for k, (w, d, s) in DEF.items():
            v = z(r, k)
            if v is not None:
                num += w * v
                den += w
        return num / den if den else 0.0
    cm, csd = base.spread([comp(r) for r in ref])
    for r in rows:
        for k, (w, d, s) in DEF.items():
            v = z(r, k)
            r[s] = base.to_grade(v) if v is not None else None
        r["grade"] = base.to_grade((comp(r) - cm) / csd)
        r["sample"] = "full" if r["dropbacks"] >= minimum else "small"


def main():
    this = current_season()
    games = defaultdict(Counter)
    offs, offgame, lgo = defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0])
    for y in range(this - YEARS_BACK, this + 1):
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        process(text, plus.load_ftn(y), plus.load_part(y), games, offs, offgame, lgo)
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing file untouched.")
        sys.exit(1)
    for key, c in games.items():
        adjust(c, key, offs, offgame, lgo)

    per = defaultdict(list)
    for (season, week, gid, dfn), c in games.items():
        per[(season, dfn)].append((week, c))
    rows = []
    for (season, dfn), L in per.items():
        L.sort(key=lambda x: x[0])
        tot, last = Counter(), Counter()
        for i, (wk, c) in enumerate(L):
            for k, v in c.items():
                if isinstance(v, (int, float)):
                    tot[k] += v
                    if i >= len(L) - 4:
                        last[k] += v
        r = metrics(tot)
        r.update({"season": season, "team": dfn, "games": len(L), "_l4": metrics(last)})
        rows.append(r)
    out = []
    for season in sorted({r["season"] for r in rows}, reverse=True):
        rs = [r for r in rows if r["season"] == season]
        grade(rs, MIN_SEASON)
        l4 = [dict(r["_l4"], team=r["team"]) for r in rs]
        grade(l4, MIN_L4)
        l4m = {x["team"]: x for x in l4}
        rs.sort(key=lambda r: (r["sample"] != "full", -r["grade"], r["adj_epa_allowed"] if r["adj_epa_allowed"] is not None else 9))
        for i, r in enumerate(rs):
            r["rank"] = i + 1 if r["sample"] == "full" else ""
            r["grade_l4"] = l4m[r["team"]]["grade"]
        by4 = sorted([r for r in rs if l4m[r["team"]]["sample"] == "full"], key=lambda r: -r["grade_l4"])
        for i, r in enumerate(by4):
            r["rank_l4"] = i + 1
        for r in rs:
            r.pop("_l4", None)
            r.setdefault("rank_l4", "")
            for k in list(DEF) + CTX:
                if r.get(k) is not None:
                    r[k] = round(r[k], ROUND.get(k, 4))
        out += rs
    write_csv(OUT, out, COLS)
    latest = max(r["season"] for r in out)
    cur = [r for r in out if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in cur if r.get(k) is not None)
    print("Sources in %d: blitz rate on %d of %d teams, pressure rate on %d, man/zone on %d." % (latest, have("blitz_rate"), len(cur), have("prs_rate"), have("man_rate")))
    print("Best pass defenses:", ", ".join("%s %d" % (r["team"], r["grade"]) for r in cur[:5]))
    print("Weakest:", ", ".join("%s %d" % (r["team"], r["grade"]) for r in cur[-5:]))


if __name__ == "__main__":
    main()

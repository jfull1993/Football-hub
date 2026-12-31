"""Pass rush grades for every defense, built from the free nflverse play-by-play. Rebuilt each run; changes nothing else in the hub.

Writes data/grades_rush_seasons.csv: one row per team per season, with a pass rush grade, a rank, and the same grade over the last four games.

Nobody outside PFF knows which rusher won a given snap, so this grades the whole front together. Every dropback against the defense (passes, sacks
and scrambles) is measured on four things, each moved up or down by how good the pass protection faced has been (the other games of that offense,
shrunk toward the league) and with garbage time (win probability under 5% or over 95%) left out:
  Sack rate                                          35 percent
  Quarterback hit rate (hits that were not sacks)    25
  Pressure rate (nflverse participation, 2022-2025)  25
  EPA taken away by sacks and hits per dropback      15
If pressure rate is missing for a season, its weight is spread over the other three. Each is compared with the other defenses that season and stretched
onto a 0-100 scale: 60 is average, 72 is one standard deviation better, 84 is two. Higher is a better pass rush.

Shown for context, not graded: blitz rate (FTN charting), time to throw, EPA allowed per dropback. These are results-based grades: a defense's number also
reflects its coverage (a quarterback who throws quickly cannot be sacked), its offense (leads force passing) and injuries."""
import csv
import io
import sys
from collections import Counter, defaultdict

import fetch_qb_grades as base
import fetch_rb_grades as rb
import ol_sources as src
from fetch_context import PBP_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

OUT = "data/grades_rush_seasons.csv"
GT_LOW, GT_HIGH = 0.05, 0.95
MIN = (150, 80)  # dropbacks: season, last four games
# metric -> (weight, +1 higher is better, component grade name)
RUSH = {"adj_sack": (0.35, 1, "g_sack"), "adj_hit": (0.25, 1, "g_hit"), "adj_press": (0.25, 1, "g_press"), "adj_pe": (0.15, 1, "g_pe")}
CTX = ["sack_rate", "hit_rate", "press_rate", "blitz_rate", "ttt", "epa_allowed"]
COLS = (["season", "team", "games", "dropbacks", "sacks", "hits"] + list(RUSH) + CTX + [v[2] for v in RUSH.values()] +
        ["rush_grade", "rank", "rush_grade_l4", "rank_l4", "sample"])
ROUND = {"ttt": 2}
KINDS = ("sk", "ht", "pr", "pe")


def process(text, part, ftn, games, tabs):
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
            continue
        kneel = row.get("qb_kneel") == "1" or row.get("qb_spike") == "1"
        if row.get("qb_dropback") != "1" or kneel or row.get("two_point_attempt") == "1":
            continue
        epa = to_float(row.get("epa"))
        if epa is None:
            continue
        season, week, gid = int(float(row["season"])), int(float(row["week"])), row["game_id"]
        off, dfn = norm_team(row.get("posteam") or ""), norm_team(row.get("defteam") or "")
        if not off or not dfn:
            continue
        c = games[(season, week, gid, dfn)]
        c["off"] = off
        sack = row.get("sack") == "1"
        hit = row.get("qb_hit") == "1" and not sack
        pid = to_float(row.get("play_id"))
        pt = part.get((gid, int(pid))) if part and pid is not None else None
        wp = to_float(row.get("wp"))
        competitive = wp is None or GT_LOW <= wp <= GT_HIGH
        c["db"] += 1
        c["sacks"] += sack
        c["hits"] += hit
        c["db_epa"] += epa
        press = None
        if pt is not None and pt[1] is not None:
            press = 1.0 if (pt[1] or sack) else 0.0
            c["pr_raw_n"] += 1
            c["pr_raw_c"] += press
        if pt is not None and pt[2] is not None:
            c["tt_sum"] += pt[2]
            c["tt_n"] += 1
        f = ftn.get((gid, int(pid))) if ftn and pid is not None else None
        if f and f.get("nbl") is not None:
            c["nb_n"] += 1
            c["bl_c"] += 1 if f["nbl"] >= 1 else 0
        if competitive:
            vals = {"sk": 1.0 if sack else 0.0, "ht": 1.0 if hit else 0.0, "pe": (-epa if (sack or hit) else 0.0)}
            if press is not None:
                vals["pr"] = press
            for k, v in vals.items():
                c[k + "epa"] += v
                c[k + "n"] += 1
                rb.bump(tabs[k], season, gid, off, v)


def metrics(c, ngames):
    r = lambda a, b: a / b if b else None
    db = c["db"]
    return {"dropbacks": int(round(db)), "sacks": int(round(c["sacks"])), "hits": int(round(c["hits"])),
            "adj_sack": c["skadj"] / c["skn"] if c["skn"] >= 8 else None, "adj_hit": c["htadj"] / c["htn"] if c["htn"] >= 8 else None,
            "adj_press": c["pradj"] / c["prn"] if c["prn"] >= 8 else None, "adj_pe": c["peadj"] / c["pen"] if c["pen"] >= 8 else None,
            "sack_rate": r(c["sacks"], db), "hit_rate": r(c["hits"], db), "press_rate": r(c["pr_raw_c"], c["pr_raw_n"]),
            "blitz_rate": r(c["bl_c"], c["nb_n"]), "ttt": r(c["tt_sum"], c["tt_n"]), "epa_allowed": r(c["db_epa"], db)}


def grade_group(rows, minimum):
    """Adds the component grades, rush_grade and _ok (enough dropbacks) to every row, in place."""
    ref = [r for r in rows if r["dropbacks"] >= minimum] or rows
    stats = {}
    for k in RUSH:
        vals = [r[k] for r in ref if r.get(k) is not None]
        stats[k] = base.spread(vals) if len(vals) >= 5 else None

    def z(r, k):
        if stats[k] is None or r.get(k) is None:
            return None
        return RUSH[k][1] * (r[k] - stats[k][0]) / stats[k][1]

    def comp(r):
        num = den = 0.0
        for k, (w, d, s) in RUSH.items():
            v = z(r, k)
            if v is not None:
                num += w * v
                den += w
        return num / den if den else 0.0
    cm, csd = base.spread([comp(r) for r in ref])
    for r in rows:
        for k, (w, d, s) in RUSH.items():
            v = z(r, k)
            r[s] = base.to_grade(v) if v is not None else None
        r["rush_grade"] = base.to_grade((comp(r) - cm) / csd)
        r["_ok"] = r["dropbacks"] >= minimum


def main():
    this = current_season()
    years = list(range(this - YEARS_BACK, this + 1))
    games = defaultdict(Counter)
    tabs = {k: rb.new_tables() for k in KINDS}
    for y in years:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        part = src.load_part_ol(y, set())
        ftn = src.load_ftn(y)
        process(text, part, ftn, games, tabs)
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing file untouched.")
        sys.exit(1)
    for key, c in games.items():
        for k in KINDS:
            if c[k + "n"]:
                rb.adjust(c, k, key[0], key[2], c["off"], tabs[k])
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
        r = metrics(tot, len(L))
        r.update({"season": season, "team": dfn, "games": len(L), "_l4": dict(metrics(last, min(4, len(L))), team=dfn)})
        rows.append(r)
    out = []
    for season in sorted({r["season"] for r in rows}, reverse=True):
        rs = [r for r in rows if r["season"] == season]
        grade_group(rs, MIN[0])
        l4 = [r["_l4"] for r in rs]
        grade_group(l4, MIN[1])
        l4m = {x["team"]: x for x in l4}
        for r in rs:
            r["sample"] = "full" if r["_ok"] else "small"
            r["rush_grade_l4"] = l4m[r["team"]]["rush_grade"]
        for i, r in enumerate(sorted([r for r in rs if r["sample"] == "full"], key=lambda r: (-r["rush_grade"], -(r["adj_sack"] or 0)))):
            r["rank"] = i + 1
        for i, r in enumerate(sorted([r for r in rs if l4m[r["team"]]["_ok"]], key=lambda r: -r["rush_grade_l4"])):
            r["rank_l4"] = i + 1
        for r in rs:
            r.pop("_l4", None)
            r.pop("_ok", None)
            for k in ("rank", "rank_l4"):
                r.setdefault(k, "")
            for k, v in list(r.items()):
                if isinstance(v, float):
                    r[k] = round(v, ROUND.get(k, 4))
        rs.sort(key=lambda r: (r["sample"] != "full", -r["rush_grade"]))
        out += rs
    write_csv(OUT, [{c: ("" if r.get(c) is None else r.get(c)) for c in COLS} for r in out], COLS)
    latest = max(r["season"] for r in out)
    cur = [r for r in out if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in cur if r.get(k) is not None)
    print("Sources in %d (%d defenses graded): pressure rate (participation) on %d, time to throw on %d, blitz rate (FTN) on %d."
          % (latest, len(cur), have("adj_press"), have("ttt"), have("blitz_rate")))
    print("Best pass rushes:", ", ".join("%s %d" % (r["team"], r["rush_grade"]) for r in sorted(cur, key=lambda r: -r["rush_grade"])[:5]))
    print("Weakest pass rushes:", ", ".join("%s %d" % (r["team"], r["rush_grade"]) for r in sorted(cur, key=lambda r: r["rush_grade"])[:5]))


if __name__ == "__main__":
    main()

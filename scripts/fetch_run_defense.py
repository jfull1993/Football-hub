"""Run defense and receiving-back defense grades for every team, built from the free nflverse play-by-play. Rebuilt each run; changes nothing else in the hub.

Writes data/grades_rundef_seasons.csv: one row per team per season, with a run defense grade, a "backs in the passing game" grade, a combined
running back matchup grade, ranks, and the same grades over the last four games.

Run defense grade. Every carry by a running back against the defense is measured on five things:
  Opponent-adjusted EPA allowed per carry  moved up or down by how good the run games faced have been (garbage time is left out)   45 percent
  Success rate allowed                                                                                                          20
  Stuff rate (carries for no gain or a loss; higher is better)                                                                  15
  Explosive runs allowed (10+ yards)                                                                                            15
  Yards per carry allowed                                                                                                        5
Backs-in-the-passing-game grade. Every target to a running back, on five things: opponent-adjusted EPA allowed per target 45, success rate
allowed 20, explosive catches allowed (15+ yards) 15, completion over expected allowed 10, yards after catch over expected allowed 10.
Each is compared with the other defenses that season and stretched onto a 0-100 scale: 60 is average, 72 is one standard deviation better,
84 is two. Higher is a better defense. The running back grade is 70 percent run defense and 30 percent backs in the passing game.

Shown for context, not graded: fantasy points allowed to running backs per game (PPR), the share of pass attempts that go to backs, EPA allowed on
inside and outside runs, against light and stacked boxes (when the season has participation data), on 3rd and 4th down, short-yardage conversion
allowed, goal-line touchdown rate allowed and red zone EPA allowed. These are results-based grades: a defense's number also reflects its own
offense (leads, time of possession) and injuries."""
import sys
from collections import Counter, defaultdict
import csv
import io

import fetch_qb_grades as base
import rb_sources as src
from fetch_context import PBP_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

OUT = "data/grades_rundef_seasons.csv"
GT_LOW, GT_HIGH = 0.05, 0.95
MIN = {"run": (150, 60), "rec": (40, 12)}  # (season, last four games)
SHRINK = {"run": 60, "rec": 30}
RUN = {"adj_epa_c": (0.45, -1, "g_epa"), "succ_c": (0.20, -1, "g_succ"), "stuff_c": (0.15, 1, "g_stuff"), "expl_c": (0.15, -1, "g_expl"), "ypc": (0.05, -1, "g_ypc")}
REC = {"adj_epa_t": (0.45, -1, "g_tepa"), "succ_t": (0.20, -1, "g_tsucc"), "expl_t": (0.15, -1, "g_texpl"), "cpoe_t": (0.10, -1, "g_tcpoe"), "yacoe_t": (0.10, -1, "g_tyac")}
CTX = ["epa_c", "fp_g", "rb_tgt_share", "epa_in", "epa_ous", "epa_lt", "epa_st", "d3_epa", "sy_rate", "gl_td_rate", "rz_epa_c"]
COLS = (["season", "team", "games", "carries", "rb_targets"] + list(RUN) + list(REC) + CTX + [v[2] for v in RUN.values()] + [v[2] for v in REC.values()] +
        ["run_grade", "rec_grade", "rb_grade", "rank", "run_rank", "rec_rank", "fp_rank", "run_grade_l4", "rec_grade_l4", "rb_grade_l4", "rank_l4", "sample", "rec_sample"])
ROUND = {"cpoe_t": 2, "yacoe_t": 3, "fp_g": 2, "ypc": 2}


def process(text, backs, part, fantasy, games, off_run, offgame_run, lg_run, off_rec, offgame_rec, lg_rec):
    seen = set()
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
            continue
        epa = to_float(row.get("epa"))
        if epa is None:
            continue
        season, week, gid = int(float(row["season"])), int(float(row["week"])), row["game_id"]
        off, dfn = norm_team(row.get("posteam") or ""), norm_team(row.get("defteam") or "")
        if not off or not dfn:
            continue
        two = row.get("two_point_attempt") == "1"
        kneel = row.get("qb_kneel") == "1" or row.get("qb_spike") == "1"
        is_run = row.get("play_type") == "run" and row.get("qb_dropback") != "1" and not kneel and not two
        is_tgt = row.get("pass_attempt") == "1" and row.get("sack") != "1" and not two
        if not (is_run or is_tgt):
            continue
        c = games[(season, week, gid, dfn)]
        c["off"] = off
        if is_tgt:
            c["att"] += 1
        who = row.get("rusher_player_id") if is_run else row.get("receiver_player_id")
        if not who or who not in backs:
            continue
        if (season, week, who) not in seen:
            seen.add((season, week, who))
            fp = fantasy.get((season, week, who))
            if fp is not None:
                c["fp"] += fp
        wp = to_float(row.get("wp"))
        competitive = wp is None or GT_LOW <= wp <= GT_HIGH
        down, yl, ytg = to_float(row.get("down")), to_float(row.get("yardline_100")), to_float(row.get("ydstogo"))
        success = 1 if row.get("success") == "1" else 0
        yds = to_float(row.get("yards_gained")) or 0.0
        if is_run:
            c["car"] += 1
            c["epa"] += epa
            c["succ"] += success
            c["yds"] += yds
            c["stuff"] += 1 if yds <= 0 else 0
            c["x10"] += 1 if yds >= 10 else 0
            if competitive:
                c["cn"] += 1
                c["cepa"] += epa
                for t in (off_run[(season, off)], offgame_run[(season, gid, off)], lg_run[season]):
                    t[0] += epa
                    t[1] += 1
            gap, loc = (row.get("run_gap") or "").lower(), (row.get("run_location") or "").lower()
            if gap == "guard" or loc == "middle":
                c["in_epa"] += epa
                c["in_n"] += 1
            elif gap in ("end", "tackle"):
                c["ous_epa"] += epa
                c["ous_n"] += 1
            if down is not None and down >= 3:
                c["d3_epa"] += epa
                c["d3_n"] += 1
                if ytg is not None and ytg <= 3:
                    c["sy_n"] += 1
                    c["sy_c"] += 1 if (row.get("first_down_rush") == "1" or row.get("rush_touchdown") == "1") else 0
            if yl is not None and yl <= 20:
                c["rz_epa"] += epa
                c["rz_n"] += 1
            if yl is not None and yl <= 5:
                c["gl_n"] += 1
                c["gl_td"] += 1 if row.get("rush_touchdown") == "1" else 0
            pid = to_float(row.get("play_id"))
            pt = part.get((gid, int(pid))) if part and pid is not None else None
            if pt is not None and pt[1] is not None:
                if pt[1] <= 6:
                    c["lt_epa"] += epa
                    c["lt_n"] += 1
                elif pt[1] >= 8:
                    c["st_epa"] += epa
                    c["st_n"] += 1
        else:
            c["tg"] += 1
            c["t_epa"] += epa
            c["t_succ"] += success
            if row.get("complete_pass") == "1":
                c["t_x15"] += 1 if yds >= 15 else 0
                yc, xy = to_float(row.get("yards_after_catch")), to_float(row.get("xyac_mean_yardage"))
                if yc is not None and xy is not None:
                    c["yac"] += yc
                    c["xyac"] += xy
                    c["yac_n"] += 1
            cp = to_float(row.get("cpoe"))
            if cp is not None:
                c["cpoe"] += cp
                c["cpoe_n"] += 1
            if competitive:
                c["tcn"] += 1
                c["tcepa"] += epa
                for t in (off_rec[(season, off)], offgame_rec[(season, gid, off)], lg_rec[season]):
                    t[0] += epa
                    t[1] += 1


def adjust(c, key, kind, tabs):
    season, week, gid, dfn = key
    offs, offgame, lg = tabs
    tot, game, league = offs[(season, c["off"])], offgame[(season, gid, c["off"])], lg[season]
    lavg = league[0] / league[1] if league[1] else 0.0
    other_e, other_n = tot[0] - game[0], tot[1] - game[1]
    off_avg = (other_e + SHRINK[kind] * lavg) / (other_n + SHRINK[kind])
    n = c["cn" if kind == "run" else "tcn"]
    c["adj_" + kind] = c["cepa" if kind == "run" else "tcepa"] - n * (off_avg - lavg)


def metrics(c, ngames):
    r = lambda a, b: a / b if b else None
    car, tg = c["car"], c["tg"]
    return {"carries": car, "rb_targets": tg,
            "adj_epa_c": c["adj_run"] / c["cn"] if c["cn"] >= 5 else None, "succ_c": r(c["succ"], car), "stuff_c": r(c["stuff"], car), "expl_c": r(c["x10"], car), "ypc": r(c["yds"], car),
            "adj_epa_t": c["adj_rec"] / c["tcn"] if c["tcn"] >= 3 else None, "succ_t": r(c["t_succ"], tg), "expl_t": r(c["t_x15"], tg),
            "cpoe_t": r(c["cpoe"], c["cpoe_n"]), "yacoe_t": r(c["yac"] - c["xyac"], c["yac_n"]),
            "epa_c": r(c["epa"], car), "fp_g": r(c["fp"], ngames), "rb_tgt_share": r(tg, c["att"]),
            "epa_in": r(c["in_epa"], c["in_n"]), "epa_ous": r(c["ous_epa"], c["ous_n"]), "epa_lt": r(c["lt_epa"], c["lt_n"]), "epa_st": r(c["st_epa"], c["st_n"]),
            "d3_epa": r(c["d3_epa"], c["d3_n"]), "sy_rate": r(c["sy_c"], c["sy_n"]), "gl_td_rate": r(c["gl_td"], c["gl_n"]), "rz_epa_c": r(c["rz_epa"], c["rz_n"])}


def grade_group(rows, spec, vol, minimum, out):
    """Adds component grades and rows[out] (the grade) and rows[out+'_ok'] (enough volume) in place."""
    ref = [r for r in rows if r[vol] >= minimum] or rows
    stats = {}
    for k in spec:
        vals = [r[k] for r in ref if r.get(k) is not None]
        stats[k] = base.spread(vals) if len(vals) >= 5 else None

    def z(r, k):
        if stats[k] is None or r.get(k) is None:
            return None
        return spec[k][1] * (r[k] - stats[k][0]) / stats[k][1]

    def comp(r):
        num = den = 0.0
        for k, (w, d, s) in spec.items():
            v = z(r, k)
            if v is not None:
                num += w * v
                den += w
        return num / den if den else 0.0
    cm, csd = base.spread([comp(r) for r in ref])
    for r in rows:
        for k, (w, d, s) in spec.items():
            v = z(r, k)
            r[s] = base.to_grade(v) if v is not None else None
        r[out] = base.to_grade((comp(r) - cm) / csd)
        r[out + "_ok"] = r[vol] >= minimum


def combine(r, run, rec):
    if r.get(run) is None:
        return None
    return round(0.7 * r[run] + 0.3 * r[rec]) if r.get(rec) is not None else r[run]


def main():
    this = current_season()
    games = defaultdict(Counter)
    tabs_run = (defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]))
    tabs_rec = (defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]))
    years = list(range(this - YEARS_BACK, this + 1))
    backs, fantasy = src.load_backs(years)
    if not any(backs.values()):
        print("No running backs could be identified (weekly player stats missing); leaving existing file untouched.")
        sys.exit(1)
    for y in years:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        part = src.load_part(y, backs[y])
        process(text, backs[y], part, fantasy, games, tabs_run[0], tabs_run[1], tabs_run[2], tabs_rec[0], tabs_rec[1], tabs_rec[2])
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing file untouched.")
        sys.exit(1)
    for key, c in games.items():
        adjust(c, key, "run", tabs_run)
        adjust(c, key, "rec", tabs_rec)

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
        grade_group(rs, RUN, "carries", MIN["run"][0], "run_grade")
        grade_group(rs, REC, "rb_targets", MIN["rec"][0], "rec_grade")
        l4 = [r["_l4"] for r in rs]
        grade_group(l4, RUN, "carries", MIN["run"][1], "run_grade")
        grade_group(l4, REC, "rb_targets", MIN["rec"][1], "rec_grade")
        l4m = {x["team"]: x for x in l4}
        for r in rs:
            r["rb_grade"] = combine(r, "run_grade", "rec_grade")
            r["sample"] = "full" if r["run_grade_ok"] else "small"
            r["rec_sample"] = "full" if r["rec_grade_ok"] else "small"
            x = l4m[r["team"]]
            r["run_grade_l4"], r["rec_grade_l4"] = x["run_grade"], x["rec_grade"]
            r["rb_grade_l4"] = combine(x, "run_grade", "rec_grade")
            x["_ok"] = x["run_grade_ok"]
        full = sorted([r for r in rs if r["sample"] == "full"], key=lambda r: (-r["rb_grade"], r["adj_epa_c"] if r["adj_epa_c"] is not None else 9))
        for i, r in enumerate(full):
            r["rank"] = i + 1
        for key, name, rev in (("run_grade", "run_rank", True), ("rec_grade", "rec_rank", True)):
            pool = [r for r in rs if r["sample"] == "full" and (key == "run_grade" or r["rec_sample"] == "full")]
            for i, r in enumerate(sorted(pool, key=lambda r: -r[key])):
                r[name] = i + 1
        for i, r in enumerate(sorted([r for r in rs if r["sample"] == "full" and r["fp_g"] is not None], key=lambda r: -r["fp_g"])):
            r["fp_rank"] = i + 1
        for i, r in enumerate(sorted([r for r in rs if l4m[r["team"]]["_ok"] and r["rb_grade_l4"] is not None], key=lambda r: -r["rb_grade_l4"])):
            r["rank_l4"] = i + 1
        for r in rs:
            for k in ("_l4", "run_grade_ok", "rec_grade_ok"):
                r.pop(k, None)
            for k in ("rank", "run_rank", "rec_rank", "fp_rank", "rank_l4"):
                r.setdefault(k, "")
            for k in list(RUN) + list(REC) + CTX:
                if r.get(k) is not None:
                    r[k] = round(r[k], ROUND.get(k, 4))
        rs.sort(key=lambda r: (r["sample"] != "full", -(r["rb_grade"] or 0)))
        out += rs
    write_csv(OUT, [{c: ("" if r.get(c) is None else r.get(c)) for c in COLS} for r in out], COLS)
    latest = max(r["season"] for r in out)
    cur = [r for r in out if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in cur if r.get(k) is not None)
    print("Sources in %d (%d teams graded): fantasy points allowed on %d, box counts (light and stacked) on %d, backs-in-the-passing-game grade on %d."
          % (latest, len(cur), have("fp_g"), have("epa_st"), sum(1 for r in cur if r["rec_sample"] == "full")))
    print("Best run defenses:", ", ".join("%s %d" % (r["team"], r["run_grade"]) for r in sorted(cur, key=lambda r: -r["run_grade"])[:5]))
    print("Weakest run defenses:", ", ".join("%s %d" % (r["team"], r["run_grade"]) for r in sorted(cur, key=lambda r: r["run_grade"])[:5]))


if __name__ == "__main__":
    main()

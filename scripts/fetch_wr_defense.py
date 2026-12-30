"""Pass defense grades against wide receivers (or tight ends) for every team, built from the free nflverse play-by-play. Rebuilt each run; changes nothing else in the hub.
(Run as  python scripts/fetch_wr_defense.py TE  for tight ends.)

Writes data/grades_wrdef_seasons.csv (tedef for tight ends): one row per team per season, with a grade for defending wide receivers, its rank, the same grade
over the last four games, and context stats.

Grade. Every target to a wide receiver against the defense is measured on five things:
  Opponent-adjusted EPA allowed per target  moved up or down by how good the passing games faced have been (garbage time is left out)   45 percent
  Success rate allowed                                                                                                               20
  Explosive catches allowed (15+ yards)                                                                                              15
  Completion over expected allowed                                                                                                   10
  Yards after catch over expected allowed                                                                                            10
Each is compared with the other defenses that season and stretched onto a 0-100 scale: 60 is average, 72 is one standard deviation better, 84 is two.
Higher is a better defense against receivers.

Shown for context, not graded: fantasy points allowed to receivers per game (PPR), touchdown rate and passer rating allowed, the share of targets thrown deep,
EPA allowed on deep and short targets and over the middle versus outside, the share of passes the defense plays in man and in each zone shell and EPA
allowed against each (when the season has participation data), EPA allowed by route type, off play action, on third and fourth down and in the red zone,
contested-target rate (FTN charting), and how often the defense rushes five or more and how often it pressures. These are results-based grades: a defense's
number also reflects its own pass rush, its offense (leads) and injuries."""
import csv
import io
import sys
from collections import Counter, defaultdict

import fetch_qb_grades as base
import fetch_wr_grades as wg
import wr_sources as src
from fetch_context import PBP_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

GT_LOW, GT_HIGH = 0.05, 0.95
MIN = (150, 40)  # targets to receivers: season, last four games
SHRINK = 30
SPEC = {"adj_epa_t": (0.45, -1, "g_epa"), "succ_t": (0.20, -1, "g_succ"), "expl_t": (0.15, -1, "g_expl"), "cpoe_t": (0.10, -1, "g_cpoe"), "yacoe_t": (0.10, -1, "g_yac")}
CTX = ["epa_t", "td_rate", "rating", "fp_g", "wr_tgt_share", "deep_rate", "epa_deep", "epa_short", "epa_mid", "epa_out", "co_rate", "epa_pa", "man_rate", "epa_man", "epa_zone",
       "c1_rate", "c2_rate", "c3_rate", "c4_rate", "epa_c1", "epa_c2", "epa_c3", "epa_c4", "epa_rt_deep", "epa_rt_mid", "epa_rt_quick", "d3_epa", "rz_epa", "press_rate", "blz_rate"]
COLS = (["season", "team", "games", "wr_targets"] + list(SPEC) + CTX + [v[2] for v in SPEC.values()] +
        ["wr_grade", "rank", "fp_rank", "wr_grade_l4", "rank_l4", "sample"])
ROUND = {"cpoe_t": 2, "yacoe_t": 3, "fp_g": 2, "rating": 1}


def process(text, wrs, part, ftn, fantasy, games, off_tab, offgame_tab, lg_tab):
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
        is_db = row.get("qb_dropback") == "1" and not kneel and not two
        is_tgt = row.get("pass_attempt") == "1" and row.get("sack") != "1" and not two
        if not (is_db or is_tgt):
            continue
        c = games[(season, week, gid, dfn)]
        c["off"] = off
        pid = to_float(row.get("play_id"))
        pt = part.get((gid, int(pid))) if part and pid is not None else None
        if is_db and pt is not None:
            c["pp"] += 1
            if pt[2]:
                c["pp_mz"] += 1
                c["pp_man"] += 1 if pt[2] == "man" else 0
            if pt[3]:
                c["pp_cv"] += 1
                c["pp_c" + pt[3]] += 1
            if pt[4] is not None:
                c["pp_rn"] += 1
                c["pp_blz"] += 1 if pt[4] >= 5 else 0
            if pt[6] is not None:
                c["pp_pn"] += 1
                c["pp_press"] += 1 if pt[6] else 0
        if is_tgt:
            c["att"] += 1
        who = row.get("receiver_player_id")
        if not is_tgt or not who or who not in wrs:
            continue
        if (season, week, who) not in seen:
            seen.add((season, week, who))
            fp = fantasy.get((season, week, who))
            if fp is not None:
                c["fp"] += fp
        wp = to_float(row.get("wp"))
        competitive = wp is None or GT_LOW <= wp <= GT_HIGH
        down, yl, ay = to_float(row.get("down")), to_float(row.get("yardline_100")), to_float(row.get("air_yards"))
        yds = to_float(row.get("yards_gained")) or 0.0
        comp = row.get("complete_pass") == "1"
        td = row.get("pass_touchdown") == "1"
        c["tg"] += 1
        c["t_epa"] += epa
        c["t_succ"] += 1 if row.get("success") == "1" else 0
        c["rcmp"] += 1 if comp else 0
        c["rtd"] += 1 if td else 0
        c["rint"] += 1 if row.get("interception") == "1" else 0
        if comp:
            c["ryds"] += yds
            c["x15"] += 1 if yds >= 15 else 0
            yc, xy = to_float(row.get("yards_after_catch")), to_float(row.get("xyac_mean_yardage"))
            if yc is not None and xy is not None:
                c["yac"] += yc
                c["xyac"] += xy
                c["yac_n"] += 1
        cp = to_float(row.get("cpoe"))
        if cp is not None:
            c["cpoe"] += cp
            c["cpoe_n"] += 1
        if ay is not None:
            c["ay_n"] += 1
            if ay >= 20:
                c["deep_n"] += 1
                c["deep_e"] += epa
            elif ay < 10:
                c["short_n"] += 1
                c["short_e"] += epa
        loc = (row.get("pass_location") or "").lower()
        if loc == "middle":
            c["mid_n"] += 1
            c["mid_e"] += epa
        elif loc in ("left", "right"):
            c["out_n"] += 1
            c["out_e"] += epa
        if down is not None and down >= 3:
            c["d3_n"] += 1
            c["d3_e"] += epa
        if yl is not None and yl <= 20:
            c["rz_n"] += 1
            c["rz_e"] += epa
        f = ftn.get((gid, int(pid))) if ftn and pid is not None else None
        if f:
            if f.get("co") is not None:
                c["co_n"] += 1
                c["co"] += 1 if f["co"] else 0
            if f.get("pa"):
                c["pa_n"] += 1
                c["pa_e"] += epa
        if pt is not None:
            if pt[2]:
                c[pt[2] + "_n"] += 1
                c[pt[2] + "_e"] += epa
            if pt[3]:
                c["c%s_n" % pt[3]] += 1
                c["c%s_e" % pt[3]] += epa
            grp = src.ROUTE_GROUP.get(pt[1]) if pt[1] else None
            if grp in ("deep", "mid", "quick"):
                c["rt_%s_n" % grp] += 1
                c["rt_%s_e" % grp] += epa
        if competitive:
            c["tcn"] += 1
            c["tcepa"] += epa
            for t in (off_tab[(season, off)], offgame_tab[(season, gid, off)], lg_tab[season]):
                t[0] += epa
                t[1] += 1


def adjust(c, key, tabs):
    season, week, gid, dfn = key
    offs, offgame, lg = tabs
    tot, game, league = offs[(season, c["off"])], offgame[(season, gid, c["off"])], lg[season]
    lavg = league[0] / league[1] if league[1] else 0.0
    other_e, other_n = tot[0] - game[0], tot[1] - game[1]
    off_avg = (other_e + SHRINK * lavg) / (other_n + SHRINK)
    c["adj"] = c["tcepa"] - c["tcn"] * (off_avg - lavg)


def metrics(c, ngames):
    r = lambda a, b: a / b if b else None
    tg = c["tg"]
    m = {"wr_targets": tg,
         "adj_epa_t": c["adj"] / c["tcn"] if c["tcn"] >= 3 else None, "succ_t": r(c["t_succ"], tg), "expl_t": r(c["x15"], tg),
         "cpoe_t": r(c["cpoe"], c["cpoe_n"]), "yacoe_t": r(c["yac"] - c["xyac"], c["yac_n"]),
         "epa_t": r(c["t_epa"], tg), "td_rate": r(c["rtd"], tg), "rating": wg.rating(tg, c["rcmp"], c["ryds"], c["rtd"], c["rint"]),
         "fp_g": r(c["fp"], ngames), "wr_tgt_share": r(tg, c["att"]), "deep_rate": r(c["deep_n"], c["ay_n"]),
         "epa_deep": r(c["deep_e"], c["deep_n"]), "epa_short": r(c["short_e"], c["short_n"]), "epa_mid": r(c["mid_e"], c["mid_n"]), "epa_out": r(c["out_e"], c["out_n"]),
         "co_rate": r(c["co"], c["co_n"]), "epa_pa": r(c["pa_e"], c["pa_n"]),
         "man_rate": r(c["pp_man"], c["pp_mz"]), "epa_man": r(c["man_e"], c["man_n"]), "epa_zone": r(c["zone_e"], c["zone_n"]),
         "epa_rt_deep": r(c["rt_deep_e"], c["rt_deep_n"]), "epa_rt_mid": r(c["rt_mid_e"], c["rt_mid_n"]), "epa_rt_quick": r(c["rt_quick_e"], c["rt_quick_n"]),
         "d3_epa": r(c["d3_e"], c["d3_n"]), "rz_epa": r(c["rz_e"], c["rz_n"]), "press_rate": r(c["pp_press"], c["pp_pn"]), "blz_rate": r(c["pp_blz"], c["pp_rn"])}
    for k in ("1", "2", "3", "4"):
        m["c%s_rate" % k] = r(c["pp_c" + k], c["pp_cv"])
        m["epa_c" + k] = r(c["c%s_e" % k], c["c%s_n" % k])
    return m


def grade_group(rows, minimum, out):
    """Adds component grades and rows[out] (the grade) and rows[out+'_ok'] (enough volume) in place."""
    ref = [r for r in rows if r["wr_targets"] >= minimum] or rows
    stats = {}
    for k in SPEC:
        vals = [r[k] for r in ref if r.get(k) is not None]
        stats[k] = base.spread(vals) if len(vals) >= 5 else None

    def z(r, k):
        if stats[k] is None or r.get(k) is None:
            return None
        return SPEC[k][1] * (r[k] - stats[k][0]) / stats[k][1]

    def comp(r):
        num = den = 0.0
        for k, (w, d, s) in SPEC.items():
            v = z(r, k)
            if v is not None:
                num += w * v
                den += w
        return num / den if den else 0.0
    cm, csd = base.spread([comp(r) for r in ref])
    for r in rows:
        for k, (w, d, s) in SPEC.items():
            v = z(r, k)
            r[s] = base.to_grade(v) if v is not None else None
        r[out] = base.to_grade((comp(r) - cm) / csd)
        r[out + "_ok"] = r["wr_targets"] >= minimum


def main():
    pos = (sys.argv[1] if len(sys.argv) > 1 else "WR").upper()
    if pos not in wg.POSCFG:
        print("Unknown position %s (use WR or TE)" % pos)
        sys.exit(1)
    cfg = wg.POSCFG[pos]
    out_path = "data/grades_%sdef_seasons.csv" % cfg["tag"]
    this = current_season()
    years = list(range(this - YEARS_BACK, this + 1))
    wrs, fantasy = src.load_players(years, cfg["positions"])
    if not any(wrs.values()):
        print("No %s players could be identified (weekly player stats missing); leaving existing file untouched." % pos)
        sys.exit(1)
    games = defaultdict(Counter)
    tabs = (defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]))
    for y in years:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        process(text, wrs[y], src.load_part(y, wrs[y]), src.load_ftn(y), fantasy, games, tabs[0], tabs[1], tabs[2])
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing file untouched.")
        sys.exit(1)
    for key, c in games.items():
        adjust(c, key, tabs)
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
        grade_group(rs, cfg["dmin"][0], "wr_grade")
        l4 = [r["_l4"] for r in rs]
        grade_group(l4, cfg["dmin"][1], "wr_grade")
        l4m = {x["team"]: x for x in l4}
        for r in rs:
            r["sample"] = "full" if r["wr_grade_ok"] else "small"
            r["wr_grade_l4"] = l4m[r["team"]]["wr_grade"]
        for i, r in enumerate(sorted([r for r in rs if r["sample"] == "full"], key=lambda r: (-r["wr_grade"], r["adj_epa_t"] if r["adj_epa_t"] is not None else 9))):
            r["rank"] = i + 1
        for i, r in enumerate(sorted([r for r in rs if r["sample"] == "full" and r["fp_g"] is not None], key=lambda r: -r["fp_g"])):
            r["fp_rank"] = i + 1
        for i, r in enumerate(sorted([r for r in rs if l4m[r["team"]]["wr_grade_ok"]], key=lambda r: -r["wr_grade_l4"])):
            r["rank_l4"] = i + 1
        for r in rs:
            for k in ("_l4", "wr_grade_ok"):
                r.pop(k, None)
            for k in ("rank", "fp_rank", "rank_l4"):
                r.setdefault(k, "")
            for k in list(SPEC) + CTX:
                if r.get(k) is not None:
                    r[k] = round(r[k], ROUND.get(k, 4))
        rs.sort(key=lambda r: (r["sample"] != "full", -r["wr_grade"]))
        out += rs
    write_csv(out_path, [{c: ("" if r.get(c) is None else r.get(c)) for c in COLS} for r in out], COLS)
    latest = max(r["season"] for r in out)
    cur = [r for r in out if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in cur if r.get(k) is not None)
    print("Sources in %d (%d teams graded): fantasy points allowed on %d, man/zone on %d, route types on %d, FTN contested on %d, pressure rate on %d."
          % (latest, len(cur), have("fp_g"), have("epa_man"), have("epa_rt_deep"), have("co_rate"), have("press_rate")))
    print("Best defenses against %s:" % pos, ", ".join("%s %d" % (r["team"], r["wr_grade"]) for r in sorted(cur, key=lambda r: -r["wr_grade"])[:5]))
    print("Weakest defenses against %s:" % pos, ", ".join("%s %d" % (r["team"], r["wr_grade"]) for r in sorted(cur, key=lambda r: r["wr_grade"])[:5]))


if __name__ == "__main__":
    main()

"""Our own running back grades, built from free nflverse data. Rebuilt each run; changes nothing else in the hub.

Writes:
  data/grades_rb_games.csv     standard grades, one row per back per game
  data/grades_rb_seasons.csv   standard grades, one row per back per season (with rank)
  data/grades_rbp_games.csv    Plus grades and context stats, one row per back per game
  data/grades_rbp_seasons.csv  Plus grades and context stats, one row per back per season (with rank)

Each back gets four 0-100 scores (60 is average, 72 is one standard deviation better, 84 is two):
  Rushing grade      how well he runs the ball, per carry
  Receiving grade    how well he catches it, per target
  Overall grade      the two blended by how many carries and targets he had
  Opportunity score  how much of the offense runs through him (carry, target and snap share, red zone and goal line share).
                     It is kept apart from the grades on purpose: opportunity is not skill, but it is what wins lineups.

Standard weights.  Rushing: EPA per carry 45, success rate 25, explosive runs (10+ yards) 15, stuff rate 10 (fewer is better), fumbles per touch 5 (fewer).
                   Receiving: EPA per target 40, success rate 20, catch rate over expected 15, yards after catch over expected 15, explosive catches (15+ yards) 10.
Plus weights.      Rushing: opponent-adjusted EPA per carry 25, success rate 15, rush yards over expected (Next Gen) 20, yards after contact 10,
                   broken tackles 5, explosive 10, stuff 10, fumbles 5.
                   Receiving: opponent-adjusted EPA per target 35, success 15, catch over expected 15, YAC over expected 15, drop rate 5 (fewer),
                   explosive 10, broken tackles 5.
If a source is missing for a game, its weight is spread over the rest. Garbage time (win probability under 5% or over 95%) is left out of the adjusted EPA.

These grades describe results. They cannot separate the back from his line, his quarterback or the box counts he faced."""
import statistics
import sys
from collections import Counter, defaultdict

import csv
import io

import fetch_qb_grades as base
import rb_sources as src
from fetch_context import PBP_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

OUT = {"std_g": "data/grades_rb_games.csv", "std_s": "data/grades_rb_seasons.csv", "plus_g": "data/grades_rbp_games.csv", "plus_s": "data/grades_rbp_seasons.csv"}
GT_LOW, GT_HIGH = 0.05, 0.95
SHRINK = 60  # carries of league-average play mixed into each defense's number
MIN = {"game": dict(c=5, t=3, o=8, showc=3, showt=2), "season": dict(c=80, t=25, o=100, showc=40, showt=15)}

# metric -> (weight, +1 higher is better / -1 lower is better, component grade name)
RUSH_STD = {"epa_c": (0.45, 1, "g_epa"), "succ_c": (0.25, 1, "g_succ"), "expl_c": (0.15, 1, "g_expl"), "stuff_c": (0.10, -1, "g_stuff"), "fum_t": (0.05, -1, "g_fum")}
REC_STD = {"epa_t": (0.40, 1, "g_repa"), "succ_t": (0.20, 1, "g_rsucc"), "cpoe_r": (0.15, 1, "g_rcpoe"), "yacoe": (0.15, 1, "g_ryac"), "expl_t": (0.10, 1, "g_rexpl")}
RUSH_PLUS = {"adj_epa_c": (0.25, 1, "g_aepa"), "succ_c": (0.15, 1, "g_succ"), "yoe": (0.20, 1, "g_yoe"), "yac_car": (0.10, 1, "g_yaco"), "bt_rate": (0.05, 1, "g_bt"),
             "expl_c": (0.10, 1, "g_expl"), "stuff_c": (0.10, -1, "g_stuff"), "fum_t": (0.05, -1, "g_fum")}
REC_PLUS = {"adj_epa_t": (0.35, 1, "g_raepa"), "succ_t": (0.15, 1, "g_rsucc"), "cpoe_r": (0.15, 1, "g_rcpoe"), "yacoe": (0.15, 1, "g_ryac"),
            "drop_rate": (0.05, -1, "g_rdrop"), "expl_t": (0.10, 1, "g_rexpl"), "rbt_rate": (0.05, 1, "g_rbt")}
OPP = {"touch_share": (0.35, 1), "snap_share": (0.25, 1), "rz_share": (0.20, 1), "tgt_share": (0.10, 1), "gl_share": (0.10, 1)}

IDS_G = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"]
IDS_S = ["season", "gsis_id", "name", "team", "games"]
VOL = ["touches", "carries", "rush_yards", "rush_tds", "targets", "receptions", "rec_yards", "rec_tds", "fumbles", "fp"]
STD_METRICS = ["epa_c", "succ_c", "expl_c", "stuff_c", "fum_t", "epa_t", "succ_t", "cpoe_r", "yacoe", "expl_t"]
PLUS_METRICS = ["adj_epa_c", "yoe", "yac_car", "bt_rate", "adj_epa_t", "drop_rate", "rbt_rate"]
CTX = ["ypc", "bk_rate", "bk_share", "elusive_100", "ybc_car", "stack_rate", "tlos", "epa_lt", "lt_n", "epa_st", "st_n", "epa_in", "in_n", "epa_ous", "ous_n", "inside_rate",
       "epa_left", "lf_n", "epa_right", "rt_n", "d3_epa", "d3_n", "sy_rate", "sy_n", "gl_conv", "gl_n", "rz_epa_c", "rzc_n", "lead_rate", "epa_dome", "dome_n",
       "epa_outd", "outd_n", "epa_wx", "wx_n", "gt_rate", "adot", "tgt_ps", "epa_ps", "ps_rate", "s3_rate", "car_share", "tgt_share", "touch_share", "rz_share", "gl_share",
       "snap_share", "avail", "fp_g", "fpx_g", "fpoe", "td_oe", "pen_100", "grade_sd"]
COUNTS = ("lt_n", "st_n", "in_n", "ous_n", "lf_n", "rt_n", "d3_n", "sy_n", "gl_n", "rzc_n", "dome_n", "outd_n", "wx_n")
GRADE_COLS = ["rush_grade", "rec_grade", "opp_grade", "grade"]
STD_COMPS = [v[2] for v in list(RUSH_STD.values()) + list(REC_STD.values())]
PLUS_COMPS = [v[2] for v in list(RUSH_PLUS.values()) + list(REC_PLUS.values())]
STD_G = IDS_G + VOL + STD_METRICS + STD_COMPS + GRADE_COLS + ["sample"]
STD_S = IDS_S + VOL + STD_METRICS + STD_COMPS + GRADE_COLS + ["rank", "sample"]
PLUS_G = IDS_G + VOL + STD_METRICS + PLUS_METRICS + CTX + PLUS_COMPS + GRADE_COLS + ["sample"]
PLUS_S = IDS_S + VOL + STD_METRICS + PLUS_METRICS + CTX + PLUS_COMPS + GRADE_COLS + ["rank", "sample"]
ROUND = {"cpoe_r": 2, "yacoe": 3, "yoe": 3, "yac_car": 2, "ybc_car": 2, "tlos": 2, "adot": 2, "elusive_100": 1, "fp_g": 2, "fpx_g": 2, "fpoe": 2, "td_oe": 3,
         "pen_100": 2, "grade_sd": 2, "tgt_ps": 3, "epa_ps": 3, "stack_rate": 1}


def adjust(c, kind, season, gid, opp, tables):
    """Opponent adjustment for competitive plays (leave-one-game-out defense average, shrunk toward the league)."""
    defs, defgame, lg = tables
    tot, game, league = defs[(season, opp)], defgame[(season, gid, opp)], lg[season]
    lavg = league[0] / league[1] if league[1] else 0.0
    other_e, other_n = tot[0] - game[0], tot[1] - game[1]
    opp_avg = (other_e + SHRINK * lavg) / (other_n + SHRINK)
    n = c[kind + "n"]
    c[kind + "adj"] = c[kind + "epa"] - n * (opp_avg - lavg)


def new_tables():
    return (defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]))


def bump(tables, season, gid, dfn, epa):
    defs, defgame, lg = tables
    for tgt in (defs[(season, dfn)], defgame[(season, gid, dfn)], lg[season]):
        tgt[0] += epa
        tgt[1] += 1


def process(text, y, backs, part, games, team_g, onfield, run_tab, rec_tab):
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
            continue
        season, week, gid = int(float(row["season"])), int(float(row["week"])), row["game_id"]
        team, dfn = norm_team(row.get("posteam") or ""), norm_team(row.get("defteam") or "")
        if not team:
            continue
        down, yl, ytg = to_float(row.get("down")), to_float(row.get("yardline_100")), to_float(row.get("ydstogo"))
        two = row.get("two_point_attempt") == "1"
        kneel = row.get("qb_kneel") == "1" or row.get("qb_spike") == "1"
        is_db = row.get("qb_dropback") == "1" and not kneel and not two
        is_run = row.get("play_type") == "run" and row.get("qb_dropback") != "1" and not kneel and not two
        is_tgt = row.get("pass_attempt") == "1" and row.get("sack") != "1" and not two
        pid = to_float(row.get("play_id"))
        pt = part.get((gid, int(pid))) if part and pid is not None else None
        # penalties by backs (counted even when the play is wiped out)
        if row.get("penalty") == "1" and row.get("penalty_player_id") in backs and norm_team(row.get("penalty_team") or "") == team:
            c = games[(season, week, gid, row["penalty_player_id"])]
            c["pen"] += 1
            c["name"] = c.get("name") or row.get("penalty_player_name") or row["penalty_player_id"]
            c["team"], c["opp"] = team, dfn
        epa = to_float(row.get("epa"))
        if epa is None:
            continue
        tg = team_g[(season, week, gid, team)]
        tg["opp"] = dfn
        if is_run:
            tg["rush"] += 1
            tg["rz"] += 1 if yl is not None and yl <= 20 else 0
            tg["gl"] += 1 if yl is not None and yl <= 5 else 0
        if is_tgt:
            tg["att"] += 1
            tg["rz"] += 1 if yl is not None and yl <= 20 else 0
        if pt is not None and (is_run or is_db):
            tg["dbp"] += 1 if is_db else 0
            tg["s3p"] += 1 if down is not None and down >= 3 else 0
            for b in pt[0]:
                o = onfield[(season, week, gid, b)]
                o["ps"] += 1 if is_db else 0
                o["s3"] += 1 if down is not None and down >= 3 else 0
        wp, sd = to_float(row.get("wp")), to_float(row.get("score_differential"))
        competitive = wp is None or GT_LOW <= wp <= GT_HIGH
        roof = (row.get("roof") or "").strip().lower()
        who = row.get("rusher_player_id") if is_run else row.get("receiver_player_id") if is_tgt else None
        if not who or who not in backs:
            continue
        c = games[(season, week, gid, who)]
        c["name"] = c.get("name") or (row.get("rusher_player_name") if is_run else row.get("receiver_player_name")) or who
        c["team"], c["opp"] = team, dfn
        fumbled = row.get("fumble") == "1" and (row.get("fumbled_1_player_id") or who) == who
        c["fumbles"] += 1 if fumbled else 0
        success = 1 if row.get("success") == "1" else 0
        yds = to_float(row.get("yards_gained")) or 0.0
        if is_run:
            c["carries"] += 1
            c["r_epa"] += epa
            c["r_succ"] += success
            c["rush_yards"] += yds
            c["rush_tds"] += 1 if row.get("rush_touchdown") == "1" else 0
            c["r_x10"] += 1 if yds >= 10 else 0
            c["r_stuff"] += 1 if yds <= 0 else 0
            if yds >= 15:
                c["bk"] += 1
                c["bk_yds"] += yds
            if competitive:
                bump(run_tab, season, gid, dfn, epa)
                c["cepa"] += epa
                c["cn"] += 1
            else:
                c["gt"] += 1
            conv = row.get("first_down_rush") == "1" or row.get("rush_touchdown") == "1"
            if down is not None and down >= 3:
                c["d3_epa"] += epa
                c["d3_n"] += 1
                if ytg is not None and ytg <= 3:
                    c["sy_n"] += 1
                    c["sy_c"] += 1 if conv else 0
            if yl is not None and yl <= 20:
                c["rzc_epa"] += epa
                c["rzc_n"] += 1
                c["rz_c"] += 1
            if yl is not None and yl <= 5:
                c["gl_n"] += 1
                c["gl_td"] += 1 if row.get("rush_touchdown") == "1" else 0
                c["gl_c"] += 1
            gap, loc = (row.get("run_gap") or "").lower(), (row.get("run_location") or "").lower()
            if gap == "guard" or loc == "middle":
                c["in_epa"] += epa
                c["in_n"] += 1
            elif gap in ("end", "tackle"):
                c["ous_epa"] += epa
                c["ous_n"] += 1
            if loc == "left":
                c["lf_epa"] += epa
                c["lf_n"] += 1
            elif loc == "right":
                c["rt_epa"] += epa
                c["rt_n"] += 1
            if sd is not None:
                c["sd_n"] += 1
                c["lead"] += 1 if sd > 0 else 0
            if roof in ("dome", "closed"):
                c["dome_epa"] += epa
                c["dome_n"] += 1
            elif roof in ("outdoors", "open"):
                c["outd_epa"] += epa
                c["outd_n"] += 1
                wind, temp = to_float(row.get("wind")), to_float(row.get("temp"))
                if (wind is not None and wind >= 15) or (temp is not None and temp <= 32):
                    c["wx_epa"] += epa
                    c["wx_n"] += 1
            if pt is not None and pt[1] is not None:
                if pt[1] <= 6:
                    c["lt_epa"] += epa
                    c["lt_n"] += 1
                elif pt[1] >= 8:
                    c["st_epa"] += epa
                    c["st_n"] += 1
        else:
            comp = row.get("complete_pass") == "1"
            c["targets"] += 1
            c["t_epa"] += epa
            c["t_succ"] += success
            if comp:
                c["receptions"] += 1
                c["rec_yards"] += yds
                c["t_x15"] += 1 if yds >= 15 else 0
                yc, xy = to_float(row.get("yards_after_catch")), to_float(row.get("xyac_mean_yardage"))
                if yc is not None and xy is not None:
                    c["yac"] += yc
                    c["xyac"] += xy
                    c["yac_n"] += 1
            c["rec_tds"] += 1 if row.get("pass_touchdown") == "1" else 0
            ay = to_float(row.get("air_yards"))
            if ay is not None:
                c["ay"] += ay
                c["ay_n"] += 1
            cp = to_float(row.get("cpoe"))
            if cp is not None:
                c["cpoe_sum"] += cp
                c["cpoe_n"] += 1
            if yl is not None and yl <= 20:
                c["rz_t"] += 1
            if competitive:
                bump(rec_tab, season, gid, dfn, epa)
                c["tcepa"] += epa
                c["tcn"] += 1
            else:
                c["gt"] += 1


def metrics(c):
    """Every rate from a game's (or season's) running totals. Missing sources give None."""
    r = lambda a, b: a / b if b else None
    car, tgt, rec = c["carries"], c["targets"], c["receptions"]
    touches = car + tgt
    m = {"touches": touches, "carries": car, "rush_yards": int(c["rush_yards"]), "rush_tds": c["rush_tds"], "targets": tgt, "receptions": rec,
         "rec_yards": int(c["rec_yards"]), "rec_tds": c["rec_tds"], "fumbles": c["fumbles"], "fp": round(c["fp"], 1)}
    m["epa_c"], m["succ_c"], m["expl_c"], m["stuff_c"] = r(c["r_epa"], car), r(c["r_succ"], car), r(c["r_x10"], car), r(c["r_stuff"], car)
    m["fum_t"] = r(c["fumbles"], car + rec)
    m["epa_t"], m["succ_t"], m["expl_t"] = r(c["t_epa"], tgt), r(c["t_succ"], tgt), r(c["t_x15"], tgt)
    m["cpoe_r"] = r(c["cpoe_sum"], c["cpoe_n"])
    m["yacoe"] = r(c["yac"] - c["xyac"], c["yac_n"])
    m["adj_epa_c"] = c["cadj"] / c["cn"] if c["cn"] >= 3 else None
    m["adj_epa_t"] = c["tcadj"] / c["tcn"] if c["tcn"] >= 2 else None
    m["yoe"] = r(c["yoe_w"], c["ngs_att"])
    m["stack_rate"] = r(c["stack_w"], c["ngs_att"])
    m["tlos"] = r(c["tlos_w"], c["ngs_att"])
    m["yac_car"] = r(c["pf_yac"], c["pf_car"])
    m["ybc_car"] = r(c["pf_ybc"], c["pf_car"])
    m["bt_rate"] = r(c["pf_bt"], c["pf_car"])
    m["rbt_rate"] = r(c["pf_rbt"], rec) if c["pf_tgt"] else None
    m["drop_rate"] = r(c["pf_drop"], c["pf_tgt"])
    m["elusive_100"] = (c["pf_bt"] + c["pf_rbt"]) / touches * 100 if c["pf_car"] and touches else None
    m["ypc"] = r(c["rush_yards"], car)
    m["bk_rate"], m["bk_share"] = r(c["bk"], car), r(c["bk_yds"], c["rush_yards"]) if c["rush_yards"] > 0 else None
    for k, n in (("lt", "lt"), ("st", "st"), ("in", "in"), ("ous", "ous"), ("left", "lf"), ("right", "rt"), ("dome", "dome"), ("outd", "outd"), ("wx", "wx")):
        pre = {"left": "lf", "right": "rt"}.get(k, k)
        m["epa_" + k] = r(c[pre + "_epa"], c[n + "_n"])
        m[n + "_n"] = int(c[n + "_n"])
    m["inside_rate"] = r(c["in_n"], c["in_n"] + c["ous_n"])
    m["d3_epa"], m["d3_n"] = r(c["d3_epa"], c["d3_n"]), int(c["d3_n"])
    m["sy_rate"], m["sy_n"] = r(c["sy_c"], c["sy_n"]), int(c["sy_n"])
    m["gl_conv"], m["gl_n"] = r(c["gl_td"], c["gl_n"]), int(c["gl_n"])
    m["rz_epa_c"], m["rzc_n"] = r(c["rzc_epa"], c["rzc_n"]), int(c["rzc_n"])
    m["lead_rate"] = r(c["lead"], c["sd_n"])
    m["gt_rate"] = r(c["gt"], touches)
    m["adot"] = r(c["ay"], c["ay_n"])
    m["tgt_ps"] = r(tgt, c["ps"]) if c["tm_dbp"] else None
    m["epa_ps"] = r(c["t_epa"], c["ps"]) if c["tm_dbp"] else None
    m["ps_rate"] = r(c["ps"], c["tm_dbp"])
    m["s3_rate"] = r(c["s3"], c["tm_s3p"])
    m["car_share"], m["tgt_share"] = r(car, c["tm_rush"]), r(tgt, c["tm_att"])
    m["touch_share"] = r(touches, c["tm_rush"] + c["tm_att"])
    m["rz_share"] = r(c["rz_c"] + c["rz_t"], c["tm_rz"])
    m["gl_share"] = r(c["gl_c"], c["tm_gl"])
    m["snap_share"] = r(c["snap_sum"], c["snap_n"])
    m["fp_g"] = r(c["fp"], c["fp_n"])
    m["fpx_g"] = r(c["fpx"], c["ffx_n"])
    m["fpoe"] = r(c["fpp"] - c["fpx"], c["ffx_n"]) if c["ffx_n"] else None
    m["td_oe"] = r(c["rush_tds"] + c["rec_tds"] - c["td_exp"], c["ffx_n"]) if c["ffx_n"] else None
    m["pen_100"] = r(c["pen"], touches) * 100 if touches else None
    m["avail"], m["grade_sd"] = None, None
    return m


def zstats(rows, spec, ref):
    out = {}
    for k in spec:
        vals = [r[k] for r in ref if r.get(k) is not None]
        out[k] = base.spread(vals) if len(vals) >= 5 else None
    return out


def grade_level(rows, level, rush_spec, rec_spec):
    """Adds component grades, rush_grade, rec_grade, opp_grade, grade and sample to every row, in place."""
    th = MIN[level]
    refc = [r for r in rows if r["carries"] >= th["c"]] or rows
    reft = [r for r in rows if r["targets"] >= th["t"]] or rows
    refo = [r for r in rows if r["touches"] >= th["o"]] or rows
    sr, st = zstats(rows, rush_spec, refc), zstats(rows, rec_spec, reft)
    so = zstats(rows, OPP, refo)

    def comp(r, spec, stats):
        num = den = 0.0
        for k, spec_v in spec.items():
            w, d = spec_v[0], spec_v[1]
            if stats[k] is None or r.get(k) is None:
                continue
            num += w * d * (r[k] - stats[k][0]) / stats[k][1]
            den += w
        return num / den if den else None
    cr = {id(r): comp(r, rush_spec, sr) for r in rows}
    ct = {id(r): comp(r, rec_spec, st) for r in rows}
    cs = {id(r): comp(r, OPP, so) for r in rows}
    stat = lambda d, ref: base.spread([d[id(r)] for r in ref if d[id(r)] is not None]) if len([1 for r in ref if d[id(r)] is not None]) >= 5 else (0.0, 1.0)
    mr, mt, mo = stat(cr, refc), stat(ct, reft), stat(cs, refo)
    for r in rows:
        for spec, stats in ((rush_spec, sr), (rec_spec, st)):
            for k, v in spec.items():
                r[v[2]] = base.to_grade(v[1] * (r[k] - stats[k][0]) / stats[k][1]) if stats[k] is not None and r.get(k) is not None else None
        zr = max(-3, min(3, (cr[id(r)] - mr[0]) / mr[1])) if cr[id(r)] is not None else None
        zt = max(-3, min(3, (ct[id(r)] - mt[0]) / mt[1])) if ct[id(r)] is not None else None
        r["rush_grade"] = base.to_grade(zr) if zr is not None and r["carries"] >= th["showc"] else None
        r["rec_grade"] = base.to_grade(zt) if zt is not None and r["targets"] >= th["showt"] else None
        r["_zr"], r["_zt"] = zr, zt
        r["_zo"] = (cs[id(r)] - mo[0]) / mo[1] if cs[id(r)] is not None else None
        r["opp_grade"] = base.to_grade(max(-3, min(3, r["_zo"]))) if r["_zo"] is not None else None
    raw = {}
    for r in rows:
        wr = r["carries"] if r["_zr"] is not None else 0
        wt = r["targets"] if r["_zt"] is not None else 0
        raw[id(r)] = ((wr * r["_zr"] if wr else 0) + (wt * r["_zt"] if wt else 0)) / (wr + wt) if wr + wt else 0.0
    om, osd = base.spread([raw[id(r)] for r in refo])
    for r in rows:
        r["grade"] = base.to_grade((raw[id(r)] - om) / osd)
        r["sample"] = "full" if r["touches"] >= th["o"] else "small"
        for k in ("_zr", "_zt", "_zo"):
            r.pop(k, None)


def rounded(r):
    for k, v in list(r.items()):
        if isinstance(v, float) and k not in ("fp",):
            r[k] = round(v, ROUND.get(k, 4))
    return r


def out_rows(rows, cols):
    return [{c: ("" if r.get(c) is None else r.get(c)) for c in cols} for r in rows]


def main():
    this = current_season()
    years = list(range(this - YEARS_BACK, this + 1))
    backs, fantasy = src.load_backs(years)
    if not any(backs.values()):
        print("No running backs could be identified (weekly player stats missing); leaving existing files untouched.")
        sys.exit(1)
    games = defaultdict(Counter)
    team_g = defaultdict(Counter)
    onfield = defaultdict(Counter)
    run_tab, rec_tab = new_tables(), new_tables()
    for y in years:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        part = src.load_part(y, backs[y])
        process(text, y, backs[y], part, games, team_g, onfield, run_tab, rec_tab)
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing files untouched.")
        sys.exit(1)
    ids = src.load_pfr_ids()
    ngs = src.load_ngs_rush()
    pfr_r = src.load_pfr_rush(years, ids)
    pfr_c = src.load_pfr_rec(years, ids)
    snaps = src.load_snaps(years, ids)
    ffo = src.load_ffo(years)

    for key in list(games):
        c = games[key]
        if c["carries"] + c["targets"] == 0:
            del games[key]
            continue
        season, week, gid, pl = key
        adjust(c, "c", season, gid, c["opp"], run_tab)
        adjust(c, "tc", season, gid, c["opp"], rec_tab)
        tg = team_g.get((season, week, gid, c["team"]))
        if tg:
            c["tm_rush"], c["tm_att"], c["tm_rz"], c["tm_gl"], c["tm_dbp"], c["tm_s3p"] = tg["rush"], tg["att"], tg["rz"], tg["gl"], tg["dbp"], tg["s3p"]
        o = onfield.get(key)
        if o:
            c["ps"], c["s3"] = o["ps"], o["s3"]
        n = ngs.get((season, week, pl))
        if n and n["yoe"] is not None:
            a = n["att"]
            c["ngs_att"], c["yoe_w"], c["stack_w"], c["tlos_w"] = a, n["yoe"] * a, (n["stack"] or 0) * a, (n["tlos"] or 0) * a
        p = pfr_r.get((season, week, pl))
        if p and p["ybc"] is not None and p["yac"] is not None:
            c["pf_car"], c["pf_ybc"], c["pf_yac"], c["pf_bt"] = p["car"], p["ybc"], p["yac"], p["bt"] or 0.0
        q = pfr_c.get((season, week, pl))
        if q:
            c["pf_tgt"], c["pf_rbt"], c["pf_drop"] = c["targets"], q["bt"] or 0.0, q["drop"] or 0.0
        s = snaps.get((season, week, pl))
        if s is not None:
            c["snap_sum"], c["snap_n"] = s, 1
        fp = fantasy.get((season, week, pl))
        if fp is not None:
            c["fp"], c["fp_n"] = fp, 1
        f = ffo.get((season, week, pl))
        if f:
            c["fpx"], c["td_exp"], c["ffx_n"] = f["fpx"], f["td_exp"], 1
            c["fpp"] = fp if fp is not None else 0.0

    def build(level_games, seasons_level):
        rows = []
        for key, c in level_games.items():
            m = metrics(c)
            m.update({"season": key[0], "gsis_id": key[-1], "name": c["name"], "team": c["team"]})
            if not seasons_level:
                m.update({"week": key[1], "game_id": key[2], "opp": c["opp"]})
            rows.append(m)
        return rows

    game_rows = build(games, False)
    sets = {}
    for tag, rs, rc in (("std", RUSH_STD, REC_STD), ("plus", RUSH_PLUS, REC_PLUS)):
        g = [dict(r) for r in game_rows]
        grade_level(g, "game", rs, rc)
        g.sort(key=lambda r: (r["season"], r["week"], r["team"]), reverse=True)
        sets[tag + "_g"] = g

    swings = defaultdict(list)
    for r in sets["plus_g"]:
        if r["sample"] == "full":
            swings[(r["season"], r["gsis_id"])].append(r["grade"])
    tot, teams, names, n_games = defaultdict(Counter), defaultdict(Counter), {}, Counter()
    for (season, week, gid, pl), c in games.items():
        for k, v in c.items():
            if isinstance(v, (int, float)):
                tot[(season, pl)][k] += v
        teams[(season, pl)][c["team"]] += c["carries"] + c["targets"]
        names[(season, pl)] = c["name"]
        n_games[(season, pl)] += 1
    tgames = Counter()
    for (season, week, gid, team) in team_g:
        tgames[(season, team)] += 1
    season_rows = []
    for (season, pl), c in tot.items():
        m = metrics(c)
        team = teams[(season, pl)].most_common(1)[0][0]
        m.update({"season": season, "gsis_id": pl, "name": names[(season, pl)], "team": team, "games": n_games[(season, pl)]})
        m["avail"] = n_games[(season, pl)] / tgames[(season, team)] if tgames[(season, team)] else None
        sw = swings.get((season, pl), [])
        m["grade_sd"] = statistics.stdev(sw) if len(sw) >= 4 else None
        season_rows.append(m)
    for tag, rs, rc in (("std", RUSH_STD, REC_STD), ("plus", RUSH_PLUS, REC_PLUS)):
        out = []
        for season in sorted({r["season"] for r in season_rows}, reverse=True):
            rows = [dict(r) for r in season_rows if r["season"] == season]
            grade_level(rows, "season", rs, rc)
            rows.sort(key=lambda r: (r["sample"] != "full", -r["grade"], -(r["epa_c"] or 0)))
            for i, r in enumerate(rows):
                r["rank"] = i + 1 if r["sample"] == "full" else ""
            out += rows
        sets[tag + "_s"] = out
    cols = {"std_g": STD_G, "std_s": STD_S, "plus_g": PLUS_G, "plus_s": PLUS_S}
    for k in ("std_g", "std_s", "plus_g", "plus_s"):
        write_csv(OUT[k], out_rows([rounded(dict(r)) for r in sets[k]], cols[k]), cols[k])
    latest = max(r["season"] for r in sets["plus_s"])
    full = [r for r in sets["plus_s"] if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in full if r.get(k) not in (None, ""))
    print("Sources in %d (%d backs graded): Next Gen rushing on %d, PFR rushing on %d, PFR receiving on %d, snap shares on %d, expected fantasy points on %d, "
          "pass-snap role (participation) on %d, box counts on %d." % (latest, len(full), have("yoe"), have("yac_car"), have("drop_rate"), have("snap_share"),
                                                                       have("fpx_g"), have("ps_rate"), have("epa_st")))
    print("Top of this season (standard):", ", ".join("%s %d" % (r["name"], r["grade"]) for r in [x for x in sets["std_s"] if x["season"] == latest and x["sample"] == "full"][:5]))


if __name__ == "__main__":
    main()

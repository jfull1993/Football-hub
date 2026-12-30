"""Our own wide receiver grades, built from free nflverse data. Rebuilt each run; changes nothing else in the hub.
(The same script grades tight ends: run it as  python scripts/fetch_wr_grades.py TE  once the tight end page is switched on.)

Writes (WR shown; TE uses te and tep):
  data/grades_wr_games.csv     standard grades, one row per receiver per game
  data/grades_wr_seasons.csv   standard grades, one row per receiver per season (with rank)
  data/grades_wrp_games.csv    Plus grades and context stats, one row per receiver per game
  data/grades_wrp_seasons.csv  Plus grades and context stats, one row per receiver per season (with rank)

Each receiver gets two 0-100 scores (60 is average, 72 is one standard deviation better, 84 is two):
  Grade              how well he does with the passes thrown his way, per target
  Opportunity score  how much of the passing game runs through him (target share, air yards share, snap share, red zone,
                     third down and end zone shares). It is kept apart from the grade on purpose: opportunity is not skill,
                     but it is what wins lineups.

Standard weights.  EPA per target 40, success rate 20, catch rate over expected 15, yards after catch over expected 15, explosive catches (15+ yards) 10.
Plus weights.      Opponent-adjusted EPA per target 25, EPA per target above his quarterbacks' average to receivers 15, success rate 10,
                   catch over expected 10, YAC over expected 10, Next Gen separation 10, drop rate 5 (fewer), contested catch rate 5,
                   broken tackles per reception 5, explosive catches 5.
If a source is missing for a game, its weight is spread over the rest. Garbage time (win probability under 5% or over 95%) is left out of the adjusted EPA.

These grades describe results. They cannot separate the receiver from his quarterback, his scheme or the coverage he saw."""
import csv
import io
import statistics
import sys
from collections import Counter, defaultdict

import fetch_qb_grades as base
import fetch_rb_grades as rb
import wr_sources as src
from fetch_context import PBP_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

POSCFG = {"WR": dict(positions={"WR"}, tag="wr", boom=20.0, bust=8.0, game_t=4, season_t=50, dmin=(150, 40), opp=None),
          "TE": dict(positions={"TE"}, tag="te", boom=15.0, bust=6.0, game_t=3, season_t=40, dmin=(80, 20),
                     opp={"tgt_share": (0.30, 1), "air_share": (0.10, 1), "snap_share": (0.15, 1), "rz_share": (0.20, 1), "d3_share": (0.15, 1), "ez_share": (0.10, 1)})}
GT_LOW, GT_HIGH = 0.05, 0.95
QB_SHRINK = 60  # targets of league-average play mixed into each quarterback's number
MIN = {"game": dict(t=4), "season": dict(t=50)}

# metric -> (weight, +1 higher is better / -1 lower is better, component grade name)
STD = {"epa_t": (0.40, 1, "g_epa"), "succ_t": (0.20, 1, "g_succ"), "cpoe_r": (0.15, 1, "g_cpoe"), "yacoe": (0.15, 1, "g_yac"), "expl_t": (0.10, 1, "g_expl")}
PLUS = {"adj_epa_t": (0.25, 1, "g_aepa"), "qb_epa_t": (0.15, 1, "g_qba"), "succ_t": (0.10, 1, "g_succ"), "cpoe_r": (0.10, 1, "g_cpoe"), "yacoe": (0.10, 1, "g_yac"),
        "sep": (0.10, 1, "g_sep"), "drop_rate": (0.05, -1, "g_drop"), "co_catch": (0.05, 1, "g_cc"), "rbt_rate": (0.05, 1, "g_rbt"), "expl_t": (0.05, 1, "g_expl")}
OPP = {"tgt_share": (0.30, 1), "air_share": (0.25, 1), "snap_share": (0.15, 1), "rz_share": (0.15, 1), "d3_share": (0.10, 1), "ez_share": (0.05, 1)}

IDS_G = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"]
IDS_S = ["season", "gsis_id", "name", "team", "games"]
VOL = ["targets", "receptions", "rec_yards", "rec_tds", "rush_att", "rush_yards", "fumbles", "fp", "routes"]
STD_METRICS = ["epa_t", "succ_t", "cpoe_r", "yacoe", "expl_t"]
PLUS_METRICS = ["adj_epa_t", "qb_epa_t", "sep", "drop_rate", "co_catch", "rbt_rate"]
COUNTS = ["deep_n", "short_n", "man_n", "zone_n", "c1_n", "c2_n", "c3_n", "c4_n", "rt_n", "rt_deep_n", "rt_mid_n", "rt_quick_n", "rt_scr_n", "ttt_n", "pr_n", "blz_n", "nblz_n",
          "f_pa", "f_pa_n", "f_scr", "f_scr_n", "f_mot", "f_mot_n", "f_co", "pers_n", "p11_n", "po_n", "d3_t", "rz_t", "e_t", "lead_n", "trail_n", "sd_n", "home_n", "away_n",
          "dome_n", "outd_n", "wx_n", "ret_n"]
CTX = ["tgt_share", "air_share", "wopr", "deep_share", "rz_share", "ez_share", "gl_share", "d3_share", "snap_share", "ps_rate", "s3_rate", "tgt_ps", "tprr", "yprr", "fdprr", "epa_pr",
       "adot", "deep_rate", "short_rate", "loc_left", "loc_mid", "loc_right", "epa_deep", "epa_short",
       "ypt", "ypr", "td_t", "rating", "fd_t", "expl20_t", "racr", "yac_rec", "ngs_yacoe", "ngs_xyac", "cushion", "ftn_drop", "co_rate", "cr_rate", "cat_rate",
       "epa_man", "epa_zone", "epa_c1", "epa_c2", "epa_c3", "epa_c4", "rt_deep_rate", "rt_mid_rate", "rt_quick_rate", "rt_scr_rate", "epa_rt_deep", "epa_rt_mid", "epa_rt_quick",
       "ttt", "epa_press", "epa_blz", "epa_nblz", "pa_rate", "epa_pa", "scr_rate", "mot_rate", "epa_mot", "p11_rate", "epa_11", "epa_o11",
       "d3_epa", "d3_conv", "rz_epa", "rz_td", "epa_early", "epa_lead", "epa_trail", "lead_rate", "gt_rate", "epa_home", "epa_away", "epa_dome", "epa_outd", "epa_wx",
       "fp_g", "fpx_g", "fpoe", "td_oe", "fp_tgt", "fp_route", "fp_sd", "boom_rate", "bust_rate",
       "rush_epa", "rush_ypa", "ret_avg", "pen_100", "grade_sd", "avail"]
GRADE_COLS = ["grade", "opp_grade"]
STD_COMPS = [v[2] for v in STD.values()]
PLUS_COMPS = [v[2] for v in PLUS.values()]
STD_G = IDS_G + VOL + STD_METRICS + STD_COMPS + GRADE_COLS + ["sample"]
STD_S = IDS_S + VOL + STD_METRICS + STD_COMPS + GRADE_COLS + ["rank", "sample"]
PLUS_G = IDS_G + VOL + STD_METRICS + PLUS_METRICS + COUNTS + CTX + PLUS_COMPS + GRADE_COLS + ["sample"]
PLUS_S = IDS_S + VOL + STD_METRICS + PLUS_METRICS + COUNTS + CTX + PLUS_COMPS + GRADE_COLS + ["rank", "sample"]
ROUND = {"cpoe_r": 2, "yacoe": 3, "yac_rec": 2, "sep": 2, "cushion": 2, "ngs_yacoe": 3, "ngs_xyac": 2, "adot": 2, "ttt": 2, "rating": 1, "routes": 1, "yprr": 2, "wopr": 3,
         "racr": 3, "ypt": 2, "ypr": 2, "fp_g": 2, "fpx_g": 2, "fpoe": 2, "td_oe": 3, "fp_tgt": 2, "fp_route": 3, "fp_sd": 2, "pen_100": 2, "grade_sd": 2, "ret_avg": 1, "rush_ypa": 2}


def personnel_of(row, pt):
    return src.personnel(row.get("offense_personnel")) or (pt[7] if pt else None)


def process(text, wrs, part, ftn, games, team_g, onfield, rec_tab, qb_tab, qbrec, qbn, lgq):
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
            continue
        season, week, gid = int(float(row["season"])), int(float(row["week"])), row["game_id"]
        team, dfn = norm_team(row.get("posteam") or ""), norm_team(row.get("defteam") or "")
        if not team:
            continue
        if row.get("penalty") == "1" and row.get("penalty_player_id") in wrs and norm_team(row.get("penalty_team") or "") == team:
            c = games[(season, week, gid, row["penalty_player_id"])]
            c["pen"] += 1
            c["name"] = c.get("name") or row.get("penalty_player_name") or row["penalty_player_id"]
            c["team"], c["opp"] = team, dfn
        if row.get("play_type") in ("punt", "kickoff"):
            rid = row.get("punt_returner_player_id") or row.get("kickoff_returner_player_id")
            if rid and rid in wrs:
                c = games[(season, week, gid, rid)]
                c["ret_n"] += 1
                c["ret_yds"] += to_float(row.get("return_yards")) or 0.0
                c["name"] = c.get("name") or row.get("punt_returner_player_name") or row.get("kickoff_returner_player_name") or rid
                c["team"] = c.get("team") or dfn
                c["opp"] = c.get("opp") or team
            continue
        down, yl = to_float(row.get("down")), to_float(row.get("yardline_100"))
        two = row.get("two_point_attempt") == "1"
        kneel = row.get("qb_kneel") == "1" or row.get("qb_spike") == "1"
        is_db = row.get("qb_dropback") == "1" and not kneel and not two
        is_run = row.get("play_type") == "run" and row.get("qb_dropback") != "1" and not kneel and not two
        is_tgt = row.get("pass_attempt") == "1" and row.get("sack") != "1" and not two
        pid = to_float(row.get("play_id"))
        pt = part.get((gid, int(pid))) if part and pid is not None else None
        epa = to_float(row.get("epa"))
        if epa is None:
            continue
        tg = team_g[(season, week, gid, team)]
        tg["opp"] = dfn
        ay = to_float(row.get("air_yards"))
        late = down is not None and down >= 3
        if is_db:
            tg["db"] += 1
        if is_tgt:
            tg["att"] += 1
            tg["ay"] += ay if ay is not None else 0.0
            tg["rz"] += 1 if yl is not None and yl <= 20 else 0
            tg["gl"] += 1 if yl is not None and yl <= 5 else 0
            tg["ez"] += 1 if ay is not None and yl is not None and ay >= yl else 0
            tg["d3"] += 1 if late else 0
            tg["deep"] += 1 if ay is not None and ay >= 20 else 0
        if pt is not None and (is_run or is_db):
            tg["dbp"] += 1 if is_db else 0
            tg["s3p"] += 1 if late else 0
            for w in pt[0]:
                o = onfield[(season, week, gid, w)]
                o["ps"] += 1 if is_db else 0
                o["s3"] += 1 if late else 0
        wp, sd = to_float(row.get("wp")), to_float(row.get("score_differential"))
        competitive = wp is None or GT_LOW <= wp <= GT_HIGH
        yds = to_float(row.get("yards_gained")) or 0.0
        if is_run:
            who = row.get("rusher_player_id")
            if who in wrs:
                c = games[(season, week, gid, who)]
                c["name"] = c.get("name") or row.get("rusher_player_name") or who
                c["team"], c["opp"] = team, dfn
                c["rn"] += 1
                c["rush_e"] += epa
                c["rush_yards"] += yds
                c["rush_tds"] += 1 if row.get("rush_touchdown") == "1" else 0
                c["fumbles"] += 1 if row.get("fumble") == "1" and (row.get("fumbled_1_player_id") or who) == who else 0
            continue
        if not is_tgt:
            continue
        who, qb = row.get("receiver_player_id"), row.get("passer_player_id")
        if not who or who not in wrs:
            continue
        c = games[(season, week, gid, who)]
        c["name"] = c.get("name") or row.get("receiver_player_name") or who
        c["team"], c["opp"] = team, dfn
        comp = row.get("complete_pass") == "1"
        td = row.get("pass_touchdown") == "1"
        success = 1 if row.get("success") == "1" else 0
        c["fumbles"] += 1 if row.get("fumble") == "1" and (row.get("fumbled_1_player_id") or who) == who else 0
        c["targets"] += 1
        c["t_epa"] += epa
        c["t_succ"] += success
        c["ints"] += 1 if row.get("interception") == "1" else 0
        c["rec_tds"] += 1 if td else 0
        conv = row.get("first_down_pass") == "1" or td
        if comp:
            c["receptions"] += 1
            c["rec_yards"] += yds
            c["x15"] += 1 if yds >= 15 else 0
            c["x20"] += 1 if yds >= 20 else 0
            c["fd"] += 1 if conv else 0
            yc, xy = to_float(row.get("yards_after_catch")), to_float(row.get("xyac_mean_yardage"))
            if yc is not None and xy is not None:
                c["yac"] += yc
                c["xyac"] += xy
                c["yac_n"] += 1
        if ay is not None:
            c["ay"] += ay
            c["ay_n"] += 1
            if ay >= 20:
                c["deep_n"] += 1
                c["deep_e"] += epa
            elif ay < 10:
                c["short_n"] += 1
                c["short_e"] += epa
        cp = to_float(row.get("cpoe"))
        if cp is not None:
            c["cpoe_sum"] += cp
            c["cpoe_n"] += 1
        loc = (row.get("pass_location") or "").lower()
        c["loc_l"] += 1 if loc == "left" else 0
        c["loc_m"] += 1 if loc == "middle" else 0
        c["loc_r"] += 1 if loc == "right" else 0
        if yl is not None and yl <= 20:
            c["rz_t"] += 1
            c["rz_e"] += epa
            c["rz_td"] += 1 if td else 0
            c["gl_t"] += 1 if yl <= 5 else 0
        if ay is not None and yl is not None and ay >= yl:
            c["ez_t"] += 1
        if late:
            c["d3_t"] += 1
            c["d3_e"] += epa
            c["d3_c"] += 1 if conv else 0
        elif down is not None:
            c["e_t"] += 1
            c["e_e"] += epa
        if competitive:
            rb.bump(rec_tab, season, gid, dfn, epa)
            c["tcepa"] += epa
            c["tcn"] += 1
        else:
            c["gt"] += 1
        if sd is not None:
            c["sd_n"] += 1
            if sd > 0:
                c["lead_n"] += 1
                c["lead_e"] += epa
            elif sd < 0:
                c["trail_n"] += 1
                c["trail_e"] += epa
        if norm_team(row.get("home_team") or "") == team:
            c["home_n"] += 1
            c["home_e"] += epa
        else:
            c["away_n"] += 1
            c["away_e"] += epa
        roof = (row.get("roof") or "").strip().lower()
        if roof in ("dome", "closed"):
            c["dome_n"] += 1
            c["dome_e"] += epa
        elif roof in ("outdoors", "open"):
            c["outd_n"] += 1
            c["outd_e"] += epa
            wind, temp = to_float(row.get("wind")), to_float(row.get("temp"))
            if (wind is not None and wind >= 15) or (temp is not None and temp <= 32):
                c["wx_n"] += 1
                c["wx_e"] += epa
        if qb:
            for tab, key in ((qb_tab, (season, qb)), (qbrec, (season, qb, who)), (lgq, season)):
                tab[key][0] += epa
                tab[key][1] += 1
            qbn[(season, week, gid, who)][qb] += 1
            c["qb_e"] += epa
            c["qb_n"] += 1
        f = ftn.get((gid, int(pid))) if ftn and pid is not None else None
        if f:
            for key in ("co", "cat", "cr", "dr", "pa", "scr", "mot"):
                v = f.get(key)
                if v is None:
                    continue
                c["f_%s_n" % key] += 1
                if v:
                    c["f_" + key] += 1
                    c["f_%s_e" % key] += epa
                    if key == "co":
                        c["f_co_c"] += 1 if comp else 0
        blz = None
        if pt is not None and pt[4] is not None:
            blz = pt[4] >= 5
        elif f and f.get("nbl") is not None:
            blz = f["nbl"] >= 1
        if blz is not None:
            k = "blz" if blz else "nblz"
            c[k + "_n"] += 1
            c[k + "_e"] += epa
        if pt is not None:
            route, man_zone, cover, tt, press = pt[1], pt[2], pt[3], pt[5], pt[6]
            if route:
                c["rt_n"] += 1
                grp = src.ROUTE_GROUP.get(route)
                if grp:
                    c["rt_%s_n" % grp] += 1
                    c["rt_%s_e" % grp] += epa
            if man_zone:
                c[man_zone + "_n"] += 1
                c[man_zone + "_e"] += epa
            if cover:
                c["c%s_n" % cover] += 1
                c["c%s_e" % cover] += epa
            if tt is not None:
                c["ttt_sum"] += tt
                c["ttt_n"] += 1
            if press:
                c["pr_n"] += 1
                c["pr_e"] += epa
        pers = personnel_of(row, pt)
        if pers:
            c["pers_n"] += 1
            if pers == (1, 1, 3):
                c["p11_n"] += 1
                c["p11_e"] += epa
            else:
                c["po_n"] += 1
                c["po_e"] += epa


def rating(att, cmp_, yds, td, ints):
    """NFL passer rating of the passes thrown to him."""
    if att <= 0:
        return None
    cl = lambda x: max(0.0, min(2.375, x))
    return (cl((cmp_ / att - 0.3) * 5) + cl((yds / att - 3) * 0.25) + cl(td / att * 20) + cl(2.375 - ints / att * 25)) / 6 * 100


def metrics(c):
    """Every rate from a game's (or season's) running totals. Missing sources give None."""
    r = lambda a, b: a / b if b else None
    tgt, rec = c["targets"], c["receptions"]
    m = {"targets": int(tgt), "receptions": int(rec), "rec_yards": int(c["rec_yards"]), "rec_tds": int(c["rec_tds"]), "rush_att": int(c["rn"]),
         "rush_yards": int(c["rush_yards"]), "fumbles": int(c["fumbles"]), "fp": round(c["fp"], 1), "routes": round(c["routes"], 1)}
    m["epa_t"], m["succ_t"], m["expl_t"], m["expl20_t"] = r(c["t_epa"], tgt), r(c["t_succ"], tgt), r(c["x15"], tgt), r(c["x20"], tgt)
    m["cpoe_r"] = r(c["cpoe_sum"], c["cpoe_n"])
    m["yacoe"], m["yac_rec"] = r(c["yac"] - c["xyac"], c["yac_n"]), r(c["yac"], c["yac_n"])
    m["adj_epa_t"] = c["tcadj"] / c["tcn"] if c["tcn"] >= 2 else None
    m["qb_epa_t"] = r(c["qb_e"] - c["qbexp"], c["qb_n"]) if c["qb_n"] else None
    m["ypt"], m["ypr"], m["td_t"], m["fd_t"] = r(c["rec_yards"], tgt), r(c["rec_yards"], rec), r(c["rec_tds"], tgt), r(c["fd"], tgt)
    m["rating"] = rating(tgt, rec, c["rec_yards"], c["rec_tds"], c["ints"])
    m["racr"] = r(c["rec_yards"], c["ay"]) if c["ay"] > 0 else None
    m["sep"], m["cushion"] = r(c["sep_w"], c["ngs_t"]), r(c["cush_w"], c["ngs_t"])
    m["ngs_yacoe"], m["ngs_xyac"] = r(c["yoe_w"], c["ngs_r"]), r(c["xyac_w"], c["ngs_r"])
    m["drop_rate"] = r(c["pf_drop"], c["pf_tgt"])
    m["rbt_rate"] = r(c["pf_rbt"], rec) if c["pf_tgt"] else None
    m["co_rate"], m["co_catch"] = r(c["f_co"], c["f_co_n"]), r(c["f_co_c"], c["f_co"])
    m["cat_rate"], m["cr_rate"], m["ftn_drop"] = r(c["f_cat"], c["f_cat_n"]), r(c["f_cr"], c["f_cr_n"]), r(c["f_dr"], c["f_dr_n"])
    m["pa_rate"], m["scr_rate"], m["mot_rate"] = r(c["f_pa"], c["f_pa_n"]), r(c["f_scr"], c["f_scr_n"]), r(c["f_mot"], c["f_mot_n"])
    m["epa_pa"], m["epa_mot"] = r(c["f_pa_e"], c["f_pa"]), r(c["f_mot_e"], c["f_mot"])
    m["adot"] = r(c["ay"], c["ay_n"])
    m["deep_rate"], m["short_rate"] = r(c["deep_n"], c["ay_n"]), r(c["short_n"], c["ay_n"])
    m["epa_deep"], m["epa_short"] = r(c["deep_e"], c["deep_n"]), r(c["short_e"], c["short_n"])
    ln = c["loc_l"] + c["loc_m"] + c["loc_r"]
    m["loc_left"], m["loc_mid"], m["loc_right"] = r(c["loc_l"], ln), r(c["loc_m"], ln), r(c["loc_r"], ln)
    for k in ("man", "zone", "c1", "c2", "c3", "c4", "blz", "nblz", "pr"):
        m["epa_" + k] = r(c[k + "_e"], c[k + "_n"])
    m["epa_press"] = m.pop("epa_pr")
    for g in ("deep", "mid", "quick", "scr"):
        m["rt_%s_rate" % g] = r(c["rt_%s_n" % g], c["rt_n"])
    for g in ("deep", "mid", "quick"):
        m["epa_rt_" + g] = r(c["rt_%s_e" % g], c["rt_%s_n" % g])
    m["ttt"] = r(c["ttt_sum"], c["ttt_n"])
    m["p11_rate"], m["epa_11"], m["epa_o11"] = r(c["p11_n"], c["pers_n"]), r(c["p11_e"], c["p11_n"]), r(c["po_e"], c["po_n"])
    m["d3_epa"], m["d3_conv"] = r(c["d3_e"], c["d3_t"]), r(c["d3_c"], c["d3_t"])
    m["rz_epa"], m["rz_td"], m["epa_early"] = r(c["rz_e"], c["rz_t"]), r(c["rz_td"], c["rz_t"]), r(c["e_e"], c["e_t"])
    m["epa_lead"], m["epa_trail"], m["lead_rate"] = r(c["lead_e"], c["lead_n"]), r(c["trail_e"], c["trail_n"]), r(c["lead_n"], c["sd_n"])
    m["gt_rate"] = r(c["gt"], tgt)
    for k, n in (("home", "home"), ("away", "away"), ("dome", "dome"), ("outd", "outd"), ("wx", "wx")):
        m["epa_" + k] = r(c[n + "_e"], c[n + "_n"])
    m["tgt_share"], m["air_share"] = r(tgt, c["tm_att"]), r(c["ay"], c["tm_ay"]) if c["tm_ay"] > 0 else None
    m["wopr"] = 1.4 * m["tgt_share"] + 0.7 * m["air_share"] if m["tgt_share"] is not None and m["air_share"] is not None else None
    m["deep_share"], m["rz_share"], m["ez_share"] = r(c["deep_n"], c["tm_deep"]), r(c["rz_t"], c["tm_rz"]), r(c["ez_t"], c["tm_ez"])
    m["gl_share"], m["d3_share"] = r(c["gl_t"], c["tm_gl"]), r(c["d3_t"], c["tm_d3"])
    m["snap_share"] = r(c["snap_sum"], c["snap_n"])
    m["ps_rate"], m["s3_rate"] = r(c["ps"], c["tm_dbp"]), r(c["s3"], c["tm_s3p"])
    m["tgt_ps"] = r(tgt, c["ps"]) if c["tm_dbp"] else None
    rt = c["routes"]
    m["tprr"], m["yprr"], m["fdprr"], m["epa_pr"] = (r(tgt, rt), r(c["rec_yards"], rt), r(c["fd"], rt), r(c["t_epa"], rt)) if rt > 0 else (None, None, None, None)
    m["fp_g"], m["fpx_g"] = r(c["fp"], c["fp_n"]), r(c["fpx"], c["ffx_n"])
    m["fpoe"] = r(c["fpp"] - c["fpx"], c["ffx_n"]) if c["ffx_n"] else None
    m["td_oe"] = r(c["rec_tds"] + c["rush_tds"] - c["td_exp"], c["ffx_n"]) if c["ffx_n"] else None
    m["fp_tgt"], m["fp_route"] = r(c["fp"], tgt) if c["fp_n"] else None, r(c["fp"], rt) if c["fp_n"] and rt > 0 else None
    m["rush_epa"], m["rush_ypa"] = r(c["rush_e"], c["rn"]), r(c["rush_yards"], c["rn"])
    m["ret_avg"] = r(c["ret_yds"], c["ret_n"])
    m["pen_100"] = r(c["pen"], tgt) * 100 if tgt else None
    m["fp_sd"], m["boom_rate"], m["bust_rate"], m["avail"], m["grade_sd"] = None, None, None, None, None
    for k in COUNTS:
        m[k] = int(c[k])
    return m


def grade_level(rows, level, spec):
    """Adds component grades, grade, opp_grade and sample to every row, in place."""
    th = MIN[level]
    ref = [r for r in rows if r["targets"] >= th["t"]] or rows
    st, so = rb.zstats(rows, spec, ref), rb.zstats(rows, OPP, ref)

    def comp(r, sp, stats):
        num = den = 0.0
        for k, v in sp.items():
            if stats[k] is None or r.get(k) is None:
                continue
            num += v[0] * v[1] * (r[k] - stats[k][0]) / stats[k][1]
            den += v[0]
        return num / den if den else None
    ct = {id(r): comp(r, spec, st) for r in rows}
    cs = {id(r): comp(r, OPP, so) for r in rows}

    def stat(d):
        vals = [d[id(r)] for r in ref if d[id(r)] is not None]
        return base.spread(vals) if len(vals) >= 5 else (0.0, 1.0)
    mt, mo = stat(ct), stat(cs)
    for r in rows:
        for k, v in spec.items():
            r[v[2]] = base.to_grade(v[1] * (r[k] - st[k][0]) / st[k][1]) if st[k] is not None and r.get(k) is not None else None
        z = max(-3, min(3, (ct[id(r)] - mt[0]) / mt[1])) if ct[id(r)] is not None else 0.0
        r["grade"] = base.to_grade(z)
        r["opp_grade"] = base.to_grade(max(-3, min(3, (cs[id(r)] - mo[0]) / mo[1]))) if cs[id(r)] is not None else None
        r["sample"] = "full" if r["targets"] >= th["t"] else "small"


def rounded(r):
    for k, v in list(r.items()):
        if isinstance(v, float) and k != "fp":
            r[k] = round(v, ROUND.get(k, 4))
    return r


def out_rows(rows, cols):
    return [{c: ("" if r.get(c) is None else r.get(c)) for c in cols} for r in rows]


def main():
    global OPP, MIN
    pos = (sys.argv[1] if len(sys.argv) > 1 else "WR").upper()
    if pos not in POSCFG:
        print("Unknown position %s (use WR or TE)" % pos)
        sys.exit(1)
    cfg = POSCFG[pos]
    tag = cfg["tag"]
    if cfg["opp"]:
        OPP = cfg["opp"]
    MIN = {"game": dict(t=cfg["game_t"]), "season": dict(t=cfg["season_t"])}
    out = {"std_g": "data/grades_%s_games.csv" % tag, "std_s": "data/grades_%s_seasons.csv" % tag,
           "plus_g": "data/grades_%sp_games.csv" % tag, "plus_s": "data/grades_%sp_seasons.csv" % tag}
    this = current_season()
    years = list(range(this - YEARS_BACK, this + 1))
    wrs_by_year, fantasy = src.load_players(years, cfg["positions"])
    if not any(wrs_by_year.values()):
        print("No %s players could be identified (weekly player stats missing); leaving existing files untouched." % pos)
        sys.exit(1)
    games, team_g, onfield = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    rec_tab = rb.new_tables()
    qb_tab, qbrec, lgq = (defaultdict(lambda: [0.0, 0]) for _ in range(3))
    qbn = defaultdict(Counter)
    for y in years:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        part = src.load_part(y, wrs_by_year[y])
        ftn = src.load_ftn(y)
        process(text, wrs_by_year[y], part, ftn, games, team_g, onfield, rec_tab, qb_tab, qbrec, qbn, lgq)
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing files untouched.")
        sys.exit(1)
    ids = src.load_pfr_ids()
    ngs = src.load_ngs_rec()
    pfr_c = src.load_pfr_rec(years, ids)
    snaps = src.load_snaps(years, ids)
    ffo = src.load_ffo(years, cfg["positions"])

    for key in list(games):
        c = games[key]
        if c["targets"] + c["rn"] + c["ret_n"] == 0:
            del games[key]
            continue
        if c["targets"] == 0:
            continue
        season, week, gid, pl = key
        rb.adjust(c, "tc", season, gid, c["opp"], rec_tab)
        lg = lgq[season]
        lavg = lg[0] / lg[1] if lg[1] else 0.0
        for q, n in qbn.get(key, {}).items():
            qe, qn = qb_tab[(season, q)]
            re_, rn_ = qbrec[(season, q, pl)]
            c["qbexp"] += n * ((qe - re_) + QB_SHRINK * lavg) / ((qn - rn_) + QB_SHRINK)
        tg = team_g.get((season, week, gid, c["team"]))
        if tg:
            for k_t, k_c in (("att", "tm_att"), ("ay", "tm_ay"), ("rz", "tm_rz"), ("gl", "tm_gl"), ("ez", "tm_ez"), ("d3", "tm_d3"), ("deep", "tm_deep"), ("dbp", "tm_dbp"), ("s3p", "tm_s3p")):
                c[k_c] = tg[k_t]
        o = onfield.get(key)
        if o:
            c["ps"], c["s3"] = o["ps"], o["s3"]
        n = ngs.get((season, week, pl))
        if n and n["sep"] is not None:
            t_, r_ = n["t"], n["r"]
            c["ngs_t"], c["ngs_r"], c["sep_w"], c["cush_w"] = t_, r_, n["sep"] * t_, (n["cush"] or 0.0) * t_
            c["yoe_w"], c["xyac_w"] = (n["yoe"] or 0.0) * r_, (n["xyac"] or 0.0) * r_
        q = pfr_c.get((season, week, pl))
        if q:
            c["pf_tgt"], c["pf_rbt"], c["pf_drop"] = c["targets"], q["bt"] or 0.0, q["drop"] or 0.0
        s = snaps.get((season, week, pl))
        if s is not None:
            c["snap_sum"], c["snap_n"] = s, 1
            if tg:
                c["routes"] = s * tg["db"]
        fp = fantasy.get((season, week, pl))
        if fp is not None:
            c["fp"], c["fp_n"] = fp, 1
        f = ffo.get((season, week, pl))
        if f:
            c["fpx"], c["td_exp"], c["ffx_n"] = f["fpx"], f["td_exp"], 1
            c["fpp"] = fp if fp is not None else 0.0

    game_rows = []
    for key, c in games.items():
        if c["targets"] == 0:
            continue
        m = metrics(c)
        m.update({"season": key[0], "gsis_id": key[-1], "name": c["name"], "team": c["team"], "week": key[1], "game_id": key[2], "opp": c["opp"]})
        game_rows.append(m)
    sets = {}
    for tag2, spec in (("std", STD), ("plus", PLUS)):
        g = [dict(r) for r in game_rows]
        grade_level(g, "game", spec)
        g.sort(key=lambda r: (r["season"], r["week"], r["team"]), reverse=True)
        sets[tag2 + "_g"] = g

    swings, fps = defaultdict(list), defaultdict(list)
    for r in sets["plus_g"]:
        if r["sample"] == "full":
            swings[(r["season"], r["gsis_id"])].append(r["grade"])
    tot, teams, names, n_games = defaultdict(Counter), defaultdict(Counter), {}, Counter()
    for (season, week, gid, pl), c in games.items():
        for k, v in c.items():
            if isinstance(v, (int, float)):
                tot[(season, pl)][k] += v
        teams[(season, pl)][c["team"]] += c["targets"] + c["rn"]
        names[(season, pl)] = c["name"]
        if c["targets"] > 0:
            n_games[(season, pl)] += 1
            if c["fp_n"]:
                fps[(season, pl)].append(c["fp"])
    tgames = Counter()
    for (season, week, gid, team) in team_g:
        tgames[(season, team)] += 1
    season_rows = []
    for (season, pl), c in tot.items():
        if c["targets"] == 0:
            continue
        m = metrics(c)
        team = teams[(season, pl)].most_common(1)[0][0]
        m.update({"season": season, "gsis_id": pl, "name": names[(season, pl)], "team": team, "games": n_games[(season, pl)]})
        m["avail"] = n_games[(season, pl)] / tgames[(season, team)] if tgames[(season, team)] else None
        sw = swings.get((season, pl), [])
        m["grade_sd"] = statistics.stdev(sw) if len(sw) >= 4 else None
        fl = fps.get((season, pl), [])
        if len(fl) >= 6:
            m["fp_sd"] = statistics.stdev(fl)
            m["boom_rate"] = sum(1 for x in fl if x >= cfg["boom"]) / len(fl)
            m["bust_rate"] = sum(1 for x in fl if x < cfg["bust"]) / len(fl)
        season_rows.append(m)
    for tag2, spec in (("std", STD), ("plus", PLUS)):
        res = []
        for season in sorted({r["season"] for r in season_rows}, reverse=True):
            rows = [dict(r) for r in season_rows if r["season"] == season]
            grade_level(rows, "season", spec)
            rows.sort(key=lambda r: (r["sample"] != "full", -r["grade"], -(r["epa_t"] or 0)))
            for i, r in enumerate(rows):
                r["rank"] = i + 1 if r["sample"] == "full" else ""
            res += rows
        sets[tag2 + "_s"] = res
    cols = {"std_g": STD_G, "std_s": STD_S, "plus_g": PLUS_G, "plus_s": PLUS_S}
    for k in ("std_g", "std_s", "plus_g", "plus_s"):
        write_csv(out[k], out_rows([rounded(dict(r)) for r in sets[k]], cols[k]), cols[k])
    latest = max(r["season"] for r in sets["plus_s"])
    full = [r for r in sets["plus_s"] if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in full if r.get(k) not in (None, ""))
    print("Sources in %d (%d %s graded): Next Gen separation on %d, PFR drops on %d, FTN charting on %d, route data on %d, man/zone on %d, snap shares on %d, expected fantasy points on %d, "
          "pass-snap role (participation) on %d." % (latest, len(full), pos, have("sep"), have("drop_rate"), have("co_rate"), have("rt_deep_rate"), have("epa_man"),
                                                     have("snap_share"), have("fpx_g"), have("ps_rate")))
    print("Top of this season (standard):", ", ".join("%s %d" % (r["name"], r["grade"]) for r in [x for x in sets["std_s"] if x["season"] == latest and x["sample"] == "full"][:5]))


if __name__ == "__main__":
    main()

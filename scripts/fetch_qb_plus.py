"""Quarterback grades PLUS: the same free nflverse play-by-play, with extra measures layered on. Changes nothing else in the hub.

Writes:
  data/grades_qbp_games.csv    one row per quarterback per game
  data/grades_qbp_seasons.csv  one row per quarterback per season (with rank)

What is added to the standard grade:
  Opponent-adjusted EPA   each game's EPA is moved up or down by how tough that defense has been to every other quarterback.
                          Garbage time (win probability under 5% or over 95%) is left out of this number.
  Turnover rate           interceptions plus ALL fumbles by the quarterback, whoever recovered them (recoveries are luck)
  Rushing EPA             points added on designed quarterback runs (scrambles are already in the dropbacks), per dropback
  Interception-worthy     share of throws charted as interception-worthy (FTN charting), a steadier read than actual interceptions
  Pressure-to-sack rate   share of pressures (Pro Football Reference charting) that ended in a sack, how he handles pressure
  Bad-throw rate          share of throws charted as not catchable with normal effort (Pro Football Reference charting)
  Catchable-ball rate     share of non-throwaway throws charted as catchable (FTN charting)
  QB-fault sack rate      share of dropbacks ending in a sack that charters blamed on the quarterback (FTN charting)
And these are shown for context but do not change the grade:
  EPA against the blitz and without one (FTN charting), third and fourth down EPA, red zone EPA, win probability added
  Air EPA and YAC EPA per completion, EPA on short, middle and deep throws, share of dropbacks while trailing
  EPA indoors, outdoors and in rough weather (wind 15+ mph or 32 degrees or colder)
  Created receptions (FTN), fantasy points per game, expected fantasy points and the gap (nflverse ff_opportunity)
  Game-to-game swing: the spread of his game grades in a season
  EPA with and without play-action, from shotgun and under center, out of the pocket and in it
  Share of dropbacks in garbage time; sacks that were not his fault per dropback (his line)
  Receivers: average separation and yards after the catch above expected, weighted by targets (Next Gen Stats)
  EPA under pressure, with a clean pocket, against man and against zone, when the nflverse participation file has them for the season
  Hit or sack rate        sacks plus quarterback hits per dropback (a line and pocket measure)
  Play-action, throwaway, out-of-pocket and receiver-drop rates (FTN charting)
  Time to throw, aggressiveness, average intended air yards (NFL Next Gen Stats)
  Pressure rate and blitz rate faced (Pro Football Reference charting)
  Contested-ball rate and completion rate on contested throws (FTN charting)

Weights: adjusted EPA 35, completion over expected 14, success rate 9, rushing EPA 9, sack rate 1, QB-fault sack rate 2, pressure-to-sack rate 4,
turnover rate 5, interception-worthy rate 7, bad-throw rate 4, catchable-ball rate 5, explosive rate 5. If a source is missing for a game, its weight is spread over the rest.
Every extra source is optional: if a download fails the run carries on and says so in the log."""
import csv
import io
import math
import statistics
import sys
from collections import Counter, defaultdict

import fetch_qb_grades as base
from fetch_context import BASE, PBP_URLS, PLAYERS_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

OUT_GAMES = "data/grades_qbp_games.csv"
OUT_SEASONS = "data/grades_qbp_seasons.csv"
FTN_URLS = [BASE + "ftn_charting/ftn_charting_{y}.csv", BASE + "ftn_charting/ftn_charting_{y}.csv.gz"]
PFR_URLS = [BASE + "pfr_advstats/advstats_week_pass_{y}.csv", BASE + "pfr_advstats/advstats_week_pass_{y}.csv.gz"]
NGSR_URLS = [BASE + "nextgen_stats/ngs_receiving.csv.gz", BASE + "nextgen_stats/ngs_receiving.csv"]
PART_URLS = [BASE + "pbp_participation/pbp_participation_{y}.csv", BASE + "pbp_participation/pbp_participation_{y}.csv.gz"]
GT_LOW, GT_HIGH = 0.05, 0.95  # win probability outside this range is garbage time
NGS_URLS = [BASE + "nextgen_stats/ngs_passing.csv.gz", BASE + "nextgen_stats/ngs_passing.csv"]
FFO_URLS = ["https://github.com/ffverse/ffopportunity/releases/download/latest-data/ep_weekly_{y}.csv", "https://github.com/ffverse/ffopportunity/releases/download/latest-data/ep_weekly_{y}.csv.gz"]
SHRINK = 100  # dropbacks of league-average play mixed into each defense's number, so early weeks are not over-trusted

# metric -> (weight, +1 higher is better / -1 lower is better, short name for its component grade)
PLUS = {"adj_epa_db": (0.35, 1, "g_aepa"), "cpoe": (0.14, 1, "g_cpoe"), "success": (0.09, 1, "g_succ"), "rush_epa_db": (0.09, 1, "g_rush"),
        "sack_rate": (0.01, -1, "g_sack"), "qbf_rate": (0.02, -1, "g_qbf"), "p2s_rate": (0.04, -1, "g_p2s"), "to_rate": (0.05, -1, "g_to"),
        "iw_rate": (0.07, -1, "g_iw"), "bad_rate": (0.04, -1, "g_bad"), "catch_rate": (0.05, 1, "g_catch"), "expl_rate": (0.05, 1, "g_expl")}
INFO = ["hit_rate", "pa_rate", "ta_rate", "drop_rate", "oop_rate", "ttt", "aggr", "iay", "press_rate", "p2s_rate", "blitz_rate", "bad_rate", "co_rate", "co_cmp"]
CORE = ["epa_db", "cpoe", "success", "sack_rate", "to_rate", "expl_rate"]
CTX = ["created_rate", "epa_blitz", "bl_n", "epa_noblitz", "nb_n", "wpa_100", "third_epa", "third_n", "rz_epa", "rz_n", "air_epa", "yac_epa",
       "epa_short", "sh_n", "epa_mid", "md_n", "epa_deep", "dp_n", "trail_rate", "epa_dome", "dome_n", "epa_out", "out_n", "epa_wx", "wx_n",
       "fp_g", "fpx_g", "fpoe", "grade_sd",
       "gt_rate", "epa_pa", "pa_n", "epa_npa", "npa_n", "epa_sg", "sg_n", "epa_uc", "uc_n", "epa_oo", "oo_n", "epa_pk", "pk_n", "line_sack_rate",
       "rec_sep", "rec_yacoe", "epa_prs", "prs_n", "epa_cln", "cln_n", "epa_man", "man_n", "epa_zone", "zone_n"]
NEW = ["adj_epa_db", "rush_epa_db", "rushes", "iw_rate", "qbf_rate", "catch_rate"] + INFO + CTX
COMPS = [v[2] for v in PLUS.values()]
FIRST = ["dropbacks", "attempts", "completions", "yards", "tds", "ints", "sacks"]
GAME_COLS = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"] + FIRST + CORE + NEW + COMPS + ["grade", "sample"]
SEASON_COLS = ["season", "gsis_id", "name", "team", "games"] + FIRST + CORE + NEW + COMPS + ["grade", "rank", "sample"]
ROUND = {"cpoe": 2, "ttt": 2, "aggr": 1, "iay": 1, "wpa_100": 3, "fp_g": 2, "fpx_g": 2, "fpoe": 2, "grade_sd": 2, "rec_sep": 2, "rec_yacoe": 2}
COUNTS = ("rushes", "bl_n", "nb_n", "third_n", "rz_n", "sh_n", "md_n", "dp_n", "dome_n", "out_n", "wx_n", "pa_n", "npa_n", "sg_n", "uc_n", "oo_n", "pk_n", "prs_n", "cln_n", "man_n", "zone_n")


def truthy(v):
    return str(v).strip().lower() in ("1", "1.0", "true", "t")


def load_ftn(y):
    """Charting flags keyed by (game_id, play_id). Returns {} if the file or its columns are not there."""
    try:
        text = download(FTN_URLS, y)
    except Exception as e:
        print("  %d: FTN charting not available (%s)" % (y, e))
        return {}
    out = {}
    cols = None
    for row in csv.DictReader(io.StringIO(text)):
        if cols is None:
            cols = set(row.keys())
            if not {"nflverse_game_id", "nflverse_play_id"} <= cols:
                print("  %d: FTN charting has no nflverse ids; skipped" % y)
                return {}
            want = ["is_interception_worthy", "is_throw_away", "is_play_action", "is_drop", "is_qb_out_of_pocket", "is_contested_ball",
                    "is_catchable_ball", "is_created_reception", "is_qb_fault_sack", "n_blitzers"]
            lack = [w for w in want if w not in cols]
            if lack:
                print("  %d: FTN charting has no column(s): %s" % (y, ", ".join(lack)))
        pid = to_float(row.get("nflverse_play_id"))
        if pid is None:
            continue
        flag = lambda n: truthy(row.get(n)) if n in row else None
        nbl = to_float(row.get("n_blitzers")) if "n_blitzers" in row else None
        out[(row["nflverse_game_id"], int(pid))] = {
            "iw": truthy(row.get("is_interception_worthy")), "ta": truthy(row.get("is_throw_away")), "pa": truthy(row.get("is_play_action")),
            "dr": truthy(row.get("is_drop")), "oop": truthy(row.get("is_qb_out_of_pocket")), "co": truthy(row.get("is_contested_ball")),
            "cat": flag("is_catchable_ball"), "cr": flag("is_created_reception"), "qbf": flag("is_qb_fault_sack"), "nbl": nbl}
    print("  %d: FTN charting loaded (%d plays)" % (y, len(out)))
    return out


def load_ngs():
    """Next Gen Stats passing by (season, week, gsis_id), regular season weeks only."""
    try:
        text = download(NGS_URLS)
    except Exception as e:
        print("  Next Gen Stats not available (%s)" % e)
        return {}
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        wk = to_float(row.get("week"))
        if row.get("season_type") not in (None, "", "REG") or not wk or wk < 1:
            continue
        gid = row.get("player_gsis_id")
        att = to_float(row.get("attempts"))
        if not gid or not att:
            continue
        out[(int(float(row["season"])), int(wk), gid)] = {"att": att, "ttt": to_float(row.get("avg_time_to_throw")),
                                                          "aggr": to_float(row.get("aggressiveness")), "iay": to_float(row.get("avg_intended_air_yards"))}
    print("  Next Gen Stats loaded (%d quarterback-games)" % len(out))
    return out


def pick(row, names):
    for n in names:
        if n in row and row[n] not in (None, ""):
            return to_float(row[n])
    return None


def load_pfr(years):
    """Pro Football Reference weekly passing charting by (season, week, gsis_id): pressures, blitzes, bad throws.
    PFR ids are matched to nflverse ids through the players file. Returns {} if anything is missing."""
    try:
        pfr_to_gsis = {}
        for r in csv.DictReader(io.StringIO(download(PLAYERS_URLS))):
            if r.get("pfr_id") and r.get("gsis_id"):
                pfr_to_gsis[r["pfr_id"]] = r["gsis_id"]
    except Exception as e:
        print("  PFR charting skipped: no player id list (%s)" % e)
        return {}
    out = {}
    for y in years:
        try:
            text = download(PFR_URLS, y)
        except Exception as e:
            print("  %d: PFR charting not available (%s)" % (y, e))
            continue
        seen = rows = matched = 0
        for row in csv.DictReader(io.StringIO(text)):
            seen += 1
            if row.get("game_type") not in (None, "", "REG"):
                continue
            pid = row.get("pfr_player_id") or row.get("pfr_id") or ""
            wk = pick(row, ["week"])
            press = pick(row, ["times_pressured", "pressures"])
            if seen == 1 and press is None:
                print("  %d: PFR file has no pressure column; columns are: %s" % (y, ", ".join(list(row.keys())[:30])))
            if not pid or wk is None or press is None:
                continue
            rows += 1
            gid = pfr_to_gsis.get(pid)
            if not gid:
                continue
            matched += 1
            out[(y, int(wk), gid)] = {"press": press, "blitz": pick(row, ["times_blitzed"]) or 0.0,
                                      "bad": pick(row, ["passing_bad_throws", "bad_throws"]) or 0.0}
        print("  %d: PFR charting loaded (%d quarterback-games, %d matched to ids)" % (y, rows, matched))
    return out


def load_ngs_rec():
    """Receiver quality by (season, week, team): targets-weighted separation and yards after catch above expected (Next Gen Stats)."""
    try:
        text = download(NGSR_URLS)
    except Exception as e:
        print("  Next Gen receiving not available (%s)" % e)
        return {}
    out = defaultdict(lambda: [0.0, 0.0, 0.0])
    n = 0
    for row in csv.DictReader(io.StringIO(text)):
        wk = to_float(row.get("week"))
        if row.get("season_type") not in (None, "", "REG") or not wk or wk < 1:
            continue
        t = to_float(row.get("targets"))
        sep, yo = to_float(row.get("avg_separation")), to_float(row.get("avg_yac_above_expectation"))
        team = norm_team(row.get("team_abbr") or "")
        if not t or not team or sep is None:
            continue
        o = out[(int(float(row["season"])), int(wk), team)]
        o[0] += t
        o[1] += sep * t
        o[2] += (yo or 0.0) * t
        n += 1
    print("  Next Gen receiving loaded (%d receiver-games)" % n)
    return out


def load_part(y):
    """Participation by (game_id, play_id): was he pressured, and was the coverage man or zone. {} if the file or columns are missing."""
    try:
        text = download(PART_URLS, y)
    except Exception as e:
        print("  %d: participation file not available (%s)" % (y, e))
        return {}
    out = {}
    seen = prs = mz = 0
    for row in csv.DictReader(io.StringIO(text)):
        seen += 1
        gid, pid = row.get("nflverse_game_id") or row.get("old_game_id"), to_float(row.get("play_id"))
        if not gid or pid is None:
            continue
        wp = (row.get("was_pressure") or "").strip().lower()
        pr = True if wp in ("true", "1", "1.0") else False if wp in ("false", "0", "0.0") else None
        mt = (row.get("defense_man_zone_type") or "").upper()
        kind = "man" if "MAN" in mt else "zone" if "ZONE" in mt else None
        if pr is None and kind is None:
            continue
        prs += pr is not None
        mz += kind is not None
        out[(gid, int(pid))] = (pr, kind)
    print("  %d: participation file read (%d plays; pressure flag on %d, man or zone on %d)" % (y, seen, prs, mz))
    return out


def load_ffo(years):
    """Fantasy points and expected fantasy points by (season, week, gsis_id), from the ffverse ffopportunity releases. Returns {} if missing."""
    out = {}
    for y in years:
        try:
            text = download(FFO_URLS, y)
        except Exception as e:
            print("  %d: expected fantasy points not available (%s)" % (y, e))
            continue
        n = 0
        for i, row in enumerate(csv.DictReader(io.StringIO(text))):
            if i == 0 and "total_fantasy_points_exp" not in row:
                print("  %d: expected fantasy file has no total_fantasy_points_exp; columns are: %s" % (y, ", ".join(list(row.keys())[:30])))
                break
            if row.get("position") not in (None, "", "QB"):
                continue
            gid, wk = row.get("player_id") or row.get("gsis_id"), pick(row, ["week"])
            fp, fx = pick(row, ["total_fantasy_points"]), pick(row, ["total_fantasy_points_exp"])
            if gid and wk is not None and fp is not None and fx is not None:
                out[(y, int(wk), gid)] = (fp, fx)
                n += 1
        print("  %d: expected fantasy points loaded (%d quarterback-games)" % (y, n))
    return out


def qb_dropback(row):
    """Same plays and same quarterback key as the standard grade, or None."""
    if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
        return None
    if row.get("qb_dropback") != "1" or row.get("qb_spike") == "1" or row.get("qb_kneel") == "1" or row.get("two_point_attempt") == "1":
        return None
    epa = to_float(row.get("epa"))
    qb = row.get("passer_player_id") or row.get("rusher_player_id") or ""
    if epa is None or not qb:
        return None
    return (int(float(row["season"])), int(float(row["week"])), row["game_id"], qb), qb, epa


def extra_pass(text, ftn, part, defs, defgame, lg, ex, rushes):
    for row in csv.DictReader(io.StringIO(text)):
        hit = qb_dropback(row)
        if hit is None:
            # designed quarterback run: counted later if that quarterback also had dropbacks in the game
            if (row.get("play_type") == "run" and row.get("qb_dropback") != "1" and row.get("qb_kneel") != "1" and row.get("two_point_attempt") != "1"
                    and row.get("play_deleted") != "1" and row.get("season_type") in (None, "", "REG") and row.get("rusher_player_id")):
                e = to_float(row.get("epa"))
                if e is not None:
                    k = (int(float(row["season"])), int(float(row["week"])), row["game_id"], row["rusher_player_id"])
                    rushes[k][0] += e
                    rushes[k][1] += 1
            continue
        key, qb, epa = hit
        season, week, gid, _ = key
        dfn = norm_team(row.get("defteam") or "")
        wp = to_float(row.get("wp"))
        competitive = wp is None or GT_LOW <= wp <= GT_HIGH
        c = ex[key]
        if competitive:
            for tgt in (defs[(season, dfn)], defgame[(season, gid, dfn)], lg[season]):
                tgt[0] += epa
                tgt[1] += 1
            c["cepa"] += epa
            c["cn"] += 1
        else:
            c["gt"] += 1
        if row.get("fumble") == "1" and (row.get("fumbled_1_player_id") or qb) == qb:
            c["fum_all"] += 1
        k = "sg" if row.get("shotgun") == "1" else "uc"
        c[k + "_epa"] += epa
        c[k + "_n"] += 1
        pt = part.get((row["game_id"], int(to_float(row.get("play_id")) or -1))) if part else None
        if pt:
            if pt[0] is not None:
                k = "prs" if pt[0] else "cln"
                c[k + "_epa"] += epa
                c[k + "_n"] += 1
            if pt[1] is not None:
                c[pt[1] + "_epa"] += epa
                c[pt[1] + "_n"] += 1
        c["epa"] += epa
        sack = row.get("sack") == "1"
        if sack or row.get("qb_hit") == "1":
            c["hits"] += 1
        down, yl, wpa, sd = to_float(row.get("down")), to_float(row.get("yardline_100")), to_float(row.get("wpa")), to_float(row.get("score_differential"))
        if down is not None and down >= 3:
            c["third_epa"] += epa
            c["third_n"] += 1
        if yl is not None and yl <= 20:
            c["rz_epa"] += epa
            c["rz_n"] += 1
        if wpa is not None:
            c["wpa"] += wpa
            c["wpa_n"] += 1
        if sd is not None:
            c["sd_n"] += 1
            c["trail"] += 1 if sd < 0 else 0
        roof = (row.get("roof") or "").strip().lower()
        if roof in ("dome", "closed"):
            c["dome_epa"] += epa
            c["dome_n"] += 1
        elif roof in ("outdoors", "open"):
            c["out_epa"] += epa
            c["out_n"] += 1
            wind, temp = to_float(row.get("wind")), to_float(row.get("temp"))
            if (wind is not None and wind >= 15) or (temp is not None and temp <= 32):
                c["wx_epa"] += epa
                c["wx_n"] += 1
        if row.get("pass_attempt") == "1" and not sack:
            ay = to_float(row.get("air_yards"))
            if ay is not None:
                k = "sh" if ay < 10 else "md" if ay < 20 else "dp"
                c[k + "_epa"] += epa
                c[k + "_n"] += 1
            if row.get("complete_pass") == "1":
                a, yac = to_float(row.get("comp_air_epa")), to_float(row.get("comp_yac_epa"))
                if a is not None and yac is not None:
                    c["air"] += a
                    c["yac"] += yac
                    c["ay_n"] += 1
        if ftn:
            f = ftn.get((row["game_id"], int(to_float(row.get("play_id")) or -1)))
            if f:
                c["ftn_db"] += 1
                k = "pa" if f["pa"] else "npa"
                c[k + "_epa"] += epa
                c[k + "_n"] += 1
                k = "oo" if f["oop"] else "pk"
                c[k + "_epa"] += epa
                c[k + "_n"] += 1
                if f["nbl"] is not None:
                    k = "bl" if f["nbl"] >= 1 else "nb"
                    c[k + "_epa"] += epa
                    c[k + "_n"] += 1
                if f["qbf"] is not None:
                    c["qbf_col"] += 1
                    c["qbf"] += 1 if (sack and f["qbf"]) else 0
                c["pa"] += f["pa"]
                c["oop"] += f["oop"]
                if row.get("pass_attempt") == "1" and not sack:
                    c["ftn_att"] += 1
                    c["iw"] += f["iw"]
                    c["ta"] += f["ta"]
                    c["dr"] += f["dr"]
                    c["co"] += f["co"]
                    if f["cr"] is not None:
                        c["cr_col"] += 1
                        c["cr"] += f["cr"]
                    if f["cat"] is not None and not f["ta"]:
                        c["catch_n"] += 1
                        c["catch"] += f["cat"]
                    if f["co"] and row.get("complete_pass") == "1":
                        c["co_cmp"] += 1


def add_adjustment(ex, key, opp, defs, defgame, lg):
    season, week, gid, qb = key
    c = ex[key]
    tot, game, league = defs[(season, opp)], defgame[(season, gid, opp)], lg[season]
    lavg = league[0] / league[1] if league[1] else 0.0
    other_e, other_n = tot[0] - game[0], tot[1] - game[1]
    opp_avg = (other_e + SHRINK * lavg) / (other_n + SHRINK)
    c["adj_epa"] = c["cepa"] - c["cn"] * (opp_avg - lavg)


def plus_metrics(c, e):
    m = base.metrics(c)
    db, att = c["dropbacks"], c["attempts"]
    m["adj_epa_db"] = e["adj_epa"] / e["cn"] if e["cn"] >= 5 else None
    m["to_rate"] = (c["ints"] + e["fum_all"]) / db if db else 0.0
    m["gt_rate"] = e["gt"] / db if db else None
    m["rush_epa_db"] = e["rush_epa"] / db if db else 0.0
    m["rushes"] = int(e["rushes"])
    m["hit_rate"] = e["hits"] / db if db else None
    ok = db > 0 and e["ftn_db"] >= 0.8 * db
    m["iw_rate"] = e["iw"] / att if ok and att else None
    m["ta_rate"] = e["ta"] / att if ok and att else None
    m["drop_rate"] = e["dr"] / att if ok and att else None
    m["pa_rate"] = e["pa"] / db if ok else None
    m["oop_rate"] = e["oop"] / db if ok else None
    m["press_rate"] = e["pf_press"] / db if e["pf_n"] and db else None
    m["blitz_rate"] = e["pf_blitz"] / db if e["pf_n"] and db else None
    m["p2s_rate"] = min(1.0, c["sacks"] / e["pf_press"]) if e["pf_n"] and e["pf_press"] else None
    m["bad_rate"] = e["pf_bad"] / att if e["pf_n"] and att else None
    m["co_rate"] = e["co"] / att if ok and att else None
    m["co_cmp"] = e["co_cmp"] / e["co"] if ok and e["co"] else None
    rate = lambda a, b: a / b if b else None
    m["qbf_rate"] = e["qbf"] / db if ok and db and e["qbf_col"] >= 0.8 * db else None
    m["catch_rate"] = e["catch"] / e["catch_n"] if ok and e["catch_n"] else None
    m["created_rate"] = e["cr"] / e["cr_col"] if ok and e["cr_col"] else None
    m["epa_blitz"], m["bl_n"] = rate(e["bl_epa"], e["bl_n"]), int(e["bl_n"])
    m["epa_noblitz"], m["nb_n"] = rate(e["nb_epa"], e["nb_n"]), int(e["nb_n"])
    m["wpa_100"] = e["wpa"] / e["wpa_n"] * 100 if e["wpa_n"] >= 0.8 * db and db else None
    m["third_epa"], m["third_n"] = rate(e["third_epa"], e["third_n"]), int(e["third_n"])
    m["rz_epa"], m["rz_n"] = rate(e["rz_epa"], e["rz_n"]), int(e["rz_n"])
    m["air_epa"], m["yac_epa"] = rate(e["air"], e["ay_n"]), rate(e["yac"], e["ay_n"])
    for k, name in (("sh", "short"), ("md", "mid"), ("dp", "deep")):
        m["epa_" + name], m[k + "_n"] = rate(e[k + "_epa"], e[k + "_n"]), int(e[k + "_n"])
    m["trail_rate"] = rate(e["trail"], e["sd_n"])
    m["epa_dome"], m["dome_n"] = rate(e["dome_epa"], e["dome_n"]), int(e["dome_n"])
    m["epa_out"], m["out_n"] = rate(e["out_epa"], e["out_n"]), int(e["out_n"])
    m["epa_wx"], m["wx_n"] = rate(e["wx_epa"], e["wx_n"]), int(e["wx_n"])
    m["fp_g"], m["fpx_g"] = rate(e["fp"], e["ff_n"]), rate(e["fpx"], e["ff_n"])
    m["fpoe"] = m["fp_g"] - m["fpx_g"] if m["fp_g"] is not None else None
    m["grade_sd"] = None
    for k, name in (("pa", "pa"), ("npa", "npa"), ("sg", "sg"), ("uc", "uc"), ("oo", "oo"), ("pk", "pk"), ("prs", "prs"), ("cln", "cln"), ("man", "man"), ("zone", "zone")):
        m["epa_" + name], m[k + "_n"] = rate(e[k + "_epa"], e[k + "_n"]), int(e[k + "_n"])
    m["line_sack_rate"] = max(0.0, c["sacks"] - e["qbf"]) / db if ok and db and e["qbf_col"] >= 0.8 * db else None
    m["rec_sep"] = e["sep_w"] / e["rec_t"] if e["rec_t"] else None
    m["rec_yacoe"] = e["yacoe_w"] / e["rec_t"] if e["rec_t"] else None
    m["ttt"] = e["ttt_w"] / e["ngs_att"] if e["ngs_att"] else None
    m["aggr"] = e["aggr_w"] / e["ngs_att"] if e["ngs_att"] else None
    m["iay"] = e["iay_w"] / e["ngs_att"] if e["ngs_att"] else None
    return m


def grade_plus(rows, minimum):
    ref = [r for r in rows if r["dropbacks"] >= minimum] or rows
    stats = {}
    for m in PLUS:
        vals = [r[m] for r in ref if r.get(m) is not None]
        stats[m] = base.spread(vals) if len(vals) >= 5 else None

    def z(r, m):
        if stats[m] is None or r.get(m) is None:
            return None
        return PLUS[m][1] * (r[m] - stats[m][0]) / stats[m][1]

    def comp(r):
        num = den = 0.0
        for m, (w, d, s) in PLUS.items():
            v = z(r, m)
            if v is not None:
                num += w * v
                den += w
        return num / den if den else 0.0
    cm, csd = base.spread([comp(r) for r in ref])
    for r in rows:
        for m, (w, d, s) in PLUS.items():
            v = z(r, m)
            r[s] = base.to_grade(v) if v is not None else None
        r["grade"] = base.to_grade((comp(r) - cm) / csd)
        r["sample"] = "full" if r["dropbacks"] >= minimum else "small"


def rounded(r):
    for k in CORE + NEW:
        v = r.get(k)
        if v is not None and k not in COUNTS:
            r[k] = round(v, ROUND.get(k, 4))
    return r


def main():
    this = current_season()
    games = defaultdict(Counter)
    ex = defaultdict(Counter)
    defs, defgame, lg = defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0])
    rushes = defaultdict(lambda: [0.0, 0])
    for y in range(this - YEARS_BACK, this + 1):
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        base.process(text, games)
        extra_pass(text, load_ftn(y), load_part(y), defs, defgame, lg, ex, rushes)
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing files untouched.")
        sys.exit(1)
    ngs = load_ngs()
    pfr = load_pfr(range(this - YEARS_BACK, this + 1))
    ffo = load_ffo(range(this - YEARS_BACK, this + 1))
    ngsr = load_ngs_rec()

    for key, c in games.items():
        e = ex[key]
        e["_n"] = c["dropbacks"]
        add_adjustment(ex, key, c["opp"], defs, defgame, lg)
        r = rushes.get(key)
        if r:
            e["rush_epa"], e["rushes"] = r[0], r[1]
        p = pfr.get((key[0], key[1], key[3]))
        if p:
            e["pf_n"], e["pf_press"], e["pf_blitz"], e["pf_bad"] = 1, p["press"], p["blitz"], p["bad"]
        rc = ngsr.get((key[0], key[1], c["team"]))
        if rc:
            e["rec_t"], e["sep_w"], e["yacoe_w"] = rc
        f = ffo.get((key[0], key[1], key[3]))
        if f:
            e["fp"], e["fpx"], e["ff_n"] = f[0], f[1], 1
        n = ngs.get((key[0], key[1], key[3]))
        if n and n["ttt"] is not None:
            e["ngs_att"], e["ttt_w"], e["aggr_w"], e["iay_w"] = n["att"], n["ttt"] * n["att"], (n["aggr"] or 0) * n["att"], (n["iay"] or 0) * n["att"]

    game_rows = []
    for key, c in games.items():
        r = plus_metrics(c, ex[key])
        r.update({"season": key[0], "week": key[1], "game_id": key[2], "gsis_id": key[3], "name": c["name"], "team": c["team"], "opp": c["opp"]})
        game_rows.append(r)
    grade_plus(game_rows, base.MIN_GAME)
    game_rows.sort(key=lambda r: (r["season"], r["week"], r["team"]), reverse=True)
    swings = defaultdict(list)
    for r in game_rows:
        if r["sample"] == "full":
            swings[(r["season"], r["gsis_id"])].append(r["grade"])

    tot, etot, teams, names, n_games = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter), {}, Counter()
    for (season, week, gid, qb), c in games.items():
        for k, v in c.items():
            if isinstance(v, (int, float)):
                tot[(season, qb)][k] += v
        for k, v in ex[(season, week, gid, qb)].items():
            etot[(season, qb)][k] += v
        teams[(season, qb)][c["team"]] += c["dropbacks"]
        names[(season, qb)] = c["name"]
        n_games[(season, qb)] += 1
    season_rows = []
    for (season, qb), c in tot.items():
        r = plus_metrics(c, etot[(season, qb)])
        r.update({"season": season, "gsis_id": qb, "name": names[(season, qb)], "team": teams[(season, qb)].most_common(1)[0][0], "games": n_games[(season, qb)]})
        sw = swings.get((season, qb), [])
        r["grade_sd"] = statistics.stdev(sw) if len(sw) >= 4 else None
        season_rows.append(r)
    out_seasons = []
    for season in sorted({r["season"] for r in season_rows}, reverse=True):
        rs = [r for r in season_rows if r["season"] == season]
        grade_plus(rs, base.MIN_SEASON)
        rs.sort(key=lambda r: (r["sample"] != "full", -r["grade"], -(r["adj_epa_db"] or 0)))
        for i, r in enumerate(rs):
            r["rank"] = i + 1 if r["sample"] == "full" else ""
        out_seasons += rs
    write_csv(OUT_GAMES, [rounded(r) for r in game_rows], GAME_COLS)
    write_csv(OUT_SEASONS, [rounded(r) for r in out_seasons], SEASON_COLS)
    latest = max(x["season"] for x in out_seasons)
    full = [r for r in out_seasons if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in full if r.get(k) is not None)
    print("Sources in %d: FTN charting on %d of %d quarterbacks (catchable-ball on %d, blitz splits on %d, QB-fault sacks on %d), Next Gen on %d, PFR pressure on %d, expected fantasy points on %d, receiver quality on %d, participation pressure on %d, man/zone on %d."
          % (latest, have("iw_rate"), len(full), have("catch_rate"), have("epa_blitz"), have("qbf_rate"), have("ttt"), have("press_rate"), have("fpoe"), have("rec_sep"), have("epa_prs"), have("epa_man")))
    print("Top of this season:", ", ".join("%s %d" % (r["name"], r["grade"]) for r in full[:5]))


if __name__ == "__main__":
    main()

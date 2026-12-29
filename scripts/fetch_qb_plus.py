"""Quarterback grades PLUS: the same free nflverse play-by-play, with extra measures layered on. Changes nothing else in the hub.

Writes:
  data/grades_qbp_games.csv    one row per quarterback per game
  data/grades_qbp_seasons.csv  one row per quarterback per season (with rank)

What is added to the standard grade:
  Opponent-adjusted EPA   each game's EPA is moved up or down by how tough that defense has been to every other quarterback
  Rushing EPA             points added on designed quarterback runs (scrambles are already in the dropbacks), per dropback
  Interception-worthy     share of throws charted as interception-worthy (FTN charting), a steadier read than actual interceptions
  Pressure-to-sack rate   share of pressures (Pro Football Reference charting) that ended in a sack, how he handles pressure
  Bad-throw rate          share of throws charted as not catchable with normal effort (Pro Football Reference charting)
And these are shown for context but do not change the grade:
  Hit or sack rate        sacks plus quarterback hits per dropback (a line and pocket measure)
  Play-action, throwaway, out-of-pocket and receiver-drop rates (FTN charting)
  Time to throw, aggressiveness, average intended air yards (NFL Next Gen Stats)
  Pressure rate and blitz rate faced (Pro Football Reference charting)
  Contested-ball rate and completion rate on contested throws (FTN charting)

Weights: adjusted EPA 35, completion over expected 15, success rate 10, rushing EPA 10, sack rate 3, pressure-to-sack rate 4,
turnover rate 5, interception-worthy rate 8, bad-throw rate 5, explosive rate 5. If a source is missing for a game, its weight is spread over the rest.
Every extra source is optional: if a download fails the run carries on and says so in the log."""
import csv
import io
import math
import sys
from collections import Counter, defaultdict

import fetch_qb_grades as base
from fetch_context import BASE, PBP_URLS, PLAYERS_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

OUT_GAMES = "data/grades_qbp_games.csv"
OUT_SEASONS = "data/grades_qbp_seasons.csv"
FTN_URLS = [BASE + "ftn_charting/ftn_charting_{y}.csv", BASE + "ftn_charting/ftn_charting_{y}.csv.gz"]
PFR_URLS = [BASE + "pfr_advstats/advstats_week_pass_{y}.csv", BASE + "pfr_advstats/advstats_week_pass_{y}.csv.gz"]
NGS_URLS = [BASE + "nextgen_stats/ngs_passing.csv.gz", BASE + "nextgen_stats/ngs_passing.csv"]
SHRINK = 100  # dropbacks of league-average play mixed into each defense's number, so early weeks are not over-trusted

# metric -> (weight, +1 higher is better / -1 lower is better, short name for its component grade)
PLUS = {"adj_epa_db": (0.35, 1, "g_aepa"), "cpoe": (0.15, 1, "g_cpoe"), "success": (0.10, 1, "g_succ"), "rush_epa_db": (0.10, 1, "g_rush"),
        "sack_rate": (0.03, -1, "g_sack"), "p2s_rate": (0.04, -1, "g_p2s"), "to_rate": (0.05, -1, "g_to"), "iw_rate": (0.08, -1, "g_iw"),
        "bad_rate": (0.05, -1, "g_bad"), "expl_rate": (0.05, 1, "g_expl")}
INFO = ["hit_rate", "pa_rate", "ta_rate", "drop_rate", "oop_rate", "ttt", "aggr", "iay", "press_rate", "p2s_rate", "blitz_rate", "bad_rate", "co_rate", "co_cmp"]
CORE = ["epa_db", "cpoe", "success", "sack_rate", "to_rate", "expl_rate"]
NEW = ["adj_epa_db", "rush_epa_db", "rushes", "iw_rate"] + INFO
COMPS = [v[2] for v in PLUS.values()]
FIRST = ["dropbacks", "attempts", "completions", "yards", "tds", "ints", "sacks"]
GAME_COLS = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"] + FIRST + CORE + NEW + COMPS + ["grade", "sample"]
SEASON_COLS = ["season", "gsis_id", "name", "team", "games"] + FIRST + CORE + NEW + COMPS + ["grade", "rank", "sample"]
ROUND = {"cpoe": 2, "ttt": 2, "aggr": 1, "iay": 1}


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
        pid = to_float(row.get("nflverse_play_id"))
        if pid is None:
            continue
        out[(row["nflverse_game_id"], int(pid))] = {
            "iw": truthy(row.get("is_interception_worthy")), "ta": truthy(row.get("is_throw_away")), "pa": truthy(row.get("is_play_action")),
            "dr": truthy(row.get("is_drop")), "oop": truthy(row.get("is_qb_out_of_pocket")), "co": truthy(row.get("is_contested_ball"))}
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


def extra_pass(text, ftn, defs, defgame, lg, ex, rushes):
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
        for tgt in (defs[(season, dfn)], defgame[(season, gid, dfn)], lg[season]):
            tgt[0] += epa
            tgt[1] += 1
        c = ex[key]
        c["epa"] += epa
        sack = row.get("sack") == "1"
        if sack or row.get("qb_hit") == "1":
            c["hits"] += 1
        if ftn:
            f = ftn.get((row["game_id"], int(to_float(row.get("play_id")) or -1)))
            if f:
                c["ftn_db"] += 1
                c["pa"] += f["pa"]
                c["oop"] += f["oop"]
                if row.get("pass_attempt") == "1" and not sack:
                    c["ftn_att"] += 1
                    c["iw"] += f["iw"]
                    c["ta"] += f["ta"]
                    c["dr"] += f["dr"]
                    c["co"] += f["co"]
                    if f["co"] and row.get("complete_pass") == "1":
                        c["co_cmp"] += 1


def add_adjustment(ex, key, opp, defs, defgame, lg):
    season, week, gid, qb = key
    c = ex[key]
    tot, game, league = defs[(season, opp)], defgame[(season, gid, opp)], lg[season]
    lavg = league[0] / league[1] if league[1] else 0.0
    other_e, other_n = tot[0] - game[0], tot[1] - game[1]
    opp_avg = (other_e + SHRINK * lavg) / (other_n + SHRINK)
    c["adj_epa"] = c["epa"] - c["_n"] * (opp_avg - lavg)


def plus_metrics(c, e):
    m = base.metrics(c)
    db, att = c["dropbacks"], c["attempts"]
    m["adj_epa_db"] = e["adj_epa"] / db if db else 0.0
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
        if v is not None and k != "rushes":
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
        extra_pass(text, load_ftn(y), defs, defgame, lg, ex, rushes)
        print("  %d: play-by-play processed" % y)
    if not games:
        print("No play-by-play could be loaded; leaving existing files untouched.")
        sys.exit(1)
    ngs = load_ngs()
    pfr = load_pfr(range(this - YEARS_BACK, this + 1))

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
        season_rows.append(r)
    out_seasons = []
    for season in sorted({r["season"] for r in season_rows}, reverse=True):
        rs = [r for r in season_rows if r["season"] == season]
        grade_plus(rs, base.MIN_SEASON)
        rs.sort(key=lambda r: (r["sample"] != "full", -r["grade"], -r["adj_epa_db"]))
        for i, r in enumerate(rs):
            r["rank"] = i + 1 if r["sample"] == "full" else ""
        out_seasons += rs
    write_csv(OUT_GAMES, [rounded(r) for r in game_rows], GAME_COLS)
    write_csv(OUT_SEASONS, [rounded(r) for r in out_seasons], SEASON_COLS)
    latest = max(x["season"] for x in out_seasons)
    full = [r for r in out_seasons if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in full if r.get(k) is not None)
    print("Sources in %d: FTN charting on %d of %d quarterbacks, Next Gen on %d, PFR pressure on %d." % (latest, have("iw_rate"), len(full), have("ttt"), have("press_rate")))
    print("Top of this season:", ", ".join("%s %d" % (r["name"], r["grade"]) for r in full[:5]))


if __name__ == "__main__":
    main()

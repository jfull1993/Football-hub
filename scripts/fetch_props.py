import csv
import math
import os
import re
import sys
from collections import defaultdict

# Reuses the loaders and helpers from the other scripts (same folder).
from fetch_splits import (YEARS_BACK, current_season, load_games, load_stats,
                          norm_team, to_float)
from fetch_coordinators import load_stints, who

UPCOMING = "data/games_upcoming.csv"
SEASON_GAMES = "data/games_season.csv"
INJURIES = "data/injuries_latest.csv"
DEFENSE = "data/defense_allowed.csv"
PROPS_OUT = "data/props.csv"
TRENDS_OUT = "data/team_trends.csv"

POSITIONS = {"QB", "RB", "WR", "TE"}
STAT_COLS = {
    "pass_yds": ["passing_yards"],
    "completions": ["completions"],
    "pass_tds": ["passing_tds"],
    "rush_yds": ["rushing_yards"],
    "carries": ["carries"],
    "receptions": ["receptions"],
    "rec_yds": ["receiving_yards"],
}
LABELS = {
    "pass_yds": "Passing yards", "completions": "Completions", "pass_tds": "Passing TDs",
    "rush_yds": "Rushing yards", "carries": "Carries", "receptions": "Receptions",
    "rec_yds": "Receiving yards", "anytime_td": "Anytime TD",
}
# which stats each position gets
POS_STATS = {
    "QB": ["pass_yds", "completions", "pass_tds", "rush_yds"],
    "RB": ["rush_yds", "carries", "receptions", "rec_yds", "anytime_td"],
    "WR": ["receptions", "rec_yds", "anytime_td"],
    "TE": ["receptions", "rec_yds", "anytime_td"],
}
# how much a recent-games average has to be before we bother making a line
MIN_RECENT = {"pass_yds": 100, "completions": 10, "pass_tds": 0, "rush_yds": 15, "carries": 5,
              "receptions": 1.5, "rec_yds": 12}
# the defense columns that matter for each stat (from data/defense_allowed.csv)
DEF_COL = {"pass_yds": "pass_yds_pg", "completions": "rec_pg", "pass_tds": "pass_td_pg",
           "rush_yds": "rush_yds_pg", "carries": "rush_yds_pg", "receptions": "rec_pg",
           "rec_yds": "rec_yds_pg"}
PASS_TYPE = {"pass_yds", "completions", "pass_tds", "receptions", "rec_yds"}
TD_PRIOR = {"RB": 0.30, "WR": 0.20, "TE": 0.17}


def norm_name(s):
    s = re.sub(r"[^a-z ]", "", (s or "").lower())
    return " ".join(w for w in s.split() if w not in ("jr", "sr", "ii", "iii", "iv", "v"))


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def stat_value(row, key):
    for c in STAT_COLS[key]:
        v = to_float(row.get(c))
        if v is not None:
            return v
    return 0.0


def quantile(vals, q):
    s = sorted(vals)
    if not s:
        return 0.0
    pos = (len(s) - 1) * q
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def half_line(x):
    return round(x - 0.5) + 0.5


def mean(v):
    return sum(v) / len(v) if v else None


def build_logs(games, stats_by_season, stints):
    """player id -> list of game dicts, oldest first (regular season only)."""
    logs = defaultdict(list)
    info = {}
    for season, rows in stats_by_season.items():
        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos not in POSITIONS or r.get("season_type") not in (None, "", "REG"):
                continue
            pid, week = r.get("player_id"), r.get("week")
            team = norm_team(r.get("team") or r.get("recent_team") or "")
            if not pid or not team or not week:
                continue
            row_season = str(r.get("season") or season)
            game = games.get((row_season, str(week), team))
            if not game:
                continue
            home, away = norm_team(game["home_team"]), norm_team(game["away_team"])
            is_home = team == home
            opp = away if is_home else home
            opp_hc = (game.get("away_coach") if is_home else game.get("home_coach")) or ""
            day = game.get("gameday") or ""
            g = {"season": int(row_season), "week": int(week), "team": team, "opp": opp, "home": is_home,
                 "opp_hc": opp_hc, "dc": who(stints, opp, "DEF", day)}
            for k in STAT_COLS:
                g[k] = stat_value(r, k)
            g["attempts"] = to_float(r.get("attempts")) or 0.0
            g["targets"] = to_float(r.get("targets")) or 0.0
            g["tds"] = (to_float(r.get("rushing_tds")) or 0.0) + (to_float(r.get("receiving_tds")) or 0.0)
            logs[pid].append(g)
            name = r.get("player_display_name") or r.get("player_name") or pid
            stamp = (int(row_season), int(week))
            if pid not in info or stamp >= info[pid]["stamp"]:
                info[pid] = {"name": name, "pos": pos, "team": team, "stamp": stamp}
    for pid in logs:
        logs[pid].sort(key=lambda g: (g["season"], g["week"]))
    return logs, info


def team_context(logs):
    """Which team-weeks exist, who had a stat line in each, and when each player first showed up for a team."""
    team_weeks = defaultdict(set)
    present = defaultdict(set)
    first = {}
    for pid, gl in logs.items():
        for g in gl:
            k = (g["season"], g["week"])
            team_weeks[g["team"]].add(k)
            present[(g["season"], g["week"], g["team"])].add(pid)
            fk = (pid, g["team"])
            if fk not in first or k < first[fk]:
                first[fk] = k
    return team_weeks, present, first


def game_val(g, key):
    return (1.0 if g["tds"] > 0 else 0.0) if key == "anytime_td" else g[key]


def meaningful(pos, gl):
    """Was this teammate a real part of the offense (so his absence matters)?"""
    rec = gl[-8:]
    if len(rec) < 4:
        return False
    att = mean([g["attempts"] for g in rec])
    car = mean([g["carries"] for g in rec])
    tgt = mean([g["targets"] for g in rec])
    if pos == "QB":
        return att >= 15
    if pos == "RB":
        return car >= 5 or tgt >= 3
    return tgt >= 3


def related(p_pos, t_pos):
    """Whose absence can move whose numbers. QBs are not adjusted for teammates."""
    if p_pos == "RB":
        return t_pos == "RB"
    if p_pos in ("WR", "TE"):
        return t_pos in ("WR", "TE", "QB")
    return False


def teammate_effect(gl, key, tpid, tname, tpos, team, ctx, out_now, window):
    """How this player's numbers change when a given teammate is missing, shrunk toward 'no change'.
    Returns (factor to apply to the baseline, note) or None."""
    team_weeks, present, first = ctx
    start = first.get((tpid, team))
    if start is None:
        return None
    wo, wi, recent_missing, recent_n = [], [], 0, 0
    recent_ids = {id(g) for g in gl[-window:]}
    for g in gl:
        if g["team"] != team:
            continue
        k = (g["season"], g["week"])
        if k < start:
            continue
        missing = tpid not in present[(g["season"], g["week"], team)]
        (wo if missing else wi).append(game_val(g, key))
        if id(g) in recent_ids:
            recent_n += 1
            recent_missing += 1 if missing else 0
    if len(wo) < 2 or len(wi) < 3:
        return None
    mw = mean(wi)
    if not mw:
        return None
    raw = mean(wo) / mw
    k = 6 if key == "anytime_td" else 5
    w = len(wo) / (len(wo) + k)
    ratio = min(1.4, max(0.7, 1 + w * (raw - 1)))
    if tpos != "QB":
        ratio = max(1.0, ratio)                # a missing skill player passes work on; ignore noisy drops
    share = recent_missing / recent_n if recent_n else 0.0
    mix = share * ratio + (1 - share)          # what the baseline already contains
    factor = (ratio / mix) if out_now else (1 / mix)
    factor = min(1.35, max(0.75, factor))
    if not out_now and share < 0.2:
        return None                            # baseline has hardly any games without him
    if abs(factor - 1) < 0.02:
        return None
    pct = round((raw - 1) * 100)
    if out_now:
        note = "%s %s out: %+d%% in %d games without him" % (tpos, tname, pct, len(wo))
    else:
        note = "%s %s back: baseline includes %d of last %d games without him (%+d%% then)" % (
            tpos, tname, recent_missing, recent_n, pct)
    return factor, note


def teammate_candidates(team, info, logs, inj_rows, name_to_pid, this_season, last_week):
    """Meaningful same-team players who are out now, or who missed recent games and are not listed out."""
    cands, out_ids = [], set()
    for r in inj_rows:
        if norm_team(r.get("team") or "") != team:
            continue
        s = (r.get("status") or "").lower()
        if s == "ir" or "out" in s or "reserve" in s or "doubtful" in s or s in ("pup", "sus"):
            pid = name_to_pid.get(norm_name(r.get("player")))
            if pid and pid in info:
                out_ids.add(pid)
    for pid, meta in info.items():
        if pid in out_ids:
            ok = True
        else:
            ok = meta["team"] == team and meta["stamp"][0] == this_season and meta["stamp"][1] >= last_week - 3
        if not ok or meta["pos"] not in POSITIONS:
            continue
        if meaningful(meta["pos"], logs[pid]):
            cands.append((pid, meta["name"], meta["pos"], pid in out_ids))
    return cands


def team_trends(games):
    """Last-8 against-the-spread and over/under record for every team, plus its head coach."""
    seen, ordered = set(), []
    for g in games.values():
        gid = g.get("game_id")
        if gid in seen:
            continue
        seen.add(gid)
        hs, as_ = to_float(g.get("home_score")), to_float(g.get("away_score"))
        sp, tot = to_float(g.get("spread_line")), to_float(g.get("total_line"))
        if hs is None or as_ is None:
            continue
        ordered.append((g.get("gameday") or "", g, hs, as_, sp, tot))
    ordered.sort(key=lambda x: x[0])
    per_team = defaultdict(list)
    for day, g, hs, as_, sp, tot in ordered:
        for side in ("home", "away"):
            team = norm_team(g[side + "_team"])
            mine, theirs = (hs, as_) if side == "home" else (as_, hs)
            margin = mine - theirs
            fav = (sp if side == "home" else -sp) if sp is not None else None   # positive = favored
            ats = None if fav is None else ("W" if margin > fav else "L" if margin < fav else "P")
            ou = None if tot is None else ("O" if mine + theirs > tot else "U" if mine + theirs < tot else "P")
            per_team[team].append({"day": day, "pf": mine, "pa": theirs, "ats": ats, "ou": ou,
                                   "hc": g.get(side + "_coach") or ""})
    rows = []
    for team, gl in per_team.items():
        last = gl[-8:]
        hc = gl[-1]["hc"]
        hc_games = [x for x in gl if x["hc"] == hc]
        cnt = lambda lst, key, val: sum(1 for x in lst if x[key] == val)
        rows.append({
            "team": team, "games": len(last), "head_coach": hc,
            "ats_w": cnt(last, "ats", "W"), "ats_l": cnt(last, "ats", "L"), "ats_p": cnt(last, "ats", "P"),
            "over": cnt(last, "ou", "O"), "under": cnt(last, "ou", "U"), "push": cnt(last, "ou", "P"),
            "avg_pf": round(mean([x["pf"] for x in last]), 1), "avg_pa": round(mean([x["pa"] for x in last]), 1),
            "hc_games": len(hc_games),
            "hc_ats": "%d-%d-%d" % (cnt(hc_games, "ats", "W"), cnt(hc_games, "ats", "L"), cnt(hc_games, "ats", "P")),
            "hc_ou": "%dO-%dU" % (cnt(hc_games, "ou", "O"), cnt(hc_games, "ou", "U")),
        })
    return rows


def league_implied():
    rows = [to_float(r.get("total_line")) for r in read_csv(SEASON_GAMES)]
    rows = [t for t in rows if t]
    return (sum(rows) / len(rows) / 2) if rows else 22.0


def main():
    this_season = current_season()
    upcoming = {}
    for g in read_csv(UPCOMING):
        for team in (norm_team(g["home_team"]), norm_team(g["away_team"])):
            if team not in upcoming or (g.get("gameday") or "") < (upcoming[team].get("gameday") or ""):
                upcoming[team] = g
    if not upcoming:
        print("No upcoming games found in data/games_upcoming.csv; leaving existing data untouched.")
        sys.exit(1)
    defense = {r["team"]: r for r in read_csv(DEFENSE)}
    league = defense.get("LEAGUE", {})
    stints = load_stints() if os.path.exists("data/coordinators.csv") else []
    injuries = {}
    inj_rows = read_csv(INJURIES)
    for r in inj_rows:
        injuries.setdefault(norm_name(r.get("player")), r)

    games = load_games()
    stats = {}
    for season in range(this_season - YEARS_BACK, this_season + 1):
        rows = load_stats(season)
        if rows:
            stats[season] = rows
    if not stats:
        print("No player stats could be loaded; leaving existing data untouched.")
        sys.exit(1)
    logs, info = build_logs(games, stats, stints)
    trends = team_trends(games)
    hc_by_team = {r["team"]: r["head_coach"] for r in trends}
    avg_implied = league_implied()
    last_week = max((g["week"] for gl in logs.values() for g in gl if g["season"] == this_season), default=0)
    ctx = team_context(logs)
    name_to_pid = {norm_name(m["name"]): pid for pid, m in info.items()}
    cand_cache = {}

    out = []
    for pid, gl in logs.items():
        p = info[pid]
        if p["stamp"][0] != this_season or p["stamp"][1] < last_week - 3:
            continue
        team = p["team"]
        game = upcoming.get(team)
        if not game:
            continue
        inj = injuries.get(norm_name(p["name"]))
        status = (inj.get("status") if inj else "") or ""
        s = status.lower()
        if s == "ir" or "out" in s or "reserve" in s or s in ("pup", "sus"):
            continue
        home = norm_team(game["home_team"]) == team
        opp = norm_team(game["away_team"]) if home else norm_team(game["home_team"])
        day = game.get("gameday") or ""
        dc_now = who(stints, opp, "DEF", day) if stints else ""
        hc_now = hc_by_team.get(opp, "")
        spread = to_float(game.get("spread_line"))
        total = to_float(game.get("total_line"))
        fav = None if spread is None else (spread if home else -spread)
        implied = (total / 2 + fav / 2) if (total and fav is not None) else None
        tf = implied / avg_implied if implied else 1.0
        indoors = "indoors" in (game.get("weather_note") or "")
        wind, precip, temp = (to_float(game.get(k)) for k in ("wind_mph", "precip_pct", "temp_f"))
        recent4 = gl[-4:]
        if team not in cand_cache:
            cand_cache[team] = teammate_candidates(team, info, logs, inj_rows, name_to_pid, this_season, last_week)
        mates = [c for c in cand_cache[team] if c[0] != pid and related(p["pos"], c[2])]

        def tm_adjust(key, window):
            found = []
            for tpid, tname, tpos, is_out in mates:
                res = teammate_effect(gl, key, tpid, tname, tpos, team, ctx, is_out, window)
                if res:
                    found.append(res)
            found.sort(key=lambda x: -abs(math.log(x[0])))
            found = found[:2]
            fac = 1.0
            for f_, _ in found:
                fac *= f_
            return min(1.4, max(0.7, fac)), "; ".join(n for _, n in found)

        for key in POS_STATS[p["pos"]]:
            if key == "anytime_td":
                flags = [1.0 if g["tds"] > 0 else 0.0 for g in gl[-12:]]
                if len(flags) < 4 or mean([g["targets"] for g in recent4]) < 2 and p["pos"] != "RB":
                    continue
                if p["pos"] == "RB" and mean([g["carries"] for g in recent4]) < 4:
                    continue
                prior = TD_PRIOR[p["pos"]]
                p0 = (sum(flags) + 4 * prior) / (len(flags) + 4)
                tmf, tm_note = tm_adjust("anytime_td", 12)
                lam = -math.log(1 - min(p0, 0.95)) * (tf ** 1.0) * tmf
                ratio = 1.0
                cols = ["rush_td_pg", "rec_td_pg"] if p["pos"] == "RB" else ["rec_td_pg"]
                rs = []
                for c in cols:
                    a, b = to_float((defense.get(opp) or {}).get(c)), to_float(league.get(c))
                    if a is not None and b:
                        rs.append(a / b)
                if rs:
                    ratio = 1 + 0.4 * (mean(rs) - 1)
                prob = min(0.85, max(0.03, 1 - math.exp(-lam * ratio)))
                out.append(make_row(game, team, opp, home, pid, p, status, key, "", "", "", None,
                                    prob, None, None, None, tf, ratio, 1.0, 1.0, flags[-10:], flags[-10:],
                                    None, 0, dc_now, None, 0, hc_now, None, 0, tm_note, len(flags), tmf=tmf))
                continue
            vals = [g[key] for g in gl]
            if len(vals) < 4:
                continue
            if key in ("pass_yds", "completions", "pass_tds"):
                if mean([g["attempts"] for g in recent4]) < 15:
                    continue
            elif key == "rec_yds" or key == "receptions":
                if p["pos"] == "RB":
                    if mean([g["targets"] for g in recent4]) < 2:
                        continue
                elif mean([g["targets"] for g in recent4]) < 3:
                    continue
                if mean([g[key] for g in recent4]) < MIN_RECENT[key] * (0.5 if p["pos"] == "RB" else 1):
                    continue
            elif mean([g[key] for g in recent4]) < MIN_RECENT[key]:
                continue
            rec8 = vals[-8:]
            weights = [0.85 ** k for k in range(len(rec8))][::-1]
            base = sum(w * v for w, v in zip(weights, rec8)) / sum(weights)
            if base <= 0:
                continue
            samples = vals[-10:]
            sm = mean(samples)
            if not sm:
                continue
            # --- adjustment factors, each with a small, capped effect ---
            ratio, dfac = 1.0, 1.0
            a = to_float((defense.get(opp) or {}).get(DEF_COL.get(key, "")))
            b = to_float(league.get(DEF_COL.get(key, "")))
            if a is not None and b:
                ratio = a / b
                gms = to_float((defense.get(opp) or {}).get("games")) or 0
                dfac = 1 + (0.6 if gms >= 4 else 0.3) * (ratio - 1)
            dfac = min(1.2, max(0.8, dfac))
            if key in PASS_TYPE:
                sfac = 1 + 0.6 * (tf - 1) - (0.004 * fav if fav is not None else 0)
            else:
                sfac = 1 + 0.4 * (tf - 1) + (0.008 * fav if fav is not None else 0)
            sfac = min(1.25, max(0.75, sfac))
            wfac = 1.0
            if key in PASS_TYPE:
                if indoors:
                    wfac *= 1.02
                else:
                    if wind is not None and wind >= 20:
                        wfac *= 0.88
                    elif wind is not None and wind >= 15:
                        wfac *= 0.93
                    if precip is not None and precip >= 50:
                        wfac *= 0.97
                    if temp is not None and temp <= 32:
                        wfac *= 0.97
            vs_opp = [g[key] for g in gl if g["opp"] == opp]
            hfac = 1.0
            if len(vs_opp) >= 2:
                hfac = 1 + 0.15 * (len(vs_opp) / (len(vs_opp) + 3)) * (mean(vs_opp) / base - 1)
                hfac = min(1.1, max(0.9, hfac))
            tmf, tm_note = tm_adjust(key, 8)
            factor = dfac * sfac * wfac * hfac * tmf
            scale = factor * base / sm
            scaled = [v * scale for v in samples]
            med = quantile(scaled, 0.5)
            cands = [max(0.5, half_line(med) + d) for d in (-1, 0, 1)]
            prob_over = lambda ln: (sum(1 for v in scaled if v > ln) + 0.5) / (len(scaled) + 1)
            line = min(cands, key=lambda ln: (abs(prob_over(ln) - 0.5), abs(ln - med)))
            over = prob_over(line)
            vs_dc = [g[key] for g in gl if dc_now and g["dc"] == dc_now]
            vs_hc = [g[key] for g in gl if hc_now and g["opp_hc"] == hc_now]
            notes = lean_notes(key, ratio, base, vs_opp, vs_dc, vs_hc, dc_now, hc_now, wfac, tf)
            if tm_note:
                notes = (tm_note + "; " + notes) if notes else tm_note
            out.append(make_row(game, team, opp, home, pid, p, status, key, line,
                                quantile(scaled, 0.25), quantile(scaled, 0.75), base * factor, over,
                                base, mean([g[key] for g in gl if g["season"] == this_season]),
                                mean(vals[-5:]), tf, dfac, sfac, wfac, samples, scaled,
                                mean(vs_opp), len(vs_opp), dc_now, mean(vs_dc), len(vs_dc),
                                hc_now, mean(vs_hc), len(vs_hc), notes, len(samples), hfac, tmf))
    if not out:
        print("No props could be built; leaving existing data untouched.")
        sys.exit(1)
    order = {"QB": 0, "RB": 1, "WR": 2, "TE": 3}
    out.sort(key=lambda r: (r["gameday"], r["game_id"], r["team"], order.get(r["pos"], 9), r["name"], r["stat"]))
    os.makedirs("data", exist_ok=True)
    cols = list(out[0].keys())
    with open(PROPS_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(out)
    with open(TRENDS_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(trends[0].keys()))
        w.writeheader()
        w.writerows(sorted(trends, key=lambda r: r["team"]))
    players = len({r["gsis_id"] for r in out})
    print(f"Saved {len(out)} prop lines for {players} players and trends for {len(trends)} teams.")
    ex = next((r for r in out if r["stat"] == "pass_yds"), None)
    if ex:
        print(f"Example: {ex['name']} ({ex['team']} vs {ex['opp']}): proposed passing yards line {ex['line']}, "
              f"range {ex['floor']} to {ex['ceiling']}, over {float(ex['p_over']) * 100:.0f}%.")


def r1(x):
    return "" if x is None else round(x, 1)


def make_row(game, team, opp, home, pid, p, status, key, line, floor, ceil, mean_, over, base, season_avg, l5,
             tf, dfac, sfac, wfac, samples, scaled, vs_opp_avg, vs_opp_n, dc, vs_dc_avg, vs_dc_n,
             hc, vs_hc_avg, vs_hc_n, notes, n, hfac=1.0, tmf=1.0):
    return {
        "game_id": game.get("game_id"), "gameday": game.get("gameday"), "team": team, "opp": opp,
        "home": "Y" if home else "N", "gsis_id": pid, "name": p["name"], "pos": p["pos"], "status": status,
        "stat": key, "label": LABELS[key], "line": line,
        "floor": r1(floor) if floor != "" else "", "ceiling": r1(ceil) if ceil != "" else "",
        "mean": r1(mean_), "p_over": round(over, 3), "base": r1(base), "season_avg": r1(season_avg), "l5_avg": r1(l5),
        "team_factor": round(tf, 3), "def_factor": round(dfac, 3), "script_factor": round(sfac, 3),
        "weather_factor": round(wfac, 3), "history_factor": round(hfac, 3),
        "teammate_factor": round(tmf, 3),
        "samples": ";".join(str(round(v, 1)) for v in samples),
        "scaled": ";".join(str(round(v, 1)) for v in scaled) if scaled is not None else "",
        "vs_opp_avg": r1(vs_opp_avg), "vs_opp_n": vs_opp_n,
        "dc": dc, "vs_dc_avg": r1(vs_dc_avg), "vs_dc_n": vs_dc_n,
        "hc": hc, "vs_hc_avg": r1(vs_hc_avg), "vs_hc_n": vs_hc_n,
        "notes": notes, "n": n, "thin": "Y" if n < 6 else "N",
    }


def lean_notes(key, ratio, base, vs_opp, vs_dc, vs_hc, dc, hc, wfac, tf):
    notes = []
    if ratio >= 1.08:
        notes.append("opponent allows %d%% more than average" % round((ratio - 1) * 100))
    elif ratio <= 0.92:
        notes.append("opponent allows %d%% less than average" % round((1 - ratio) * 100))
    if wfac <= 0.95:
        notes.append("weather hurts passing")
    if tf >= 1.1:
        notes.append("high team total")
    elif tf <= 0.9:
        notes.append("low team total")
    for label, vals, who_ in (("DC " + dc, vs_dc, dc), ("HC " + hc, vs_hc, hc)):
        if who_ and len(vals) >= 3 and base:
            d = mean(vals) / base - 1
            if abs(d) >= 0.15:
                notes.append("vs %s: %+d%% in %d games" % (label, round(d * 100), len(vals)))
    return "; ".join(notes)


if __name__ == "__main__":
    main()

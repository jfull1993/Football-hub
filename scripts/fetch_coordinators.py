import csv
import os
import sys
from collections import defaultdict

# Reuses the loaders and helpers from fetch_splits.py (same folder).
from fetch_splits import (POSITIONS, YEARS_BACK, current_season, load_games,
                          load_stats, norm_team, to_float)

COORD_IN = "data/coordinators.csv"
VS_OUT = "data/player_vs_coordinator.csv"
REC_OUT = "data/coordinator_record.csv"
POS_LIST = ["QB", "RB", "WR", "TE"]


def load_stints():
    stints = []
    with open(COORD_IN, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["team"] = norm_team(r["team"])
            stints.append(r)
    return stints


def who(stints, team, side, day):
    """Name of the person calling plays for this team on this date, or ''."""
    best = None
    for s in stints:
        if s["team"] != team or s["side"] != side or s["calls_plays"] != "Y":
            continue
        if day < s["start_date"] or (s["end_date"] and day > s["end_date"]):
            continue
        if best is None or s["start_date"] > best["start_date"]:
            best = s
    return best["name"] if best else ""


def build(games, stats_by_season, stints, this_season):
    players = {}
    vs = defaultdict(lambda: [0, 0.0])               # (pid, defensive coordinator) -> games, points
    dc_games = defaultdict(lambda: defaultdict(float))   # (dc, game_id, defense team) -> stat totals
    oc_games = defaultdict(lambda: defaultdict(float))   # (caller, game_id, offense team) -> stat totals
    league = defaultdict(lambda: defaultdict(float))     # game_id+team -> same stat totals (league baseline)
    seen_team_game = set()
    for season, rows in stats_by_season.items():
        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos not in POSITIONS or r.get("season_type") not in (None, "", "REG"):
                continue
            pts = to_float(r.get("fantasy_points_ppr"))
            pid, week = r.get("player_id"), r.get("week")
            team = norm_team(r.get("team") or r.get("recent_team") or "")
            if pts is None or not pid or not team:
                continue
            row_season = str(r.get("season") or season)
            game = games.get((row_season, str(week), team))
            if not game:
                continue
            home, away = norm_team(game["home_team"]), norm_team(game["away_team"])
            opp = away if team == home else home
            day = game.get("gameday") or ""
            gid = game.get("game_id") or (row_season + "-" + str(week) + "-" + home)
            dc = who(stints, opp, "DEF", day)
            caller = who(stints, team, "OFF", day)
            name = r.get("player_display_name") or r.get("player_name") or pid
            stamp = (int(row_season), int(week))
            prev = players.get(pid)
            if prev is None or stamp >= prev["stamp"]:
                players[pid] = {"name": name, "pos": pos, "team": team, "stamp": stamp}
            if dc:
                vs[(pid, dc)][0] += 1
                vs[(pid, dc)][1] += pts
            py = to_float(r.get("passing_yards")) or 0.0
            ry = to_float(r.get("rushing_yards")) or 0.0
            ty = to_float(r.get("receiving_yards")) or 0.0
            if dc:
                g = dc_games[(dc, gid, opp)]
                g[pos] += pts
                g["pass_yds"] += py
                g["rush_yds"] += ry
            if caller:
                g = oc_games[(caller, gid, team)]
                g["pass_yds"] += py
                g["rush_yds"] += ry
                g["ppr"] += pts
            lg = league[(gid, opp)]            # what this defense allowed in this game
            lg[pos] += pts
            lg["pass_yds"] += py
            lg["rush_yds"] += ry
            lo = league[(gid, team, "off")]
            lo["ppr"] += pts
            lo["pass_yds"] += py
            lo["rush_yds"] += ry
    keep = {pid for pid, p in players.items() if p["stamp"][0] >= this_season - 1}
    return players, vs, dc_games, oc_games, league, keep


def points_by_game(games):
    """(game_id, team) -> (points for, points against)."""
    out = {}
    for g in games.values():
        gid = g.get("game_id")
        hs, as_ = to_float(g.get("home_score")), to_float(g.get("away_score"))
        if not gid or hs is None or as_ is None:
            continue
        out[(gid, norm_team(g["home_team"]))] = (hs, as_)
        out[(gid, norm_team(g["away_team"]))] = (as_, hs)
    return out


def record_rows(stints, dc_games, oc_games, league, pbg):
    # league baselines per game
    keys_def = [k for k in league if len(k) == 2]
    keys_off = [k for k in league if len(k) == 3]
    base = {}
    for pos in POS_LIST + ["pass_yds", "rush_yds"]:
        vals = [league[k].get(pos, 0.0) for k in keys_def]
        base["def_" + pos] = sum(vals) / len(vals) if vals else 0.0
    for stat in ("ppr", "pass_yds", "rush_yds"):
        vals = [league[k].get(stat, 0.0) for k in keys_off]
        base["off_" + stat] = sum(vals) / len(vals) if vals else 0.0
    pts = [v[0] for v in pbg.values()]
    base["pts"] = sum(pts) / len(pts) if pts else 0.0
    rows = []
    by_dc = defaultdict(list)
    for (dc, gid, team), g in dc_games.items():
        by_dc[(dc, team)].append((gid, g))
    for (dc, team), items in by_dc.items():
        n = len(items)
        pa = [pbg[(gid, team)][1] for gid, _ in items if (gid, team) in pbg]
        row = {"name": dc, "side": "DEF", "team": team, "games": n}
        row["points_pg"] = sum(pa) / len(pa) if pa else ""
        row["league_points_pg"] = base["pts"]
        for pos in POS_LIST:
            v = sum(g.get(pos, 0.0) for _, g in items) / n
            row[pos.lower() + "_ppg"] = v
            row[pos.lower() + "_vs_league"] = v - base["def_" + pos]
        row["pass_yds_pg"] = sum(g.get("pass_yds", 0.0) for _, g in items) / n
        row["rush_yds_pg"] = sum(g.get("rush_yds", 0.0) for _, g in items) / n
        row["league_pass_yds_pg"] = base["def_pass_yds"]
        row["league_rush_yds_pg"] = base["def_rush_yds"]
        rows.append(row)
    by_oc = defaultdict(list)
    for (caller, gid, team), g in oc_games.items():
        by_oc[(caller, team)].append((gid, g))
    for (caller, team), items in by_oc.items():
        n = len(items)
        pf = [pbg[(gid, team)][0] for gid, _ in items if (gid, team) in pbg]
        row = {"name": caller, "side": "OFF", "team": team, "games": n}
        row["points_pg"] = sum(pf) / len(pf) if pf else ""
        row["league_points_pg"] = base["pts"]
        row["pass_yds_pg"] = sum(g.get("pass_yds", 0.0) for _, g in items) / n
        row["rush_yds_pg"] = sum(g.get("rush_yds", 0.0) for _, g in items) / n
        row["league_pass_yds_pg"] = base["off_pass_yds"]
        row["league_rush_yds_pg"] = base["off_rush_yds"]
        row["skill_ppr_pg"] = sum(g.get("ppr", 0.0) for _, g in items) / n
        row["league_skill_ppr_pg"] = base["off_ppr"]
                rows.append(row)
    rows += career_rows(rows)
    return rows


def career_rows(rows):
    """For anyone with games at more than one team, add a team='ALL' row (games-weighted average)."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["side"], r["name"])].append(r)
    out = []
    for (side, name), rs in groups.items():
        if len(rs) < 2:
            continue
        total = sum(r["games"] for r in rs)
        agg = {"name": name, "side": side, "team": "ALL", "games": total}
        for col in REC_COLS[4:]:
            vals = [(r["games"], r[col]) for r in rs if isinstance(r.get(col), float)]
            wsum = sum(g for g, _ in vals)
            agg[col] = sum(g * v for g, v in vals) / wsum if wsum else ""
        out.append(agg)
    return out


REC_COLS = ["name", "side", "team", "games", "points_pg", "league_points_pg",
            "qb_ppg", "qb_vs_league", "rb_ppg", "rb_vs_league", "wr_ppg", "wr_vs_league",
            "te_ppg", "te_vs_league", "pass_yds_pg", "league_pass_yds_pg",
            "rush_yds_pg", "league_rush_yds_pg", "skill_ppr_pg", "league_skill_ppr_pg"]


def write_outputs(players, vs, rec_rows, keep):
    os.makedirs("data", exist_ok=True)
    with open(VS_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["gsis_id", "name", "position", "opp_coordinator", "games", "avg_ppr"])
        for (pid, dc), (n, tot) in sorted(vs.items(), key=lambda kv: (players[kv[0][0]]["name"], kv[0][1])):
            if pid in keep:
                w.writerow([pid, players[pid]["name"], players[pid]["pos"], dc, n, round(tot / n, 2)])
    with open(REC_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(REC_COLS)
        for r in sorted(rec_rows, key=lambda r: (r["side"], r["team"], r["name"])):
            w.writerow([round(r[c], 1) if isinstance(r.get(c), float) else r.get(c, "") for c in REC_COLS])


def main():
    if not os.path.exists(COORD_IN):
        print(f"{COORD_IN} is missing. Add it first.")
        sys.exit(1)
    this_season = current_season()
    stints = load_stints()
    print(f"Loaded {len(stints)} coordinator stints.")
    games = load_games()
    stats = {}
    for season in range(this_season - YEARS_BACK, this_season + 1):
        rows = load_stats(season)
        if rows:
            stats[season] = rows
    if not stats:
        print("No player stats could be loaded; leaving existing data untouched.")
        sys.exit(1)
    players, vs, dcg, ocg, league, keep = build(games, stats, stints, this_season)
    if not vs:
        print("No games matched any coordinator stint; leaving existing data untouched.")
        sys.exit(1)
    rec = record_rows(stints, dcg, ocg, league, points_by_game(games))
    write_outputs(players, vs, rec, keep)
    print(f"Saved {len(vs)} player-vs-coordinator pairs and {len(rec)} coordinator records.")
    for r in sorted(rec, key=lambda r: -r["games"]):
        if r["side"] == "DEF" and r["name"] == "Brian Flores":
            print(f"Example: Brian Flores ({r['team']}): {r['games']} games with data, "
                  f"QBs score {r['qb_ppg']:.1f} PPR/game against his defenses "
                  f"({r['qb_vs_league']:+.1f} vs league).")


if __name__ == "__main__":
    main()

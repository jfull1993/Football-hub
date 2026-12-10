import csv
import os
import sys
from collections import defaultdict

# Reuses the loaders and helpers from fetch_splits.py (same folder).
from fetch_splits import (POSITIONS, YEARS_BACK, current_season, load_games,
                          load_stats, norm_team, to_float)

EXAMPLE_DEFENSE = "MIN"  # the run log prints every QB who faced this defense this season

STAT_COLS = {
    "pass_yds": ["passing_yards"],
    "pass_td": ["passing_tds"],
    "int": ["passing_interceptions", "interceptions"],
    "rush_yds": ["rushing_yards"],
    "rush_td": ["rushing_tds"],
    "rec": ["receptions"],
    "rec_yds": ["receiving_yards"],
    "rec_td": ["receiving_tds"],
}
POS_LIST = ["QB", "RB", "WR", "TE"]

DEFENSE_OUT = "data/defense_allowed.csv"
LOG_OUT = "data/vs_defense_log.csv"
OPP_OUT = "data/player_vs_opp.csv"
COACH_OUT = "data/player_vs_coach.csv"


def stat(row, names):
    for n in names:
        v = to_float(row.get(n))
        if v is not None:
            return v
    return 0.0


def build(games, stats_by_season, this_season):
    players = {}
    vs_opp = defaultdict(lambda: [0, 0.0])
    vs_coach = defaultdict(lambda: [0, 0.0])
    log = []
    def_week_pos = defaultdict(lambda: defaultdict(float))   # (defense, week) -> pos -> pts
    def_week_stats = defaultdict(lambda: defaultdict(float))  # (defense, week) -> stat -> total
    def_weeks = defaultdict(set)
    for season, rows in stats_by_season.items():
        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos not in POSITIONS:
                continue
            if r.get("season_type") not in (None, "", "REG"):
                continue
            pts = to_float(r.get("fantasy_points_ppr"))
            pid = r.get("player_id")
            week = r.get("week")
            team = norm_team(r.get("team") or r.get("recent_team") or "")
            if pts is None or not pid or not team:
                continue
            row_season = str(r.get("season") or season)
            game = games.get((row_season, str(week), team))
            if not game:
                continue
            home = norm_team(game.get("home_team", ""))
            away = norm_team(game.get("away_team", ""))
            if team == home:
                opp, opp_coach = away, (game.get("away_coach") or "")
            else:
                opp, opp_coach = home, (game.get("home_coach") or "")
            name = r.get("player_display_name") or r.get("player_name") or pid
            stamp = (int(row_season), int(week))
            prev = players.get(pid)
            if prev is None or stamp >= prev["stamp"]:
                players[pid] = {"name": name, "pos": pos, "team": team, "stamp": stamp}
            vs_opp[(pid, opp)][0] += 1
            vs_opp[(pid, opp)][1] += pts
            if opp_coach:
                vs_coach[(pid, opp_coach)][0] += 1
                vs_coach[(pid, opp_coach)][1] += pts
            if row_season == str(this_season):
                wk = int(week)
                vals = {k: stat(r, cols) for k, cols in STAT_COLS.items()}
                log.append([row_season, wk, pid, name, pos, team, opp, opp_coach, round(pts, 1)] +
                           [round(vals[k], 1) for k in STAT_COLS])
                def_week_pos[(opp, wk)][pos] += pts
                for k, v in vals.items():
                    def_week_stats[(opp, wk)][k] += v
                def_weeks[opp].add(wk)
    keep = {pid for pid, p in players.items() if p["stamp"][0] >= this_season - 1}
    return players, vs_opp, vs_coach, log, def_week_pos, def_week_stats, def_weeks, keep


def defense_table(def_week_pos, def_week_stats, def_weeks):
    table = {}
    for d, weeks in def_weeks.items():
        weeks = sorted(weeks)
        last4 = weeks[-4:]
        row = {"games": len(weeks)}
        for pos in POS_LIST:
            vals = [def_week_pos[(d, w)].get(pos, 0.0) for w in weeks]
            lvals = [def_week_pos[(d, w)].get(pos, 0.0) for w in last4]
            row[pos + "_ppg"] = sum(vals) / len(vals)
            row[pos + "_last4"] = sum(lvals) / len(lvals)
        for k in STAT_COLS:
            vals = [def_week_stats[(d, w)].get(k, 0.0) for w in weeks]
            row[k + "_pg"] = sum(vals) / len(vals)
        table[d] = row
    for pos in POS_LIST:
        ranked = sorted(table, key=lambda t: table[t][pos + "_ppg"], reverse=True)
        for i, t in enumerate(ranked, 1):
            table[t][pos + "_rank"] = i
    return table


def write_outputs(players, vs_opp, vs_coach, log, table, keep):
    os.makedirs("data", exist_ok=True)
    head = ["team", "games"]
    for pos in POS_LIST:
        head += [pos.lower() + "_ppg", pos.lower() + "_last4", pos.lower() + "_rank"]
    head += [k + "_pg" for k in STAT_COLS]
    with open(DEFENSE_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(head)
        for d in sorted(table):
            t = table[d]
            row = [d, t["games"]]
            for pos in POS_LIST:
                row += [round(t[pos + "_ppg"], 1), round(t[pos + "_last4"], 1), t[pos + "_rank"]]
            row += [round(t[k + "_pg"], 1) for k in STAT_COLS]
            w.writerow(row)
        n = len(table)
        if n:
            avg = ["LEAGUE", round(sum(t["games"] for t in table.values()) / n, 1)]
            for pos in POS_LIST:
                avg += [round(sum(t[pos + "_ppg"] for t in table.values()) / n, 1),
                        round(sum(t[pos + "_last4"] for t in table.values()) / n, 1), ""]
            avg += [round(sum(t[k + "_pg"] for t in table.values()) / n, 1) for k in STAT_COLS]
            w.writerow(avg)
    with open(LOG_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["season", "week", "gsis_id", "name", "position", "team", "opponent",
                    "opp_head_coach", "ppr"] + list(STAT_COLS))
        for row in sorted(log, key=lambda r: (r[1], r[6], r[4], -r[8])):
            w.writerow(row)
    with open(OPP_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["gsis_id", "name", "position", "opponent", "games", "avg_ppr"])
        for (pid, opp), (n, tot) in sorted(vs_opp.items(), key=lambda kv: (players[kv[0][0]]["name"], kv[0][1])):
            if pid in keep:
                w.writerow([pid, players[pid]["name"], players[pid]["pos"], opp, n, round(tot / n, 2)])
    with open(COACH_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["gsis_id", "name", "position", "opp_head_coach", "games", "avg_ppr"])
        for (pid, coach), (n, tot) in sorted(vs_coach.items(), key=lambda kv: (players[kv[0][0]]["name"], kv[0][1])):
            if pid in keep:
                w.writerow([pid, players[pid]["name"], players[pid]["pos"], coach, n, round(tot / n, 2)])


def print_example(log, table, defense):
    print()
    print(f"Example: QBs who faced {defense} this season")
    rows = [r for r in log if r[6] == defense and r[4] == "QB" and (r[9] or r[10] or r[8] > 5)]
    for r in sorted(rows, key=lambda r: r[1]):
        print(f"  Week {r[1]}: {r[3]} ({r[5]}) {r[8]} PPR pts, {r[9]} pass yds, {r[10]} pass TD, {r[11]} INT")
    if not rows:
        print("  (no QB games found for that defense)")
    t = table.get(defense)
    if t:
        print(f"{defense} defense allows {t['QB_ppg']:.1f} QB points/game "
              f"(rank {t['QB_rank']} of {len(table)}, 1 = allows the most; last 4 games {t['QB_last4']:.1f})")


def main():
    this_season = current_season()
    print("Loading games...")
    games = load_games()
    stats = {}
    print("Loading player stats...")
    for season in range(this_season - YEARS_BACK, this_season + 1):
        rows = load_stats(season)
        if rows:
            stats[season] = rows
    if not stats:
        print("No player stats could be loaded; leaving existing data untouched.")
        sys.exit(1)
    players, vs_opp, vs_coach, log, dwp, dws, dwk, keep = build(games, stats, this_season)
    if not keep or not log:
        print("No matchups found for this season; leaving existing data untouched.")
        sys.exit(1)
    table = defense_table(dwp, dws, dwk)
    write_outputs(players, vs_opp, vs_coach, log, table, keep)
    print(f"Saved {len(table)} defenses, {len(log)} game rows this season, "
          f"{len(vs_opp)} player-vs-opponent pairs, {len(vs_coach)} player-vs-coach pairs.")
    print_example(log, table, EXAMPLE_DEFENSE)


if __name__ == "__main__":
    main()

"""Builds the data for the Dashboard page (dashboard.html) from free nflverse data.

Writes:
  data/dash_games.csv           one row per game, ten seasons: score, spread and total (what was expected), roof,
                                surface, temperature, wind, referee, rest days, starting QBs, coaches
  data/dash_players_<year>.csv  one row per player-game for each of the last five seasons (QB, RB, WR, TE):
                                passing, rushing and receiving lines, linked to the game by game_id

Everything is rebuilt each run. If a season's player file cannot be loaded, that season is skipped and the rest is kept."""
import csv
import datetime
import io
import json
import os
import sys
import time

from fetch_splits import GAMES_URL, YEARS_BACK, current_season, get, load_stats, norm_team, to_float

GAMES_OUT = "data/dash_games.csv"
PLAYERS_OUT = "data/dash_players_{y}.csv"
GAME_YEARS = 10  # this season plus the previous nine
POSITIONS = {"QB", "RB", "WR", "TE"}

GAME_FIELDS = ["game_id", "season", "week", "game_type", "gameday", "gametime", "away", "home", "away_score", "home_score",
               "spread_line", "total_line", "away_ml", "home_ml", "roof", "surface", "temp", "wind", "referee", "stadium",
               "away_rest", "home_rest", "div_game", "overtime", "away_qb", "home_qb", "away_coach", "home_coach"]
PLAYER_FIELDS = ["pid", "name", "pos", "team", "season", "week", "game_id", "opp", "home", "pass_att", "completions",
                 "pass_yds", "pass_tds", "ints", "carries", "rush_yds", "rush_tds", "targets", "receptions", "rec_yds",
                 "rec_tds", "ppr"]


def first(row, names):
    for n in names:
        v = to_float(row.get(n))
        if v is not None:
            return v
    return 0.0


def num_text(v):
    return int(v) if isinstance(v, float) and v == int(v) else v


def clean(v):
    return "" if v is None else str(v).strip()


OFFICIALS_URL = "https://github.com/nflverse/nflverse-data/releases/download/officials/officials.csv"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/"
ESPN_TEAM = {"WSH": "WAS", "JAC": "JAX", "LAR": "LA", "STL": "LA", "SD": "LAC", "OAK": "LV"}


def officials_referees():
    """game_id -> head referee, from the nflverse officials file (it covers every game that has been played)."""
    out = {}
    try:
        text = get(OFFICIALS_URL).decode("utf-8")
        for r in csv.DictReader(io.StringIO(text)):
            if (r.get("position") or "").strip().lower() in ("referee", "r") and r.get("official_name"):
                out[r["game_id"]] = r["official_name"].strip()
    except Exception as e:
        print("  officials file not available: " + str(e)[:100])
    return out


def espn_json(path):
    return json.loads(get(ESPN + path).decode("utf-8"))


def espn_fill(rows):
    """For games still without a referee that are close to now, ask ESPN (it lists the crew once the NFL assigns it)."""
    today = datetime.date.today()
    need = [r for r in rows if not r["referee"] and r["gameday"]
            and abs((datetime.date.fromisoformat(r["gameday"]) - today).days) <= 9]
    if not need:
        return 0
    found = 0
    by_day = {}
    for r in need:
        by_day.setdefault(r["gameday"], []).append(r)
    for day, rs in sorted(by_day.items()):
        try:
            sb = espn_json("scoreboard?dates=" + day.replace("-", ""))
        except Exception as e:
            print("  ESPN scoreboard " + day + ": " + str(e)[:80])
            continue
        events = {}
        for ev in sb.get("events") or []:
            comp = (ev.get("competitions") or [{}])[0]
            teams = frozenset(ESPN_TEAM.get(t["team"]["abbreviation"], t["team"]["abbreviation"]) for t in comp.get("competitors") or [])
            events[teams] = ev["id"]
        for r in rs:
            eid = events.get(frozenset([r["home"], r["away"]]))
            if not eid:
                continue
            try:
                info = (espn_json("summary?event=" + str(eid)).get("gameInfo") or {}).get("officials") or []
            except Exception:
                continue
            for o in info:
                pos = ((o.get("position") or {}).get("displayName") or (o.get("position") or {}).get("name") or "").lower()
                if pos == "referee" and (o.get("fullName") or o.get("displayName")):
                    r["referee"] = (o.get("fullName") or o.get("displayName")).strip()
                    found += 1
                    break
            time.sleep(0.3)
    return found


def load_all_games(first_season):
    text = get(GAMES_URL).decode("utf-8")
    out = []
    for g in csv.DictReader(io.StringIO(text)):
        try:
            season = int(g.get("season") or 0)
        except ValueError:
            continue
        if season < first_season:
            continue
        out.append(g)
    return out


def game_row(g):
    return {
        "game_id": clean(g.get("game_id")), "season": clean(g.get("season")), "week": clean(g.get("week")),
        "game_type": clean(g.get("game_type")), "gameday": clean(g.get("gameday")), "gametime": clean(g.get("gametime")),
        "away": norm_team(clean(g.get("away_team"))), "home": norm_team(clean(g.get("home_team"))),
        "away_score": clean(g.get("away_score")), "home_score": clean(g.get("home_score")),
        "spread_line": clean(g.get("spread_line")), "total_line": clean(g.get("total_line")),
        "away_ml": clean(g.get("away_moneyline")), "home_ml": clean(g.get("home_moneyline")),
        "roof": clean(g.get("roof")), "surface": clean(g.get("surface")), "temp": clean(g.get("temp")),
        "wind": clean(g.get("wind")), "referee": clean(g.get("referee")), "stadium": clean(g.get("stadium")),
        "away_rest": clean(g.get("away_rest")), "home_rest": clean(g.get("home_rest")),
        "div_game": clean(g.get("div_game")), "overtime": clean(g.get("overtime")),
        "away_qb": clean(g.get("away_qb_name")), "home_qb": clean(g.get("home_qb_name")),
        "away_coach": clean(g.get("away_coach")), "home_coach": clean(g.get("home_coach")),
    }


def write_csv(path, fields, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def player_rows(season, stats, by_team_week):
    rows = []
    for r in stats:
        pos = r.get("position") or r.get("position_group") or ""
        if pos not in POSITIONS or r.get("season_type") not in (None, "", "REG"):
            continue
        pid, week = r.get("player_id"), r.get("week")
        team = norm_team(r.get("team") or r.get("recent_team") or "")
        if not pid or not team or not week:
            continue
        g = by_team_week.get((str(r.get("season") or season), str(week), team))
        if not g:
            continue
        att = first(r, ["attempts"])
        car = first(r, ["carries"])
        tgt = first(r, ["targets"])
        if att + car + tgt <= 0:
            continue
        home = norm_team(g["home"]) == team
        rows.append({k: num_text(v) for k, v in {
            "pid": pid, "name": r.get("player_display_name") or r.get("player_name") or pid, "pos": pos, "team": team,
            "season": season, "week": week, "game_id": g["game_id"], "opp": g["away"] if home else g["home"],
            "home": "Y" if home else "N", "pass_att": att, "completions": first(r, ["completions"]),
            "pass_yds": first(r, ["passing_yards"]), "pass_tds": first(r, ["passing_tds"]),
            "ints": first(r, ["passing_interceptions", "interceptions"]), "carries": car,
            "rush_yds": first(r, ["rushing_yards"]), "rush_tds": first(r, ["rushing_tds"]), "targets": tgt,
            "receptions": first(r, ["receptions"]), "rec_yds": first(r, ["receiving_yards"]),
            "rec_tds": first(r, ["receiving_tds"]), "ppr": round(first(r, ["fantasy_points_ppr"]), 1),
        }.items()})
    return rows


def main():
    this_season = current_season()
    print("Loading games...")
    games = load_all_games(this_season - GAME_YEARS + 1)
    if not games:
        print("No games loaded; nothing written.")
        sys.exit(1)
    grows = sorted((game_row(g) for g in games), key=lambda r: (r["gameday"], r["gametime"]))
    refs = officials_referees()
    filled = 0
    for r in grows:
        if not r["referee"] and refs.get(r["game_id"]):
            r["referee"] = refs[r["game_id"]]
            filled += 1
    print(f"Referees: filled {filled} blank games from the officials file.")
    try:
        print(f"Referees: found {espn_fill(grows)} more from ESPN (games within about a week).")
    except Exception as e:
        print("  ESPN referee lookup skipped: " + str(e)[:100])
    write_csv(GAMES_OUT, GAME_FIELDS, grows)
    print(f"Saved {len(grows)} games ({this_season - GAME_YEARS + 1} to {this_season}).")

    by_team_week = {}
    for g in grows:
        if g["game_type"] not in ("", "REG"):
            continue
        for t in (g["home"], g["away"]):
            by_team_week[(g["season"], g["week"], t)] = g
    total = 0
    for season in range(this_season - YEARS_BACK, this_season + 1):
        stats = load_stats(season)
        if not stats:
            print(f"  {season}: no player file, skipped")
            continue
        rows = player_rows(season, stats, by_team_week)
        rows.sort(key=lambda r: (r["name"], int(r["week"])))
        write_csv(PLAYERS_OUT.format(y=season), PLAYER_FIELDS, rows)
        total += len(rows)
        print(f"  {season}: {len(rows)} player-games")
    print(f"Saved {total} player-games in all.")


if __name__ == "__main__":
    main()

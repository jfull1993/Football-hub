"""Extra context for the models: usage, pace, protection and pass rush, rest and travel, referee tendencies.

Writes (all small CSVs, rebuilt each run from free nflverse data):
  data/ctx_player_week.csv  per player-week: snap share, target share, air-yards share, red-zone and goal-line work
  data/ctx_team_week.csv    per team-week: plays, pass rate, neutral pass rate, sacks and QB hits allowed/generated
  data/ctx_game_team.csv    per team-game (including upcoming): rest days, time-zone shift, referee penalty tendency
  data/ctx_ref_game.csv     per team-game: flags against the team, penalty yards, pass-friendly calls (defensive pass
                            interference, defensive holding, illegal contact) and offensive holding (used by Model D)

If a source cannot be loaded the matching file is simply left out and Model B carries on without it.
"""
import csv
import gzip
import io
import os
import sys
from collections import Counter, defaultdict

from fetch_splits import GAMES_URL, YEARS_BACK, current_season, get, load_stats, norm_team, to_float
from fetch_props import norm_name

BASE = "https://github.com/nflverse/nflverse-data/releases/download/"
SNAP_URL = BASE + "snap_counts/snap_counts_{y}.csv"
PBP_URLS = [BASE + "pbp/play_by_play_{y}.csv.gz", BASE + "pbp/play_by_play_{y}.csv"]
PLAYERS_URLS = [BASE + "players/players.csv", BASE + "players/players.csv.gz"]
OUT_PLAYER = "data/ctx_player_week.csv"
OUT_TEAM = "data/ctx_team_week.csv"
OUT_GAME = "data/ctx_game_team.csv"
OUT_REF = "data/ctx_ref_game.csv"

# hours behind Eastern time (home team's time zone is used as the game's time zone)
TZ = {"BUF": 0, "MIA": 0, "NE": 0, "NYJ": 0, "NYG": 0, "PHI": 0, "WAS": 0, "BAL": 0, "CLE": 0, "CIN": 0, "PIT": 0,
      "ATL": 0, "CAR": 0, "JAX": 0, "TB": 0, "DET": 0, "IND": 0, "CHI": 1, "GB": 1, "MIN": 1, "DAL": 1, "HOU": 1,
      "KC": 1, "TEN": 1, "NO": 1, "DEN": 2, "ARI": 2, "LV": 3, "LAC": 3, "LA": 3, "SF": 3, "SEA": 3}


def read_csv_text(text):
    return list(csv.DictReader(io.StringIO(text)))


def download(urls, y=None):
    err = None
    for u in urls:
        url = u.format(y=y) if y is not None else u
        try:
            raw = get(url)
            if url.endswith(".gz"):
                raw = gzip.decompress(raw)
            return raw.decode("utf-8")
        except Exception as e:
            err = e
    raise RuntimeError(str(err))


def flt(v):
    x = to_float(v)
    return x if x is not None else 0.0


# ------------------------------------------------------------------ games, rest, travel, referees
OFFICIALS_URL = "https://github.com/nflverse/nflverse-data/releases/download/officials/officials.csv"


def officials_referees():
    """game_id -> head referee from the nflverse officials file (the schedule file leaves many recent games blank)."""
    out = {}
    try:
        for r in csv.DictReader(io.StringIO(get(OFFICIALS_URL).decode("utf-8"))):
            if (r.get("position") or "").strip().lower() in ("referee", "r") and r.get("official_name"):
                out[r["game_id"]] = r["official_name"].strip()
    except Exception as e:
        print("  officials file not available, using the schedule file only: " + str(e)[:100])
    return out


def load_all_games():
    text = get(GAMES_URL).decode("utf-8")
    refs = officials_referees()
    out = []
    for g in csv.DictReader(io.StringIO(text)):
        if g.get("game_type") not in (None, "", "REG"):
            continue
        if not (g.get("referee") or "").strip() and refs.get(g.get("game_id")):
            g["referee"] = refs[g["game_id"]]
        out.append(g)
    return out


def build_game_rows(games, game_pen, seasons):
    """Rest days, time-zone shift, and the referee's historical penalty tendency (before each game)."""
    games = [g for g in games if int(g["season"]) in seasons]
    games.sort(key=lambda g: (g.get("gameday") or "", g.get("game_id") or ""))
    league_n = sum(1 for g in games if g["game_id"] in game_pen)
    league_avg = (sum(game_pen[g["game_id"]] for g in games if g["game_id"] in game_pen) / league_n) if league_n else 0.0
    ref_sum, ref_n = defaultdict(float), defaultdict(int)
    rows = []
    for g in games:
        ref = (g.get("referee") or "").strip()
        k = 8.0
        ref_pen = ((ref_sum[ref] + k * league_avg) / (ref_n[ref] + k) - league_avg) if ref and league_n else 0.0
        home, away = norm_team(g["home_team"]), norm_team(g["away_team"])
        site = TZ.get(home, 0)
        for team, rest in ((home, g.get("home_rest")), (away, g.get("away_rest"))):
            r = to_float(rest)
            rows.append({"team": team, "season": g["season"], "week": g["week"], "rest": r if r is not None else 7.0,
                         "tz_shift": TZ.get(team, 0) - site,
                         "ref_pen": round(ref_pen, 3), "referee": ref})
        if ref and g["game_id"] in game_pen:
            ref_sum[ref] += game_pen[g["game_id"]]
            ref_n[ref] += 1
    return rows


# ------------------------------------------------------------------ play by play
PASS_FRIENDLY = ("defensive pass interference", "defensive holding", "illegal contact")


def process_pbp(text, team_week, player_week, game_pen, pen_detail=None):
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
            continue
        gid = row.get("game_id")
        if row.get("penalty") == "1" and gid:
            game_pen[gid] += 1
            if pen_detail is not None and row.get("penalty_team") and row.get("week"):
                d = pen_detail[(row.get("season"), row.get("week"), norm_team(row["penalty_team"]))]
                ptype = (row.get("penalty_type") or "").strip().lower()
                d["flags"] += 1
                d["yds"] += abs(flt(row.get("penalty_yards")))
                if ptype in PASS_FRIENDLY:
                    d["pf"] += 1
                if ptype == "offensive holding":
                    d["oh"] += 1
        pos, dfn = norm_team(row.get("posteam") or ""), norm_team(row.get("defteam") or "")
        week, season = row.get("week"), row.get("season")
        if not pos or not week or row.get("two_point_attempt") == "1":
            continue
        is_pass, is_rush = row.get("pass") == "1", row.get("rush") == "1"
        if not (is_pass or is_rush):
            continue
        t = team_week[(season, week, pos)]
        d = team_week[(season, week, dfn)]
        t["plays"] += 1
        if is_pass:
            t["pass"] += 1
        if row.get("qb_dropback") == "1":
            t["dropbacks"] += 1
            d["def_dropbacks"] += 1
            if row.get("sack") == "1":
                t["sacks"] += 1
                d["def_sacks"] += 1
            if row.get("qb_hit") == "1":
                t["hits"] += 1
                d["def_hits"] += 1
        wp, down, qtr = to_float(row.get("wp")), to_float(row.get("down")), to_float(row.get("qtr"))
        if wp is not None and 0.2 <= wp <= 0.8 and down in (1.0, 2.0) and qtr is not None and qtr <= 3:
            t["neutral"] += 1
            if is_pass:
                t["neutral_pass"] += 1
        yl = to_float(row.get("yardline_100"))
        if is_rush and row.get("rusher_player_id"):
            p = player_week[(row["rusher_player_id"], season, week)]
            p["rz_car"] += 1 if (yl is not None and yl <= 10) else 0
            p["gl_car"] += 1 if (yl is not None and yl <= 5) else 0
        if is_pass and row.get("sack") != "1" and row.get("receiver_player_id"):
            p = player_week[(row["receiver_player_id"], season, week)]
            p["rz_tgt"] += 1 if (yl is not None and yl <= 20) else 0


def write_csv(path, rows, cols):
    os.makedirs("data", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"  wrote {path}: {len(rows)} rows")


def main():
    this = current_season()
    seasons = list(range(this - YEARS_BACK, this + 1))
    try:
        games = load_all_games()
    except Exception as e:
        print("Could not load the schedule:", e)
        sys.exit(1)

    team_week = defaultdict(Counter)
    player_week = defaultdict(Counter)
    game_pen = Counter()
    pen_detail = defaultdict(Counter)
    for y in seasons:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print(f"  {y}: play-by-play not available ({e})")
            continue
        process_pbp(text, team_week, player_week, game_pen, pen_detail)
        print(f"  {y}: play-by-play processed")

    # rest, travel, referee: needs the schedule; referee tendency also needs play-by-play penalty counts
    write_csv(OUT_GAME, build_game_rows(games, game_pen, set(seasons)),
              ["team", "season", "week", "rest", "tz_shift", "ref_pen", "referee"])

    if pen_detail:
        write_csv(OUT_REF, [{"team": t, "season": s_, "week": w, "flags": c["flags"], "pen_yds": c["yds"],
                             "pf": c["pf"], "oh": c["oh"]} for (s_, w, t), c in pen_detail.items()],
                  ["team", "season", "week", "flags", "pen_yds", "pf", "oh"])

    if team_week:
        rows = []
        for (season, week, team), c in team_week.items():
            rows.append({"team": team, "season": season, "week": week, "plays": c["plays"], "pass_plays": c["pass"],
                         "neutral": c["neutral"], "neutral_pass": c["neutral_pass"], "dropbacks": c["dropbacks"],
                         "sacks": c["sacks"], "hits": c["hits"], "def_dropbacks": c["def_dropbacks"],
                         "def_sacks": c["def_sacks"], "def_hits": c["def_hits"]})
        write_csv(OUT_TEAM, rows, ["team", "season", "week", "plays", "pass_plays", "neutral", "neutral_pass",
                                   "dropbacks", "sacks", "hits", "def_dropbacks", "def_sacks", "def_hits"])

    # player level: snaps (nflverse snap counts) and shares (nflverse weekly player stats)
    pfr_to_gsis, name_to_gsis = {}, {}
    try:
        for r in read_csv_text(download(PLAYERS_URLS)):
            if r.get("pfr_id") and r.get("gsis_id"):
                pfr_to_gsis[r["pfr_id"]] = r["gsis_id"]
    except Exception as e:
        print("  player id table not available; matching snap counts by name instead:", e)
    merged = defaultdict(dict)
    for y in seasons:
        stats = load_stats(y)
        names = defaultdict(set)
        for r in stats:
            pid, wk = r.get("player_id"), r.get("week")
            if not pid or not wk or r.get("season_type") not in (None, "", "REG"):
                continue
            names[norm_name(r.get("player_display_name") or r.get("player_name"))].add(pid)
            m = merged[(pid, str(y), str(wk))]
            m["tgt_share"] = flt(r.get("target_share"))
            m["air_share"] = flt(r.get("air_yards_share"))
        try:
            snaps = read_csv_text(download([SNAP_URL], y))
        except Exception as e:
            print(f"  {y}: snap counts not available ({e})")
            snaps = []
        for r in snaps:
            if r.get("game_type") not in (None, "", "REG"):
                continue
            pid = pfr_to_gsis.get(r.get("pfr_player_id"))
            if not pid:
                cand = names.get(norm_name(r.get("player")), set())
                pid = next(iter(cand)) if len(cand) == 1 else None
            if pid and r.get("week"):
                merged[(pid, str(y), str(int(float(r["week"]))))]["snap_pct"] = flt(r.get("offense_pct"))
    for (pid, season, week), c in player_week.items():
        m = merged[(pid, season, week)]
        m["rz_tgt"], m["rz_car"], m["gl_car"] = c["rz_tgt"], c["rz_car"], c["gl_car"]
    rows = []
    for (pid, season, week), m in merged.items():
        rows.append({"gsis_id": pid, "season": season, "week": week, "snap_pct": m.get("snap_pct", ""),
                     "tgt_share": m.get("tgt_share", ""), "air_share": m.get("air_share", ""),
                     "rz_tgt": m.get("rz_tgt", 0), "rz_car": m.get("rz_car", 0), "gl_car": m.get("gl_car", 0)})
    if rows:
        write_csv(OUT_PLAYER, rows, ["gsis_id", "season", "week", "snap_pct", "tgt_share", "air_share", "rz_tgt",
                                     "rz_car", "gl_car"])
    else:
        print("No player-level context could be built.")


if __name__ == "__main__":
    main()

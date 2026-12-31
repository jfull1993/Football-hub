"""Kicker grades, and the kicker matchup table for upcoming games.

Everything comes from free nflverse data (play-by-play for field goals, extra points and kickoffs, the games file for
roof, wind and temperature, the players file for names). Weather for upcoming games comes from the hub's own forecast
file (data/game_context.csv, the same one the Home page uses), then the free Open-Meteo forecast, then the stadium's
average for the time of year. Nothing is charted by hand.

How a field goal is judged: a logistic curve is fitted on every field goal in the loaded seasons, using distance, wind,
cold, dome, and Denver's altitude. That gives each attempt an expected chance of going through. A kicker's field goal
score is how many percentage points he beat that expectation by, per attempt. Blocked kicks are left out, because the
kicker did not miss them.

Writes:
  data/grades_k_games.csv    one row per kicker per game
  data/grades_k_seasons.csv  one row per kicker per season
  data/k_matchups.csv        one row per team per upcoming game: kicker, venue conditions, projected attempts and points

If a source cannot be loaded the existing files are left untouched.
"""
import csv
import io
import json
import math
import sys
from collections import Counter, defaultdict

from fetch_context import PBP_URLS, PLAYERS_URLS, download, read_csv_text, write_csv
from fetch_splits import GAMES_URL, YEARS_BACK, current_season, get, norm_team, to_float

OUT_GAMES = "data/grades_k_games.csv"
OUT_SEASONS = "data/grades_k_seasons.csv"
OUT_MATCH = "data/k_matchups.csv"
HUB_WEATHER = "data/game_context.csv"
ESPN_TEAM = {"WSH": "WAS", "LAR": "LA", "JAC": "JAX", "OAK": "LV", "SD": "LAC", "STL": "LA"}

LONG = 45                      # a "long" field goal is this many yards or more
MIN_SEASON_FG = 15             # field goal attempts for a full-sample season
MIN_GAME_FG = 2                # field goal attempts for a full-sample game
# metric key, component grade column, volume column, weight in the overall grade
METRICS = [
    ("fg_oe", "g_fgoe", "fg_att", 50),
    ("fg_long", "g_long", "long_att", 15),
    ("xp_oe", "g_xp", "xp_att", 10),
    ("ko_epa", "g_ko", "ko_n", 25),
]
# how many attempts a row needs before it helps set the average and spread for that metric
REF_MIN = {
    "season": {"fg_oe": 15, "fg_long": 4, "xp_oe": 20, "ko_epa": 20},
    "game": {"fg_oe": 2, "fg_long": 1, "xp_oe": 2, "ko_epa": 3},
}
BUCKETS = [("u30", 0, 30), ("3039", 30, 40), ("4049", 40, 50), ("50p", 50, 99)]
COUNTERS = ["fg_att", "fg_made", "fg_exp", "long_att", "long_made", "long_exp", "blk", "xp_att", "xp_made", "xp_blk",
            "ko_n", "ko_epa_sum", "tb", "ko_dist_sum", "dist_sum", "indoor", "fgpts"] + \
           ["fg_a_" + b[0] for b in BUCKETS] + ["fg_m_" + b[0] for b in BUCKETS]
METRIC_COLS = ["fg_oe", "fg_long", "xp_oe", "ko_epa", "fg_pct", "avg_dist", "blk_rate", "tb_rate", "ko_dist", "indoor_share"]
GRADE_COLS = [m[1] for m in METRICS] + ["grade", "sample"]


# ------------------------------------------------------------------ small helpers
def to_grade(z):
    return max(20, min(99, int(round(60 + 12 * z))))


def spread(vals):
    n = len(vals)
    m = sum(vals) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / max(n - 1, 1))
    return m, sd or 1.0


def solve(A, b):
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        piv = M[c][c] or 1e-12
        for r in range(c + 1, n):
            f = M[r][c] / piv
            for k in range(c, n + 1):
                M[r][k] -= f * M[c][k]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (M[i][n] - sum(M[i][j] * x[j] for j in range(i + 1, n))) / (M[i][i] or 1e-12)
    return x


def features(dist, wind, temp, dome, denver):
    d = (dist - 40.0) / 10.0
    w = 0.0 if dome or wind is None else wind / 10.0
    cold = 0.0 if dome or temp is None else max(0.0, 50.0 - temp) / 10.0
    return [1.0, d, d * d, w, cold, 1.0 if dome else 0.0, 1.0 if denver else 0.0]


def fit_logit(X, y, iters=30, ridge=1e-3):
    k = len(X[0])
    b = [0.0] * k
    for _ in range(iters):
        A = [[0.0] * k for _ in range(k)]
        g = [0.0] * k
        for x, yy in zip(X, y):
            z = max(-30.0, min(30.0, sum(bi * xi for bi, xi in zip(b, x))))
            p = 1.0 / (1.0 + math.exp(-z))
            w = max(p * (1 - p), 1e-6)
            for i in range(k):
                g[i] += (yy - p) * x[i]
                for j in range(i, k):
                    A[i][j] += w * x[i] * x[j]
        for i in range(k):
            A[i][i] += ridge
            g[i] -= ridge * b[i]
            for j in range(i):
                A[i][j] = A[j][i]
        step = solve(A, g)
        b = [bi + si for bi, si in zip(b, step)]
        if max(abs(s) for s in step) < 1e-7:
            break
    return b


def pexp(b, dist, wind=None, temp=None, dome=False, denver=False):
    z = sum(bi * xi for bi, xi in zip(b, features(dist, wind, temp, dome, denver)))
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


# ------------------------------------------------------------------ play-by-play
def read_plays(text, season, plays):
    """Pulls field goals, extra points and kickoffs for one season out of the play-by-play text."""
    for r in csv.DictReader(io.StringIO(text)):
        if (r.get("season_type") or "REG") != "REG":
            continue
        pt = r.get("play_type")
        if pt not in ("field_goal", "extra_point", "kickoff"):
            continue
        kid = (r.get("kicker_player_id") or "").strip()
        if not kid:
            continue
        roof = (r.get("roof") or "").strip().lower()
        p = {
            "kind": {"field_goal": "fg", "extra_point": "xp", "kickoff": "ko"}[pt], "season": season,
            "week": int(float(r["week"])), "gid": r["game_id"], "kid": kid, "kname": (r.get("kicker_player_name") or "").strip(),
            "pos": norm_team(r.get("posteam") or ""), "def": norm_team(r.get("defteam") or ""), "home": norm_team(r.get("home_team") or ""),
            "away": norm_team(r.get("away_team") or ""), "dome": roof in ("dome", "closed"),
            "temp": to_float(r.get("temp")), "wind": to_float(r.get("wind")),
        }
        if pt == "field_goal":
            res = (r.get("field_goal_result") or "").strip().lower()
            if res not in ("made", "missed", "blocked"):
                continue
            dist = to_float(r.get("kick_distance"))
            if dist is None:
                yl = to_float(r.get("yardline_100"))
                dist = yl + 17 if yl is not None else None
            if dist is None:
                continue
            p.update({"dist": dist, "made": 1 if res == "made" else 0, "blocked": res == "blocked"})
        elif pt == "extra_point":
            res = (r.get("extra_point_result") or "").strip().lower()
            if res not in ("good", "failed", "blocked"):
                continue
            p.update({"made": 1 if res == "good" else 0, "blocked": res == "blocked"})
        else:
            if "onside" in (r.get("desc") or "").lower():
                continue
            epa = to_float(r.get("epa"))
            if epa is None:
                continue
            p.update({"epa": epa, "tb": 1 if to_float(r.get("touchback")) == 1 else 0, "dist": to_float(r.get("kick_distance"))})
        plays.append(p)


def fix_kickoff_side(plays):
    """posteam on a kickoff should be the kicking team, with EPA from its side (the league average is then below zero).
    If the file has it the other way round, flip the team and the sign so the kicker is credited correctly."""
    ko = [p for p in plays if p["kind"] == "ko"]
    if not ko:
        return
    mean = sum(p["epa"] for p in ko) / len(ko)
    if mean > 0:
        print("  kickoff EPA averages %+.2f, so posteam looks like the receiving team; flipping." % mean)
        for p in ko:
            p["pos"], p["def"] = p["def"], p["pos"]
            p["epa"] = -p["epa"]


def new_counter():
    return Counter({k: 0 for k in COUNTERS})


def add_play(c, p, model, xp_rate):
    if p["kind"] == "fg":
        if p["blocked"]:
            c["blk"] += 1
            return
        e = pexp(model, p["dist"], p["wind"], p["temp"], p["dome"], p["home"] == "DEN")
        c["fg_att"] += 1
        c["fg_made"] += p["made"]
        c["fg_exp"] += e
        c["fgpts"] += 3 * (p["made"] - e)
        c["dist_sum"] += p["dist"]
        c["indoor"] += 1 if p["dome"] else 0
        if p["dist"] >= LONG:
            c["long_att"] += 1
            c["long_made"] += p["made"]
            c["long_exp"] += e
        for name, lo, hi in BUCKETS:
            if lo <= p["dist"] < hi:
                c["fg_a_" + name] += 1
                c["fg_m_" + name] += p["made"]
    elif p["kind"] == "xp":
        if p["blocked"]:
            c["xp_blk"] += 1
            return
        c["xp_att"] += 1
        c["xp_made"] += p["made"]
    else:
        c["ko_n"] += 1
        c["ko_epa_sum"] += p["epa"]
        c["tb"] += p["tb"]
        c["ko_dist_sum"] += p["dist"] or 0.0


def metrics(c, xp_rate):
    m = {}
    fa, la, xa, kn = c["fg_att"], c["long_att"], c["xp_att"], c["ko_n"]
    m["fg_oe"] = (c["fg_made"] - c["fg_exp"]) / fa * 100 if fa else None
    m["fg_long"] = (c["long_made"] - c["long_exp"]) / la * 100 if la else None
    m["xp_oe"] = (c["xp_made"] / xa - xp_rate) * 100 if xa else None
    m["ko_epa"] = c["ko_epa_sum"] / kn if kn else None
    m["fg_pct"] = c["fg_made"] / fa if fa else None
    m["avg_dist"] = c["dist_sum"] / fa if fa else None
    m["blk_rate"] = c["blk"] / (fa + c["blk"]) if (fa + c["blk"]) else None
    m["tb_rate"] = c["tb"] / kn if kn else None
    m["ko_dist"] = c["ko_dist_sum"] / kn if kn else None
    m["indoor_share"] = c["indoor"] / fa if fa else None
    return m


def grade_rows(rows, level):
    """Adds component grades, grade and sample. Averages and spreads are taken within each season."""
    by_season = defaultdict(list)
    for r in rows:
        by_season[r["season"]].append(r)
    need = MIN_SEASON_FG if level == "season" else MIN_GAME_FG
    for season, rs in by_season.items():
        stats = {}
        for k, g, vol, w in METRICS:
            vals = [r[k] for r in rs if r[k] is not None and r[vol] >= REF_MIN[level][k]]
            stats[k] = spread(vals) if len(vals) >= 5 else None

        def comp(r):
            num = den = 0.0
            for k, g, vol, w in METRICS:
                if stats[k] is not None and r[k] is not None:
                    z = max(-3, min(3, (r[k] - stats[k][0]) / stats[k][1]))
                    num += w * z
                    den += w
            return num / den if den else None

        ref = [comp(r) for r in rs if r["fg_att"] >= need]
        ref = [v for v in ref if v is not None]
        ms = spread(ref) if len(ref) >= 5 else (0.0, 1.0)
        for r in rs:
            for k, g, vol, w in METRICS:
                if stats[k] is not None and r[k] is not None:
                    r[g] = to_grade(max(-3, min(3, (r[k] - stats[k][0]) / stats[k][1])))
                else:
                    r[g] = None
            c = comp(r)
            r["grade"] = to_grade(max(-3, min(3, (c - ms[0]) / ms[1]))) if c is not None else 60
            r["sample"] = "full" if r["fg_att"] >= need else "small"


def rounded(r):
    out = {}
    for k, v in r.items():
        if isinstance(v, float):
            out[k] = "" if math.isnan(v) else round(v, 4)
        else:
            out[k] = "" if v is None else v
    return out


# ------------------------------------------------------------------ names, games, matchups
def load_names():
    out = {}
    for u in PLAYERS_URLS:
        try:
            raw = get(u)
            if u.endswith(".gz"):
                import gzip
                raw = gzip.decompress(raw)
            for r in csv.DictReader(io.StringIO(raw.decode("utf-8"))):
                if r.get("gsis_id") and (r.get("display_name") or r.get("short_name")):
                    out[r["gsis_id"]] = r.get("display_name") or r.get("short_name")
            if out:
                return out
        except Exception as e:
            print("  players file not available (%s)" % str(e)[:80])
    return out


def load_games_file():
    rows = []
    for g in csv.DictReader(io.StringIO(get(GAMES_URL).decode("utf-8"))):
        if g.get("game_type") not in (None, "", "REG"):
            continue
        g["home_team"], g["away_team"] = norm_team(g["home_team"]), norm_team(g["away_team"])
        rows.append(g)
    return rows


def load_hub_weather():
    """The hub's own forecast for upcoming games, keyed by (away team, home team). Empty if the file is missing."""
    out = {}
    try:
        with open(HUB_WEATHER, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if "SCHEDULED" not in (r.get("status") or "SCHEDULED"):
                    continue
                away = norm_team(ESPN_TEAM.get(r.get("away", ""), r.get("away", "")))
                home = norm_team(ESPN_TEAM.get(r.get("home", ""), r.get("home", "")))
                out[(away, home)] = {"indoor": (r.get("indoor") or "").strip().upper() == "Y", "temp": to_float(r.get("temp_f")),
                                     "wind": to_float(r.get("wind_mph")), "gust": to_float(r.get("gust_mph")),
                                     "precip": to_float(r.get("precip_prob")), "conditions": (r.get("conditions") or "").strip()}
    except (OSError, csv.Error) as e:
        print("  hub weather file not used (%s)" % str(e)[:80])
    return out


def month_gap(a, b):
    d = abs(a - b)
    return min(d, 12 - d)


# stadium latitude and longitude, by home team, for the weather forecast
STADIUMS = {
    "ARI": (33.5276, -112.2626), "ATL": (33.7554, -84.4009), "BAL": (39.2780, -76.6227), "BUF": (42.7738, -78.7870),
    "CAR": (35.2258, -80.8528), "CHI": (41.8623, -87.6167), "CIN": (39.0955, -84.5161), "CLE": (41.5061, -81.6995),
    "DAL": (32.7473, -97.0945), "DEN": (39.7439, -105.0201), "DET": (42.3400, -83.0456), "GB": (44.5013, -88.0622),
    "HOU": (29.6847, -95.4107), "IND": (39.7601, -86.1639), "JAX": (30.3239, -81.6373), "KC": (39.0489, -94.4839),
    "LV": (36.0909, -115.1833), "LAC": (33.9535, -118.3392), "LA": (33.9535, -118.3392), "MIA": (25.9580, -80.2389),
    "MIN": (44.9738, -93.2575), "NE": (42.0909, -71.2643), "NO": (29.9511, -90.0812), "NYG": (40.8135, -74.0745),
    "NYJ": (40.8135, -74.0745), "PHI": (39.9008, -75.1675), "PIT": (40.4468, -80.0158), "SF": (37.4030, -121.9697),
    "SEA": (47.5952, -122.3316), "TB": (27.9759, -82.5033), "TEN": (36.1665, -86.7713), "WAS": (38.9076, -76.8645),
}
_FORECASTS = {}


def fetch_forecast(team, day, kickoff):
    """Average temperature (F) and wind (mph) from kickoff to three hours later, from the free Open-Meteo forecast.
    Returns None if the game is too far out, the stadium is unknown or the call fails."""
    pt = STADIUMS.get(team)
    if not pt or not day:
        return None
    key = (team, day)
    if key not in _FORECASTS:
        url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&hourly=temperature_2m,wind_speed_10m"
               "&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=America%%2FNew_York&start_date=%s&end_date=%s" % (pt[0], pt[1], day, day))
        try:
            h = json.loads(get(url).decode("utf-8"))["hourly"]
            _FORECASTS[key] = list(zip(h["time"], h["temperature_2m"], h["wind_speed_10m"]))
        except Exception as e:
            print("  no forecast for %s on %s (%s)" % (team, day, str(e)[:60]))
            _FORECASTS[key] = None
    rows = _FORECASTS[key]
    if not rows:
        return None
    try:
        hr = int((kickoff or "13:00")[:2])
    except ValueError:
        hr = 13
    sel = [(t, w) for ts, t, w in rows if ts[11:13].isdigit() and hr <= int(ts[11:13]) <= hr + 3 and t is not None and w is not None]
    if not sel:
        return None
    return sum(t for t, _ in sel) / len(sel), sum(w for _, w in sel) / len(sel)


def venue_conditions(games, home, gameday, this, upcoming_row, hub=None):
    """Roof, temperature and wind for an upcoming game. Order of preference: the hub's own forecast file, then values
    posted in the games file, then the Open-Meteo forecast for kickoff time, then the average for that stadium's outdoor
    games in the same part of the year. 'source' says which one was used."""
    hist = [g for g in games if g["home_team"] == home and (to_float(g.get("season")) or 0) >= this - YEARS_BACK and g.get("home_score") not in (None, "")]
    roofs = Counter((g.get("roof") or "").strip().lower() for g in hist if (g.get("roof") or "").strip())
    roof = roofs.most_common(1)[0][0] if roofs else ((upcoming_row.get("roof") or "").strip().lower() or "outdoors")
    surfaces = Counter((g.get("surface") or "").strip().lower() for g in hist if (g.get("surface") or "").strip())
    surface = (upcoming_row.get("surface") or "").strip().lower() or (surfaces.most_common(1)[0][0] if surfaces else "")
    base = {"roof": roof, "surface": surface, "gust": None, "precip": None, "conditions": ""}
    h = (hub or {}).get((upcoming_row.get("away_team"), home))
    if h and h["indoor"]:
        return dict(base, dome=True, temp=None, wind=None, typical=0, forecast=0, source="dome", roof="dome")
    if h and h["temp"] is not None and h["wind"] is not None:
        return dict(base, dome=False, temp=h["temp"], wind=h["wind"], gust=h["gust"], precip=h["precip"], conditions=h["conditions"],
                    typical=0, forecast=1, source="hub forecast", roof="outdoors" if roof in ("dome", "closed") else roof)
    if roof in ("dome", "closed"):
        return dict(base, dome=True, temp=None, wind=None, typical=0, forecast=0, source="dome")
    t, w = to_float(upcoming_row.get("temp")), to_float(upcoming_row.get("wind"))
    if t is not None and w is not None:
        return dict(base, dome=False, temp=t, wind=w, typical=0, forecast=1, source="games file")
    fc = fetch_forecast(home, gameday, upcoming_row.get("gametime"))
    if fc:
        return dict(base, dome=False, temp=fc[0], wind=fc[1], typical=0, forecast=1, source="open-meteo")
    month = int(gameday[5:7]) if gameday and len(gameday) >= 7 else 12
    near = [g for g in hist if (g.get("roof") or "").strip().lower() in ("outdoors", "open", "")
            and (g.get("gameday") or "")[5:7].isdigit() and month_gap(int(g["gameday"][5:7]), month) <= 1]
    ts = [to_float(g.get("temp")) for g in near if to_float(g.get("temp")) is not None]
    ws = [to_float(g.get("wind")) for g in near if to_float(g.get("wind")) is not None]
    return dict(base, dome=False, temp=sum(ts) / len(ts) if ts else None, wind=sum(ws) / len(ws) if ws else None,
                typical=1, forecast=0, source="typical")


def build_matchups(this, plays, season_rows, model, xp_rate, games, names, hub=None):
    done = [g for g in games if g.get("season") == str(this) and g.get("home_score") not in (None, "")]
    todo = [g for g in games if g.get("season") == str(this) and g.get("home_score") in (None, "")]
    if not todo:
        print("  no upcoming regular-season games in the games file; k_matchups.csv not changed")
        return None
    played = Counter()
    for g in done:
        played[g["home_team"]] += 1
        played[g["away_team"]] += 1
    cur = [p for p in plays if p["season"] == this]
    fg_for, fg_ag, xp_for, xp_ag = Counter(), Counter(), Counter(), Counter()
    last_game = {}
    for p in cur:
        if p["kind"] == "ko" or p["blocked"]:
            continue
        if p["kind"] == "fg":
            fg_for[p["pos"]] += 1
            fg_ag[p["def"]] += 1
        else:
            xp_for[p["pos"]] += 1
            xp_ag[p["def"]] += 1
        k = (p["pos"])
        last_game.setdefault(k, Counter())[(p["week"], p["kid"])] += 1
    kicker_of = {}
    for team, cnt in last_game.items():
        wk = max(w for (w, _) in cnt)
        kicker_of[team] = max(((n, kid) for (w, kid), n in cnt.items() if w == wk))[1]
    srow = {r["gsis_id"]: r for r in season_rows if r["season"] == this}
    lg_games = max(1, sum(played.values()) / 2)
    lg_fg = sum(fg_for.values()) / (2 * lg_games) if played else 1.8
    out = []
    for g in todo:
        gd = g.get("gameday") or ""
        cond = venue_conditions(games, g["home_team"], gd, this, g, hub)
        for team, opp, is_home in ((g["home_team"], g["away_team"], 1), (g["away_team"], g["home_team"], 0)):
            gp_t, gp_o = max(played[team], 1), max(played[opp], 1)
            fg_pg = fg_for[team] / gp_t if played[team] else lg_fg
            ag_pg = fg_ag[opp] / gp_o if played[opp] else lg_fg
            xp_pg = xp_for[team] / gp_t if played[team] else 2.5
            xa_pg = xp_ag[opp] / gp_o if played[opp] else 2.5
            kid = kicker_of.get(team, "")
            kr = srow.get(kid)
            att = kr["fg_att"] if kr else 0
            resid = (kr["fg_oe"] / 100.0 * att / (att + 30.0)) if kr and kr["fg_oe"] is not None else 0.0
            dist = kr["avg_dist"] if kr and kr["avg_dist"] else 38.5
            wind, temp, dome = cond["wind"], cond["temp"], cond["dome"]
            den = g["home_team"] == "DEN"

            def mk(d):
                return max(0.30, min(0.995, pexp(model, d, wind, temp, dome, den) + resid))
            att_proj = (fg_pg + ag_pg) / 2.0
            xp_proj = (xp_pg + xa_pg) / 2.0
            mp = mk(dist)
            out.append({
                "season": this, "week": g.get("week"), "game_id": g.get("game_id"), "gameday": gd, "team": team, "opp": opp, "home": is_home,
                "gsis_id": kid, "kicker": names.get(kid) or (kr["name"] if kr else ""), "grade": kr["grade"] if kr else "",
                "fg_att_season": att, "fg_pct": kr["fg_pct"] if kr else "", "avg_dist": dist,
                "roof": cond["roof"], "surface": cond["surface"], "temp": cond["temp"], "wind": cond["wind"], "typical": cond["typical"], "forecast": cond["forecast"], "wx_source": cond["source"],
                "gust": cond["gust"], "precip": cond["precip"], "conditions": cond["conditions"],
                "team_fg_pg": fg_pg, "opp_fg_allowed_pg": ag_pg, "proj_fg_att": att_proj,
                "make_35": mk(35), "make_45": mk(45), "make_55": mk(55), "proj_make": mp,
                "proj_fg_pts": att_proj * mp * 3, "proj_xp_att": xp_proj, "proj_xp_pts": xp_proj * xp_rate,
                "proj_pts": att_proj * mp * 3 + xp_proj * xp_rate,
            })
    return out


MATCH_COLS = ["season", "week", "game_id", "gameday", "team", "opp", "home", "gsis_id", "kicker", "grade", "fg_att_season", "fg_pct",
              "avg_dist", "roof", "surface", "temp", "wind", "typical", "forecast", "wx_source", "gust", "precip", "conditions", "team_fg_pg", "opp_fg_allowed_pg", "proj_fg_att",
              "make_35", "make_45", "make_55", "proj_make", "proj_fg_pts", "proj_xp_att", "proj_xp_pts", "proj_pts"]


# ------------------------------------------------------------------ main
def main():
    this = current_season()
    years = list(range(this - YEARS_BACK, this + 1))
    plays = []
    for y in years:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        before = len(plays)
        read_plays(text, y, plays)
        print("  %d: %d kicking plays" % (y, len(plays) - before))
    if not plays:
        print("No kicking plays could be loaded; leaving existing files untouched.")
        sys.exit(1)
    fix_kickoff_side(plays)

    fgs = [p for p in plays if p["kind"] == "fg" and not p["blocked"]]
    if len(fgs) < 300:
        print("Only %d field goals loaded, too few to fit the expectation curve; leaving existing files untouched." % len(fgs))
        sys.exit(1)
    model = fit_logit([features(p["dist"], p["wind"], p["temp"], p["dome"], p["home"] == "DEN") for p in fgs], [p["made"] for p in fgs])
    print("  field goal curve: " + ", ".join("%.3f" % b for b in model))
    print("  expected make %% at 30 / 40 / 50 / 55 yards, mild and outdoors: %.0f / %.0f / %.0f / %.0f" % tuple(100 * pexp(model, d, 5, 60) for d in (30, 40, 50, 55)))

    xp_by_year = defaultdict(lambda: [0, 0])
    for p in plays:
        if p["kind"] == "xp" and not p["blocked"]:
            xp_by_year[p["season"]][0] += p["made"]
            xp_by_year[p["season"]][1] += 1
    xp_rate = {y: (a / b if b else 0.94) for y, (a, b) in xp_by_year.items()}
    xp_now = xp_rate.get(this, 0.94)

    names = load_names()
    gcount, scount, gmeta, smeta, steam = {}, {}, {}, {}, defaultdict(Counter)
    for p in plays:
        gk = (p["season"], p["week"], p["gid"], p["kid"])
        sk = (p["season"], p["kid"])
        gc = gcount.setdefault(gk, new_counter())
        sc = scount.setdefault(sk, new_counter())
        add_play(gc, p, model, xp_rate)
        add_play(sc, p, model, xp_rate)
        gmeta[gk] = (p["pos"], p["def"], p["kname"])
        smeta.setdefault(sk, set()).add(p["gid"])
        steam[sk][p["pos"]] += 1

    def row(base, c, y):
        r = dict(base)
        r.update({k: c[k] for k in COUNTERS})
        r.update(metrics(c, xp_rate.get(y, 0.94)))
        return r

    game_rows = []
    for gk, c in gcount.items():
        y, wk, gid, kid = gk
        team, opp, kn = gmeta[gk]
        game_rows.append(row({"season": y, "week": wk, "game_id": gid, "gsis_id": kid, "name": names.get(kid) or kn, "team": team, "opp": opp}, c, y))
    season_rows = []
    for sk, c in scount.items():
        y, kid = sk
        team = steam[sk].most_common(1)[0][0]
        kn = next((gmeta[g][2] for g in gmeta if g[0] == y and g[3] == kid), kid)
        season_rows.append(row({"season": y, "gsis_id": kid, "name": names.get(kid) or kn, "team": team, "games": len(smeta[sk])}, c, y))
    grade_rows(game_rows, "game")
    grade_rows(season_rows, "season")
    by_year = defaultdict(list)
    for r in season_rows:
        by_year[r["season"]].append(r)
    for y, rs in by_year.items():
        for i, r in enumerate(sorted([r for r in rs if r["sample"] == "full"], key=lambda r: (-r["grade"], -(r["fg_oe"] or 0))), 1):
            r["rank"] = i
    for r in season_rows:
        r.setdefault("rank", "")

    gcols = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"] + COUNTERS + METRIC_COLS + GRADE_COLS
    scols = ["season", "gsis_id", "name", "team", "games"] + COUNTERS + METRIC_COLS + GRADE_COLS + ["rank"]
    game_rows.sort(key=lambda r: (r["season"], r["week"], r["team"], r["name"]))
    season_rows.sort(key=lambda r: (r["season"], -r["grade"], r["name"]))
    write_csv(OUT_GAMES, [rounded(r) for r in game_rows], gcols)
    write_csv(OUT_SEASONS, [rounded(r) for r in season_rows], scols)

    try:
        games = load_games_file()
        m = build_matchups(this, plays, season_rows, model, xp_now, games, names, load_hub_weather())
        if m:
            m.sort(key=lambda r: (int(float(r["week"] or 0)), r["gameday"], r["game_id"] or "", -r["home"]))
            write_csv(OUT_MATCH, [rounded(r) for r in m], MATCH_COLS)
    except Exception as e:
        print("  kicker matchups not built (%s); the grades were still written." % str(e)[:120])


if __name__ == "__main__":
    main()

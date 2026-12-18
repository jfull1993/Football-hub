"""Builds data/ctx_weather.csv: the weather at kickoff for every past regular-season game, so the models can learn
how rain, gusts, cold and wind change a game, and how a team that plays indoors handles an outdoor game.

Source: Open-Meteo's free historical weather archive (no key needed). One request covers one stadium for one
season, so a full build is a few hundred small requests. The file is built up over time: each run only fetches
games it does not have yet, and stops politely if it runs out of time or is told to slow down (the next run
carries on). Games inside a dome or with the roof closed get no request: they are marked indoors.

Columns: season, week, team, opp, home (Y/N), indoor (Y/N), temp (F), wind (mph), gust (mph), precip (inches per hour).
Weather is averaged over the first three hours after kickoff. Games at a stadium this script does not know
(some international games) are left out; the models simply treat those as having no weather information.
"""
import csv
import io
import json
import os
import sys
import time
import urllib.error
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from fetch_splits import GAMES_URL, YEARS_BACK, current_season, get, norm_team

OUT = "data/ctx_weather.csv"
FIELDS = ["season", "week", "team", "opp", "home", "indoor", "temp", "wind", "gust", "precip", "source"]
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
LAG_DAYS = 6                                          # the archive trails real time by a few days
BUDGET_SECS = int(os.environ.get("BUDGET_MIN", "30")) * 60
PAUSE = 0.8                                           # seconds between requests

# home stadium (latitude, longitude), using the team codes after norm_team (LA, LAC, LV)
HOME = {
    "ARI": (33.5276, -112.2626), "ATL": (33.7554, -84.4009), "BAL": (39.2780, -76.6227), "BUF": (42.7738, -78.7870),
    "CAR": (35.2258, -80.8528), "CHI": (41.8623, -87.6167), "CIN": (39.0955, -84.5161), "CLE": (41.5061, -81.6995),
    "DAL": (32.7473, -97.0945), "DEN": (39.7439, -105.0201), "DET": (42.3400, -83.0456), "GB": (44.5013, -88.0622),
    "HOU": (29.6847, -95.4107), "IND": (39.7601, -86.1639), "JAX": (30.3239, -81.6373), "KC": (39.0489, -94.4839),
    "LV": (36.0909, -115.1833), "LAC": (33.9535, -118.3392), "LA": (33.9535, -118.3392), "MIA": (25.9580, -80.2389),
    "MIN": (44.9738, -93.2577), "NE": (42.0909, -71.2643), "NO": (29.9511, -90.0812), "NYG": (40.8135, -74.0745),
    "NYJ": (40.8135, -74.0745), "PHI": (39.9008, -75.1675), "PIT": (40.4468, -80.0158), "SF": (37.4030, -121.9700),
    "SEA": (47.5952, -122.3316), "TB": (27.9759, -82.5033), "TEN": (36.1665, -86.7713), "WAS": (38.9078, -76.8645),
}
# teams that used to play somewhere else
OLD_HOME = {
    "LV": [(2020, (37.7516, -122.2005))],                                          # Oakland before 2020
    "LAC": [(2017, (32.7831, -117.1196)), (2020, (33.8644, -118.2611))],           # San Diego, then Carson
    "LA": [(2016, (38.6328, -90.1885)), (2020, (34.0141, -118.2879))],             # St. Louis, then the Coliseum
}
# international and neutral-site stadiums, matched on words in the stadium name
NEUTRAL = [("wembley", (51.5560, -0.2796)), ("tottenham", (51.6043, -0.0662)), ("twickenham", (51.4559, -0.3416)),
           ("allianz", (48.2188, 11.6247)), ("deutsche bank", (50.0686, 8.6455)), ("waldstadion", (50.0686, 8.6455)),
           ("azteca", (19.3029, -99.1505)), ("banorte", (19.3029, -99.1505)), ("neo qu", (-23.5453, -46.4742)),
           ("corinthians", (-23.5453, -46.4742)), ("bernab", (40.4531, -3.6883)), ("croke", (53.3609, -6.2512)),
           ("mcg", (-37.8200, 144.9834)), ("melbourne", (-37.8200, 144.9834))]


def venue(team, season, stadium, location):
    if (location or "").lower() == "neutral":
        s = (stadium or "").lower()
        for word, xy in NEUTRAL:
            if word in s:
                return xy
        return None
    xy = HOME.get(team)
    for before, old in OLD_HOME.get(team, []):
        if season < before:
            return old
    return xy


def kickoff_utc(day, clock):
    """Kickoff as a UTC datetime. nflverse lists kickoff in Eastern time."""
    try:
        h, m = [int(x) for x in (clock or "13:00").split(":")[:2]]
        y, mo, d = [int(x) for x in day.split("-")]
    except (ValueError, AttributeError):
        return None
    try:
        from zoneinfo import ZoneInfo
        local = datetime(y, mo, d, h, m, tzinfo=ZoneInfo("America/New_York"))
        return local.astimezone(timezone.utc)
    except Exception:
        offset = 4 if 3 <= mo <= 10 else 5   # rough fallback: daylight time March to October
        return datetime(y, mo, d, h, m, tzinfo=timezone.utc) + timedelta(hours=offset)


def read_existing():
    if not os.path.exists(OUT):
        return []
    with open(OUT, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_all(rows):
    os.makedirs("data", exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in FIELDS} for r in rows])
    os.replace(tmp, OUT)


def fetch_range(lat, lon, start, end):
    q = (f"?latitude={lat}&longitude={lon}&start_date={start}&end_date={end}"
         "&hourly=temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation"
         "&wind_speed_unit=mph&temperature_unit=fahrenheit&precipitation_unit=inch&timezone=GMT")
    for attempt in range(3):
        try:
            return json.loads(get(ARCHIVE + q).decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                print("  told to slow down; waiting a minute")
                time.sleep(60)
                continue
            raise
        except Exception:
            if attempt < 2:
                time.sleep(5)
                continue
            raise


def summarize(hourly, ko):
    """Average of the three hours starting at kickoff, or None if the data is missing."""
    times = hourly.get("time") or []
    idx = {t: i for i, t in enumerate(times)}
    out = {"temp": [], "wind": [], "gust": [], "precip": []}
    names = {"temp": "temperature_2m", "wind": "wind_speed_10m", "gust": "wind_gusts_10m", "precip": "precipitation"}
    start = ko.replace(minute=0, second=0, microsecond=0)
    for k in range(3):
        t = (start + timedelta(hours=k)).strftime("%Y-%m-%dT%H:00")
        i = idx.get(t)
        if i is None:
            continue
        for key, col in names.items():
            v = (hourly.get(col) or [None] * len(times))[i]
            if v is not None:
                out[key].append(float(v))
    if not all(out[k] for k in out):
        return None
    return {k: round(sum(v) / len(v), 3) for k, v in out.items()}


def main():
    started = time.time()
    this_season = current_season()
    first = this_season - YEARS_BACK
    cutoff = date.today() - timedelta(days=LAG_DAYS)
    existing = read_existing()
    done = {(r["season"], r["week"], r["team"]) for r in existing}
    text = get(GAMES_URL).decode("utf-8")
    new_rows, jobs = [], defaultdict(list)
    skipped_unknown = 0
    for g in csv.DictReader(io.StringIO(text)):
        if g.get("game_type") not in (None, "", "REG"):
            continue
        try:
            season = int(g["season"])
            day = date.fromisoformat(g["gameday"])
        except (KeyError, ValueError):
            continue
        if season < first or day > cutoff:
            continue
        home, away = norm_team(g["home_team"]), norm_team(g["away_team"])
        if (str(season), str(g["week"]), home) in done:
            continue
        roof = (g.get("roof") or "").lower()
        if roof in ("dome", "closed"):
            for team, opp, h in ((home, away, "Y"), (away, home, "N")):
                new_rows.append({"season": season, "week": g["week"], "team": team, "opp": opp, "home": h, "indoor": "Y",
                                 "temp": 70, "wind": 0, "gust": 0, "precip": 0, "source": "indoor"})
            continue
        xy = venue(home, season, g.get("stadium"), g.get("location"))
        if xy is None:
            skipped_unknown += 1
            continue
        jobs[(xy, season)].append(g)
    print(f"{len(new_rows)} indoor games noted; {sum(len(v) for v in jobs.values())} outdoor games to look up in {len(jobs)} requests"
          f" ({skipped_unknown} at unknown stadiums skipped)")
    if new_rows:
        write_all(existing + new_rows)
    got = 0
    stopped = False
    for (xy, season), games in sorted(jobs.items(), key=lambda kv: (-kv[0][1], kv[0][0])):
        if time.time() - started > BUDGET_SECS:
            print("Time budget used; the next run will carry on.")
            stopped = True
            break
        days = sorted(g["gameday"] for g in games)
        try:
            data = fetch_range(xy[0], xy[1], days[0], days[-1])
        except Exception as e:
            print(f"  request failed for {xy} {season}: {e}")
            if isinstance(e, urllib.error.HTTPError) and e.code == 429:
                stopped = True
                break
            continue
        hourly = data.get("hourly") or {}
        for g in games:
            ko = kickoff_utc(g["gameday"], g.get("gametime"))
            w = summarize(hourly, ko) if ko else None
            if w is None:
                continue
            home, away = norm_team(g["home_team"]), norm_team(g["away_team"])
            for team, opp, h in ((home, away, "Y"), (away, home, "N")):
                new_rows.append({"season": g["season"], "week": g["week"], "team": team, "opp": opp, "home": h, "indoor": "N",
                                 "temp": w["temp"], "wind": w["wind"], "gust": w["gust"], "precip": w["precip"], "source": "open-meteo"})
            got += 1
        write_all(existing + new_rows)
        time.sleep(PAUSE)
    total = len(existing) + len(new_rows)
    print(f"Looked up {got} outdoor games this run. File now holds {total} team-game rows." + (" More to come next run." if stopped else ""))


if __name__ == "__main__":
    main()

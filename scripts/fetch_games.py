import csv
import io
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone

GAMES_URL = "https://github.com/nflverse/nfldata/raw/master/data/games.csv"
WEATHER_URL = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
               "&hourly=temperature_2m,wind_speed_10m,precipitation_probability"
               "&temperature_unit=fahrenheit&wind_speed_unit=mph"
               "&timezone=America%2FNew_York&forecast_days=16")

# Approximate stadium coordinates (good enough for weather), keyed by nflverse team code.
STADIUMS = {
    "ARI": (33.5276, -112.2626), "ATL": (33.7554, -84.4009), "BAL": (39.2780, -76.6227),
    "BUF": (42.7738, -78.7870), "CAR": (35.2258, -80.8528), "CHI": (41.8623, -87.6167),
    "CIN": (39.0955, -84.5161), "CLE": (41.5061, -81.6995), "DAL": (32.7473, -97.0945),
    "DEN": (39.7439, -105.0201), "DET": (42.3400, -83.0456), "GB": (44.5013, -88.0622),
    "HOU": (29.6847, -95.4107), "IND": (39.7601, -86.1639), "JAX": (30.3239, -81.6373),
    "KC": (39.0489, -94.4839), "LA": (33.9535, -118.3392), "LAC": (33.9535, -118.3392),
    "LV": (36.0909, -115.1833), "MIA": (25.9580, -80.2389), "MIN": (44.9735, -93.2575),
    "NE": (42.0909, -71.2643), "NO": (29.9511, -90.0812), "NYG": (40.8135, -74.0745),
    "NYJ": (40.8135, -74.0745), "PHI": (39.9008, -75.1675), "PIT": (40.4468, -80.0158),
    "SEA": (47.5952, -122.3316), "SF": (37.4033, -121.9694), "TB": (27.9759, -82.5033),
    "TEN": (36.1665, -86.7713), "WAS": (38.9076, -76.8645),
}

LINE_COLS = ["spread_line", "total_line", "away_moneyline", "home_moneyline"]
HISTORY = "data/line_history.csv"
HISTORY_FIELDS = ["detected_at", "game_id", "gameday", "away_team", "home_team"] + LINE_COLS

OUT_FIELDS = ["game_id", "season", "week", "gameday", "gametime", "away_team", "home_team",
              "stadium", "location", "roof", "surface", "spread_line", "total_line",
              "away_moneyline", "home_moneyline", "temp_f", "wind_mph", "precip_pct",
              "weather_note"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def current_season():
    t = date.today()
    return t.year if t.month >= 3 else t.year - 1


def fetch_weather(lat, lon):
    data = json.loads(get(WEATHER_URL.format(lat=lat, lon=lon)))
    h = data["hourly"]
    return {t: (h["temperature_2m"][i], h["wind_speed_10m"][i],
                h["precipitation_probability"][i])
            for i, t in enumerate(h["time"])}


def log_line_changes(upcoming):
    """Append a row to the history file whenever a game's lines differ from the last logged row."""
    last = {}
    if os.path.exists(HISTORY):
        with open(HISTORY, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                last[r["game_id"]] = r
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    new_rows = []
    for g in upcoming:
        vals = {c: g.get(c, "") for c in LINE_COLS}
        if not any(vals.values()):
            continue
        prev = last.get(g["game_id"])
        if prev is None or any(prev[c] != vals[c] for c in LINE_COLS):
            new_rows.append({"detected_at": now, "game_id": g["game_id"],
                             "gameday": g.get("gameday", ""),
                             "away_team": g.get("away_team", ""),
                             "home_team": g.get("home_team", ""), **vals})
    is_new = not os.path.exists(HISTORY)
    with open(HISTORY, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HISTORY_FIELDS)
        if is_new:
            w.writeheader()
        w.writerows(new_rows)
    return len(new_rows)


def main():
    season = current_season()
    text = get(GAMES_URL).decode("utf-8")
    games = [g for g in csv.DictReader(io.StringIO(text))
             if g.get("season") == str(season)]
    if not games:
        print(f"No games found for season {season}.")
        sys.exit(1)
    os.makedirs("data", exist_ok=True)

    with open("data/games_season.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(games[0].keys()))
        w.writeheader()
        w.writerows(games)

    today = date.today()
    last = today + timedelta(days=8)
    upcoming = [g for g in games
                if g.get("gameday") and today.isoformat() <= g["gameday"] <= last.isoformat()]

    logged = log_line_changes(upcoming)

    cache = {}
    rows = []
    for g in upcoming:
        row = {k: g.get(k, "") for k in OUT_FIELDS}
        row.update({"temp_f": "", "wind_mph": "", "precip_pct": "", "weather_note": ""})
        coords = STADIUMS.get(g.get("home_team"))
        if g.get("roof") in ("dome", "closed"):
            row["weather_note"] = "indoors"
        if g.get("location") == "Neutral" or not coords:
            row["weather_note"] = (row["weather_note"] + " no weather (neutral site)").strip()
        else:
            try:
                if coords not in cache:
                    cache[coords] = fetch_weather(*coords)
                key = f"{g['gameday']}T{g.get('gametime', '13:00')[:2]}:00"
                if key in cache[coords]:
                    row["temp_f"], row["wind_mph"], row["precip_pct"] = cache[coords][key]
            except Exception as e:
                print(f"Weather lookup failed for {g.get('home_team')}: {e}")
        rows.append(row)

    with open("data/games_upcoming.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUT_FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(games)} games in season {season}, {len(rows)} upcoming with weather, "
          f"{logged} line changes logged.")


if __name__ == "__main__":
    main()

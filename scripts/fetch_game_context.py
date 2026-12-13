"""Builds data/game_context.csv: one row per game this week with the point spread, the game total
and the weather at kickoff. Spread and total come from ESPN (free). Wind and rain come from
Open-Meteo (free, no key). Never fails the build: any problem just means blanks."""
import csv
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
OUT = "data/game_context.csv"
FIELDS = ["fetched_at", "game_id", "game", "away", "home", "kickoff_utc", "status", "fav_team", "fav_spread",
          "home_spread", "total", "odds_provider", "indoor", "temp_f", "wind_mph", "gust_mph",
          "precip_prob", "precip_in", "conditions", "away_ml", "home_ml"]

# approximate stadium locations (home team abbreviation -> latitude, longitude)
STADIUMS = {
    "ARI": (33.5276, -112.2626), "ATL": (33.7554, -84.4009), "BAL": (39.2780, -76.6227),
    "BUF": (42.7738, -78.7870), "CAR": (35.2258, -80.8528), "CHI": (41.8623, -87.6167),
    "CIN": (39.0955, -84.5161), "CLE": (41.5061, -81.6995), "DAL": (32.7473, -97.0945),
    "DEN": (39.7439, -105.0201), "DET": (42.3400, -83.0456), "GB": (44.5013, -88.0622),
    "HOU": (29.6847, -95.4107), "IND": (39.7601, -86.1639), "JAX": (30.3239, -81.6373),
    "KC": (39.0489, -94.4839), "LV": (36.0909, -115.1833), "LAC": (33.9535, -118.3392),
    "LAR": (33.9535, -118.3392), "MIA": (25.9580, -80.2389), "MIN": (44.9738, -93.2577),
    "NE": (42.0909, -71.2643), "NO": (29.9511, -90.0812), "NYG": (40.8135, -74.0745),
    "NYJ": (40.8135, -74.0745), "PHI": (39.9008, -75.1675), "PIT": (40.4468, -80.0158),
    "SF": (37.4030, -121.9700), "SEA": (47.5952, -122.3316), "TB": (27.9759, -82.5033),
    "TEN": (36.1665, -86.7713), "WSH": (38.9076, -76.8645), "WAS": (38.9076, -76.8645),
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def clean_cond(v):
    """ESPN sometimes sends a bare code number (like 7) instead of words; treat that as blank."""
    v = str(v or "").strip()
    return "" if v.isdigit() else v


def parse_odds(comp, home, away):
    """Returns favorite team, favorite's spread (positive), home spread (negative = home favored), total, provider."""
    odds = comp.get("odds") or []
    if not odds:
        return "", "", "", "", ""
    o = odds[0] or {}
    total = num(o.get("overUnder"))
    provider = (o.get("provider") or {}).get("name", "")
    fav, mag = "", None
    m = re.match(r"^\s*([A-Z]{2,4})\s*(-?\d+(?:\.\d+)?)\s*$", str(o.get("details") or ""))
    if m:
        fav, mag = m.group(1), abs(float(m.group(2)))
    elif str(o.get("details") or "").strip().upper() in ("EVEN", "PK", "PICK"):
        fav, mag = "", 0.0
    if mag is None:
        sp = num(o.get("spread"))
        if sp is not None:  # the number is from the home team's side: negative = home favored
            fav, mag = (home if sp < 0 else away), abs(sp)
    if mag is None:
        return "", "", "", ("" if total is None else total), provider
    home_spread = -mag if fav == home else (mag if fav == away else 0.0)
    return fav, mag, home_spread, ("" if total is None else total), provider


def _ml(x):
    """An American moneyline from a number or text like '-142' or 'EVEN'."""
    if isinstance(x, str) and x.strip().upper() in ("EVEN", "EV"):
        return 100
    v = num(x)
    return None if v is None else int(v)


def _from_odds(o):
    """Try the several shapes ESPN uses for moneylines inside one odds block."""
    o = o or {}
    a = _ml((o.get("awayTeamOdds") or {}).get("moneyLine"))
    h = _ml((o.get("homeTeamOdds") or {}).get("moneyLine"))
    if a is None or h is None:
        ml = o.get("moneyline") or {}
        for key in ("close", "current", "open"):
            a2 = _ml(((ml.get("away") or {}).get(key) or {}).get("odds"))
            h2 = _ml(((ml.get("home") or {}).get(key) or {}).get("odds"))
            if a2 is not None and h2 is not None:
                a, h = a2, h2
                break
    return a, h


def moneylines(comp, event_id=""):
    """American moneylines for the away and home team, or blanks.
    Reads the scoreboard first; if it has none, asks ESPN's per-game page (pickcenter)."""
    for o in comp.get("odds") or []:
        a, h = _from_odds(o)
        if a is not None and h is not None:
            return a, h
    if event_id:
        try:
            d = get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event=" + str(event_id))
            for o in d.get("pickcenter") or []:
                a, h = _from_odds(o)
                if a is not None and h is not None:
                    return a, h
        except Exception as e:
            print("  moneyline lookup failed for", event_id, e)
    return "", ""


def weather_at(home, kickoff_iso):
    """Wind, gusts, rain chance and rain amount for the hour nearest kickoff (Open-Meteo)."""
    loc = STADIUMS.get(home)
    if not loc or not kickoff_iso:
        return {}
    try:
        q = urllib.parse.urlencode({
            "latitude": loc[0], "longitude": loc[1], "timezone": "UTC", "forecast_days": 10,
            "hourly": "temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation_probability,precipitation",
            "wind_speed_unit": "mph", "temperature_unit": "fahrenheit", "precipitation_unit": "inch"})
        w = get("https://api.open-meteo.com/v1/forecast?" + q).get("hourly", {})
        want = datetime.fromisoformat(kickoff_iso.replace("Z", "+00:00")).strftime("%Y-%m-%dT%H:00")
        times = w.get("time", [])
        if want not in times:
            return {}
        i = times.index(want)
        pick = lambda k: (w.get(k) or [None] * len(times))[i]
        return {"temp_f": pick("temperature_2m"), "wind_mph": pick("wind_speed_10m"),
                "gust_mph": pick("wind_gusts_10m"), "precip_prob": pick("precipitation_probability"),
                "precip_in": pick("precipitation")}
    except Exception as e:
        print("  weather lookup failed for", home, ":", e)
        return {}


def main():
    sb = get(SCOREBOARD)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    rows = []
    for ev in sb.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        teams = {c.get("homeAway"): (c.get("team") or {}).get("abbreviation", "") for c in comp.get("competitors", [])}
        home, away = teams.get("home", ""), teams.get("away", "")
        venue = comp.get("venue") or {}
        indoor = bool(venue.get("indoor"))
        kickoff = ev.get("date", "")
        fav, mag, hsp, total, provider = parse_odds(comp, home, away)
        aml, hml = moneylines(comp, ev.get("id", ""))
        espn_w = ev.get("weather") or comp.get("weather") or {}
        wx = {} if indoor else weather_at(home, kickoff)
        status = ((ev.get("status") or {}).get("type") or {}).get("name", "")
        row = {"fetched_at": now, "game_id": ev.get("id", ""), "game": f"{away} @ {home}", "away": away,
               "home": home, "kickoff_utc": kickoff, "status": status, "fav_team": fav, "fav_spread": mag,
               "home_spread": hsp, "total": total, "odds_provider": provider, "indoor": "Y" if indoor else "N",
               "temp_f": wx.get("temp_f", espn_w.get("temperature", "")),
               "wind_mph": 0 if indoor else wx.get("wind_mph", ""),
               "gust_mph": 0 if indoor else wx.get("gust_mph", ""),
               "precip_prob": 0 if indoor else wx.get("precip_prob", ""),
               "precip_in": 0 if indoor else wx.get("precip_in", ""),
               "conditions": "Indoors" if indoor else clean_cond(espn_w.get("displayValue", "")),
               "away_ml": aml, "home_ml": hml}
        rows.append(row)
        print(f"{row['game']:10} {status[7:]:10} fav {fav or '-':4} {mag if mag != '' else '-'} total {total if total != '' else '-'} "
              f"| ML {aml if aml != '' else '-'}/{hml if hml != '' else '-'} | indoor {row['indoor']} | {row['temp_f']}F wind {row['wind_mph']} gust {row['gust_mph']} rain {row['precip_prob']}% | {row['conditions']}")
    if not rows:
        print("no games found; leaving the file as it was")
        return
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print("saved", len(rows), "games to", OUT)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("game context failed (build not failed):", e)

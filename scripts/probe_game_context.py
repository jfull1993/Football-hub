"""Discovery only: shows what free sources give for each game's spread, total and weather.
Writes nothing. Just prints, so we can see what is really there."""
import json
import urllib.parse
import urllib.request

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={}"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def short(x, n=300):
    s = json.dumps(x, default=str)
    return s if len(s) <= n else s[:n] + "..."


def main():
    try:
        sb = get(SCOREBOARD)
    except Exception as e:
        print("scoreboard failed:", e)
        return
    events = sb.get("events", [])
    print("games on scoreboard:", len(events))
    for i, ev in enumerate(events):
        comp = (ev.get("competitions") or [{}])[0]
        name = ev.get("shortName")
        venue = comp.get("venue") or {}
        addr = venue.get("address") or {}
        print("\n==", name, "| status:", (ev.get("status") or {}).get("type", {}).get("name"))
        print("  venue:", venue.get("fullName"), "| indoor:", venue.get("indoor"),
              "| city:", addr.get("city"), addr.get("state"))
        print("  weather on scoreboard:", short(ev.get("weather") or comp.get("weather")))
        print("  scoreboard odds:", short(comp.get("odds")))
        if i < 4:  # look deeper at the first few games only
            try:
                sm = get(SUMMARY.format(ev["id"]))
                print("  summary keys:", sorted(sm.keys()))
                print("  pickcenter:", short(sm.get("pickcenter"), 600))
                print("  gameInfo:", short(sm.get("gameInfo"), 500))
            except Exception as e:
                print("  summary failed:", e)
    # can the runner reach the free weather service?
    try:
        q = urllib.parse.urlencode({"latitude": 39.0997, "longitude": -94.5786,
                                    "hourly": "temperature_2m,wind_speed_10m,precipitation_probability",
                                    "forecast_days": 2, "wind_speed_unit": "mph", "temperature_unit": "fahrenheit"})
        w = get("https://api.open-meteo.com/v1/forecast?" + q)
        print("\nweather test (Kansas City): ok, first hours:", short(w.get("hourly", {}).get("wind_speed_10m", [])[:6]))
    except Exception as e:
        print("\nweather test failed:", e)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("probe error:", e)

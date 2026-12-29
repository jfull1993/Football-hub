"""Read-only check: where can we get the referee for each game, and how complete is each source?
Compares (1) the nflverse schedule file we use now, (2) the nflverse officials file, (3) ESPN's free game pages.
Prints a report. Changes no data."""
import csv, io, json, time, datetime as dt, urllib.request

GAMES_URL = "https://github.com/nflverse/nfldata/raw/master/data/games.csv"
OFFICIALS_URL = "https://github.com/nflverse/nflverse-data/releases/download/officials/officials.csv"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/"
TEAM = "NE"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def table(url):
    return list(csv.DictReader(io.StringIO(get(url).decode("utf-8"))))


def espn_json(path):
    return json.loads(get(ESPN + path).decode("utf-8"))


def espn_referee(event_id):
    try:
        s = espn_json("summary?event=" + str(event_id))
    except Exception as e:
        return None, "error " + str(e)[:60]
    offs = (s.get("gameInfo") or {}).get("officials") or []
    for o in offs:
        pos = ((o.get("position") or {}).get("displayName") or (o.get("position") or {}).get("name") or "").lower()
        if "referee" in pos:
            return o.get("fullName") or o.get("displayName"), "ok"
    if offs:
        return (offs[0].get("fullName") or offs[0].get("displayName")), "first official (no position label)"
    return None, "no officials listed"


def main():
    print("=== 1. Schedule file we use now (nflverse games.csv) ===")
    games = table(GAMES_URL)
    seasons = sorted({int(g["season"]) for g in games if g.get("season")})
    cur = seasons[-1]
    for y in seasons[-4:]:
        gs = [g for g in games if g["season"] == str(y) and g.get("home_score") not in ("", None)]
        blank = [g for g in gs if not (g.get("referee") or "").strip()]
        print("  %d: %d games played, %d with a referee, %d blank" % (y, len(gs), len(gs) - len(blank), len(blank)))
    ne = [g for g in games if g["season"] == str(cur) and TEAM in (g["home_team"], g["away_team"])]
    ne.sort(key=lambda g: g["gameday"])
    print("\n  %s games in %d (week, date, opponent, played?, referee):" % (TEAM, cur))
    for g in ne:
        opp = g["away_team"] if g["home_team"] == TEAM else g["home_team"]
        played = "played" if g.get("home_score") not in ("", None) else "upcoming"
        print("   wk %-2s %s vs %-3s %-8s %s" % (g["week"], g["gameday"], opp, played, g.get("referee") or "-- blank --"))
    up = [g for g in games if g["season"] == str(cur) and g.get("home_score") in ("", None)]
    print("\n  Upcoming games this season: %d, with a referee already filled in: %d" % (len(up), sum(1 for g in up if (g.get("referee") or "").strip())))

    print("\n=== 2. nflverse officials file ===")
    try:
        off = table(OFFICIALS_URL)
        print("  columns:", list(off[0].keys()))
        poscol = next((c for c in off[0] if "pos" in c.lower()), None)
        for y in seasons[-4:]:
            rows = [r for r in off if r.get("season") == str(y)]
            refs = {r["game_id"] for r in rows if (r.get(poscol) or "").strip().lower() in ("referee", "r")}
            allg = {r["game_id"] for r in rows}
            print("  %d: %d games listed, %d with a referee row" % (y, len(allg), len(refs)))
        ids = {g["game_id"] for g in ne}
        have = {r["game_id"] for r in off if r["game_id"] in ids and (r.get(poscol) or "").strip().lower() in ("referee", "r")}
        print("  %s %d games covered by this file: %d of %d" % (TEAM, cur, len(have), len(ne)))
    except Exception as e:
        print("  could not read the officials file:", str(e)[:120])

    print("\n=== 3. ESPN game pages (free, no key) ===")
    try:
        sb = espn_json("scoreboard")
        evs = sb.get("events") or []
        print("  current scoreboard: %d games" % len(evs))
        found = 0
        for ev in evs:
            comp = (ev.get("competitions") or [{}])[0]
            names = " @ ".join(t["team"]["abbreviation"] for t in reversed(comp.get("competitors") or []))
            status = ((ev.get("status") or {}).get("type") or {}).get("description", "")
            ref, note = espn_referee(ev["id"])
            found += 1 if ref else 0
            print("   %-12s %-12s %s %s" % (names, status, ref or "-- none --", "" if ref else "(" + note + ")"))
            time.sleep(0.4)
        print("  referee shown for %d of %d current games" % (found, len(evs)))
    except Exception as e:
        print("  could not read the ESPN scoreboard:", str(e)[:120])
    print("\n  Past %s games, by ESPN:" % TEAM)
    played = [g for g in ne if g.get("home_score") not in ("", None)]
    got = 0
    for g in played:
        d = g["gameday"].replace("-", "")
        try:
            sb = espn_json("scoreboard?dates=" + d)
        except Exception as e:
            print("   %s: scoreboard error %s" % (g["gameday"], str(e)[:60])); continue
        ev = None
        for e_ in sb.get("events") or []:
            abbrs = [t["team"]["abbreviation"] for t in (e_.get("competitions") or [{}])[0].get("competitors") or []]
            if TEAM in abbrs:
                ev = e_
        if not ev:
            print("   %s: not found on ESPN scoreboard" % g["gameday"]); continue
        ref, note = espn_referee(ev["id"])
        got += 1 if ref else 0
        print("   wk %-2s %s %s %s" % (g["week"], g["gameday"], ref or "-- none --", "" if ref else "(" + note + ")"))
        time.sleep(0.4)
    print("  ESPN gave a referee for %d of %d played %s games" % (got, len(played), TEAM))


main()

"""Game-day inactives from ESPN (free, no key). Version 4.

A game's roster lists every player with a didNotPlay flag. Players flagged true are
the inactives (about 7 per team). Full names come from the team roster by player id.
Writes data/inactives_latest.csv (only games that have not finished). Never fails the build.
"""
import csv
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
TEAM_ROSTER = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/{tid}/roster"
GAME_ROSTER = ("https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{eid}"
               "/competitions/{eid}/competitors/{tid}/roster")
OUT = "data/inactives_latest.csv"
FIELDS = ["fetched_at", "game", "team", "player", "position", "injury", "source"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def try_get(url, label):
    try:
        return get(url)
    except Exception as e:  # noqa: BLE001
        print(f"  {label}: could not fetch ({type(e).__name__}: {str(e)[:80]})")
        return None


def team_players(data):
    """Map player id -> (full name, position, injury status) from the team roster."""
    out = {}
    groups = data.get("athletes", []) if isinstance(data, dict) else []
    for g in groups:
        for a in (g.get("items", []) if isinstance(g, dict) else []):
            if not isinstance(a, dict):
                continue
            pos = a.get("position")
            inj = a.get("injuries") or []
            inj_status = inj[0].get("status", "") if inj and isinstance(inj[0], dict) else ""
            out[str(a.get("id", ""))] = (
                a.get("displayName") or a.get("fullName") or "",
                pos.get("abbreviation", "") if isinstance(pos, dict) else "",
                inj_status,
            )
    return out


def main():
    sb = try_get(SCOREBOARD, "scoreboard")
    if not sb:
        print("Scoreboard unavailable.")
        return
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    rows = []
    events = sb.get("events", [])
    print(f"{len(events)} games on the scoreboard.")
    for ev in events:
        eid = ev.get("id")
        game = ev.get("shortName", eid)
        state = (ev.get("status", {}).get("type", {}) or {}).get("state", "")
        comps = (ev.get("competitions") or [{}])[0].get("competitors", [])
        teams = [(c.get("team", {}).get("abbreviation", ""), c.get("team", {}).get("id", "")) for c in comps]
        print(f"- {game} ({state}, kickoff {ev.get('date', '')})")
        for abbr, tid in teams:
            ros = try_get(GAME_ROSTER.format(eid=eid, tid=tid), f"game roster {abbr}")
            if not ros:
                if state == "pre":
                    print(f"    {abbr}: game roster not published yet")
                continue
            entries = ros.get("entries", []) or []
            dnp = [e for e in entries if e.get("didNotPlay") is True]
            full = try_get(TEAM_ROSTER.format(tid=tid), f"team roster {abbr}")
            names = team_players(full) if full else {}
            found = []
            for e in dnp:
                pid = str(e.get("playerId"))
                name, pos, inj = names.get(pid, (e.get("displayName", ""), "", ""))
                found.append(f"{name} ({pos or '?'}, {inj or 'no injury listed'})")
                if state != "post":
                    rows.append([now, game, abbr, name, pos, inj, "didNotPlay"])
            print(f"    {abbr}: {len(entries)} on game roster, {len(dnp)} flagged didNotPlay")
            print("      ", "; ".join(found) if found else "none")
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(rows)
    print(f"Saved {len(rows)} rows to {OUT}.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("Unexpected error:", type(e).__name__, e)
        sys.exit(0)

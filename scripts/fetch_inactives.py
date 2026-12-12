"""Game-day inactives from ESPN (free, no key). Diagnostic version 3.

Idea: a game's roster list holds the players who dressed. Inactives = the team's
full roster minus that list. The finished game is used to test the idea.
Writes data/inactives_latest.csv (only games not finished). Never fails the build.
"""
import csv
import json
import os
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
TEAM_ROSTER = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/{tid}/roster"
GAME_ROSTER = ("https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{eid}"
               "/competitions/{eid}/competitors/{tid}/roster")
OUT = "data/inactives_latest.csv"
FIELDS = ["fetched_at", "game", "team", "player", "position", "note", "source"]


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
    """Flatten ESPN's team roster (grouped by position group) into a list of dicts."""
    out = []
    groups = data.get("athletes", []) if isinstance(data, dict) else []
    for g in groups:
        items = g.get("items", []) if isinstance(g, dict) else []
        for a in items:
            if not isinstance(a, dict):
                continue
            st = a.get("status")
            status = st.get("name", "") if isinstance(st, dict) else (st or "")
            inj = a.get("injuries") or []
            inj_status = inj[0].get("status", "") if inj and isinstance(inj[0], dict) else ""
            pos = a.get("position")
            out.append({
                "id": str(a.get("id", "")),
                "name": a.get("displayName") or a.get("fullName") or "",
                "pos": pos.get("abbreviation", "") if isinstance(pos, dict) else "",
                "status": status,
                "inj": inj_status,
            })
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
            ids = {str(e.get("playerId")) for e in entries}
            dnp = sum(1 for e in entries if e.get("didNotPlay") is True)
            starters = sum(1 for e in entries if e.get("starter") is True)
            full = try_get(TEAM_ROSTER.format(tid=tid), f"team roster {abbr}")
            players = team_players(full) if full else []
            missing = [p for p in players if p["id"] not in ids]
            print(f"    {abbr}: {len(entries)} on game roster (starters {starters}, didNotPlay {dnp}); team roster {len(players)}; missing from game roster {len(missing)}")
            print("      status mix of missing:", dict(Counter((p["status"] or "?") + "/" + (p["inj"] or "-") for p in missing)))
            print("      missing sample:", [f"{p['name']} ({p['pos']}, {p['status'] or '?'}/{p['inj'] or '-'})" for p in missing[:14]])
            if state != "post":
                for p in missing:
                    rows.append([now, game, abbr, p["name"], p["pos"], f"{p['status']}/{p['inj']}", "not on game roster"])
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

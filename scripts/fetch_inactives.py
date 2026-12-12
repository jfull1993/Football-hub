"""Game-day inactives from ESPN (free, no key). Diagnostic version 2.

Writes data/inactives_latest.csv. Never fails the build.
"""
import csv
import json
import os
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={eid}"
ROSTER = ("https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{eid}"
          "/competitions/{eid}/competitors/{tid}/roster")
OUT = "data/inactives_latest.csv"
FIELDS = ["fetched_at", "game", "team", "player", "position", "source"]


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


def athlete(entry):
    a = entry.get("athlete") if isinstance(entry.get("athlete"), dict) else entry
    name = a.get("displayName") or a.get("fullName") or ""
    pos = ""
    p = entry.get("position") if isinstance(entry.get("position"), dict) else a.get("position")
    if isinstance(p, dict):
        pos = p.get("abbreviation", "")
    return name, pos


def has_stats(entry):
    s = entry.get("statistics")
    if isinstance(s, dict):
        return bool(s.get("$ref")) or bool(s.get("splits"))
    return bool(s)


def injuries_of(summ):
    """Game-specific injury list that ESPN puts inside the game summary."""
    out = []
    for team in summ.get("injuries", []) or []:
        tname = (team.get("team") or {}).get("abbreviation", "")
        for i in team.get("injuries", []) or []:
            a = i.get("athlete") or {}
            out.append((tname, a.get("displayName", ""), (a.get("position") or {}).get("abbreviation", ""), i.get("status", "")))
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
    detail_done = False
    for ev in events:
        eid = ev.get("id")
        game = ev.get("shortName", eid)
        state = (ev.get("status", {}).get("type", {}) or {}).get("state", "")
        kick = ev.get("date", "")
        comps = (ev.get("competitions") or [{}])[0].get("competitors", [])
        teams = [(c.get("team", {}).get("abbreviation", ""), c.get("team", {}).get("id", "")) for c in comps]
        print(f"- {game} ({state}, kickoff {kick})")
        summ = try_get(SUMMARY.format(eid=eid), "summary")
        if summ:
            inj = injuries_of(summ)
            c = Counter(x[3] for x in inj)
            print(f"    summary injuries: {len(inj)} players, statuses {dict(c)}")
            for t, n, p, s in inj:
                if s.lower() in ("out", "doubtful", "injured reserve", "inactive"):
                    rows.append([now, game, t, n, p, "summary injuries: " + s])
        got_roster = False
        for abbr, tid in teams:
            if not tid:
                continue
            ros = try_get(ROSTER.format(eid=eid, tid=tid), f"roster {abbr}")
            if not ros:
                continue
            got_roster = True
            entries = ros.get("entries", []) or []
            act = Counter(str(e.get("active")) for e in entries)
            nostat = [e for e in entries if not has_stats(e)]
            print(f"    roster {abbr}: {len(entries)} entries, active flag counts {dict(act)}, without stats {len(nostat)}")
            print(f"      roster top-level keys: {list(ros.keys())[:12]}")
            if not detail_done and entries:
                print("      sample entry:", json.dumps(entries[0])[:600])
                print("      players without stats (first 10):", [athlete(e)[0] for e in nostat[:10]])
                detail_done = True
            for e in entries:
                if e.get("active") is False:
                    n, p = athlete(e)
                    rows.append([now, game, abbr, n, p, "roster active=false"])
        if state == "pre" and not got_roster:
            print("    (rosters not published yet for this game)")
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

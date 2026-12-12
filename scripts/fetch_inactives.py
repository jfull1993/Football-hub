"""Game-day inactives from ESPN (free, no key).

This is a first, exploratory version: ESPN does not document where inactives live,
so the script looks in the places they are known to show up and prints what it
finds. Run it once by hand and read the log.

Writes data/inactives_latest.csv (never writes anything else, never fails the build).
"""
import csv
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={eid}"
ROSTER = ("https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{eid}"
          "/competitions/{eid}/competitors/{tid}/roster")
OUT = "data/inactives_latest.csv"
FIELDS = ["fetched_at", "game", "team", "player", "position", "source"]
INACT_WORDS = ("inactive", "didnotplay", "scratch", "notactive", "dnp")


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def try_get(url, label):
    try:
        return get(url)
    except Exception as e:  # noqa: BLE001 - we want to keep going and report
        print(f"  {label}: could not fetch ({type(e).__name__}: {str(e)[:80]})")
        return None


def name_of(d):
    if not isinstance(d, dict):
        return "", ""
    a = d.get("athlete") if isinstance(d.get("athlete"), dict) else d
    name = a.get("displayName") or a.get("fullName") or a.get("shortName") or ""
    pos = ""
    p = a.get("position")
    if isinstance(p, dict):
        pos = p.get("abbreviation", "")
    elif isinstance(p, str):
        pos = p
    return name, pos


def walk(obj, path=""):
    """Yield (path, node) for every dict/list in the JSON."""
    yield path, obj
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, f"{path}/{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, f"{path}[{i}]")


def find_inactives(data, team_hint=""):
    """Look for lists/flags that mean 'not playing'. Returns [(team, player, pos, where)]."""
    found = []
    for path, node in walk(data):
        low = path.lower()
        # 1) a key whose name says inactive, holding a list of players
        if isinstance(node, list) and any(w in low.split("/")[-1] for w in INACT_WORDS):
            for item in node:
                name, pos = name_of(item)
                if name:
                    found.append((team_hint, name, pos, path))
        # 2) a player record flagged as not active / did not play
        if isinstance(node, dict):
            flagged = node.get("didNotPlay") is True or node.get("active") is False or node.get("inactive") is True
            if flagged:
                name, pos = name_of(node)
                if name:
                    found.append((team_hint, name, pos, path))
    return found


def shape(data, depth=2):
    """Short description of an object's keys, for the log."""
    if isinstance(data, dict):
        if depth == 0:
            return "{...}"
        return "{" + ", ".join(f"{k}: {shape(v, depth - 1)}" for k, v in list(data.items())[:12]) + "}"
    if isinstance(data, list):
        return f"[{len(data)} x {shape(data[0], depth - 1) if data else ''}]"
    return type(data).__name__


def main():
    sb = try_get(SCOREBOARD, "scoreboard")
    if not sb:
        print("Scoreboard unavailable; nothing to do.")
        return
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    rows, seen = [], set()
    events = sb.get("events", [])
    print(f"{len(events)} games on the scoreboard.")
    for ev in events:
        eid = ev.get("id")
        game = ev.get("shortName", eid)
        state = (ev.get("status", {}).get("type", {}) or {}).get("state", "")
        comps = (ev.get("competitions") or [{}])[0].get("competitors", [])
        teams = [(c.get("team", {}).get("abbreviation", ""), c.get("team", {}).get("id", "")) for c in comps]
        print(f"- {game} ({state})")
        # Source 1: game summary
        summ = try_get(SUMMARY.format(eid=eid), "summary")
        if summ:
            print("    summary keys:", ", ".join(list(summ.keys())[:20]))
            hits = find_inactives(summ)
            print(f"    summary: {len(hits)} inactive-looking players")
            for t, n, p, w in hits:
                if (game, n) not in seen:
                    seen.add((game, n))
                    rows.append([now, game, t, n, p, "summary" + w[:60]])
        # Source 2: team rosters for this game
        for abbr, tid in teams:
            if not tid:
                continue
            ros = try_get(ROSTER.format(eid=eid, tid=tid), f"roster {abbr}")
            if not ros:
                continue
            entries = ros.get("entries", []) if isinstance(ros, dict) else []
            hits = find_inactives(ros, abbr)
            print(f"    roster {abbr}: {len(entries)} entries, {len(hits)} flagged, entry keys: {list(entries[0].keys())[:10] if entries else []}")
            for t, n, p, w in hits:
                if (game, n) not in seen:
                    seen.add((game, n))
                    rows.append([now, game, t or abbr, n, p, "roster"])
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(rows)
    print(f"Saved {len(rows)} inactive players to {OUT}.")
    if not rows:
        print("None found. That can be normal before teams post inactives (about 90 minutes before kickoff).")
        # Show one summary's structure so we can find where inactives live
        for ev in events[:1]:
            s = try_get(SUMMARY.format(eid=ev.get("id")), "summary (structure)")
            if s:
                print("STRUCTURE:", shape(s, 3)[:1500])


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("Unexpected error:", type(e).__name__, e)
        sys.exit(0)

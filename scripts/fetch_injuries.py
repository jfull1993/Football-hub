import csv
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries"
LATEST = "data/injuries_latest.csv"
CHANGES = "data/injury_changes.csv"
FIELDS = ["team", "player", "position", "status", "injury", "detail",
          "return_date", "report_date", "comment"]


def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "football-hub/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def pick(obj, *keys):
    for k in keys:
        obj = obj.get(k, {}) if isinstance(obj, dict) else {}
    return obj if isinstance(obj, str) else ""


def flatten(data):
    rows = []
    for team in data.get("injuries", []):
        for i in team.get("injuries", []):
            rows.append({
                "team": team.get("displayName", ""),
                "player": pick(i, "athlete", "displayName"),
                "position": pick(i, "athlete", "position", "abbreviation"),
                "status": i.get("status", ""),
                "injury": pick(i, "details", "type"),
                "detail": pick(i, "details", "detail"),
                "return_date": pick(i, "details", "returnDate"),
                "report_date": i.get("date", ""),
                "comment": i.get("shortComment", ""),
            })
    return rows


def load_previous():
    if not os.path.exists(LATEST):
        return {}
    with open(LATEST, newline="", encoding="utf-8") as f:
        return {(r["team"], r["player"]): r for r in csv.DictReader(f)}


def main():
    rows = flatten(fetch())
    if not rows:
        print("No injury rows returned; leaving existing data untouched.")
        sys.exit(1)
    os.makedirs("data", exist_ok=True)
    prev = load_previous()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    current = {(r["team"], r["player"]): r for r in rows}
    changes = []
    for key, r in current.items():
        old = prev.get(key, {}).get("status")
        if old != r["status"]:
            changes.append([now, r["team"], r["player"], r["position"],
                            old or "NEW", r["status"], r["detail"], r["comment"]])
    if prev:
        for key, r in prev.items():
            if key not in current:
                changes.append([now, r["team"], r["player"], r["position"],
                                r["status"], "REMOVED", "", ""])
    with open(LATEST, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    new_file = not os.path.exists(CHANGES)
    with open(CHANGES, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["detected_at", "team", "player", "position",
                        "old_status", "new_status", "detail", "comment"])
        # On the very first run, skip logging every player as a change.
        if prev:
            w.writerows(changes)
    print(f"{len(rows)} injury rows saved, {len(changes) if prev else 0} changes logged.")


if __name__ == "__main__":
    main()

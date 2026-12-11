"""Saves a snapshot of every model line and sportsbook line, so they can be scored against real results later.
Appends to data/pick_history.csv (one row per player, stat and game; re-running the same day replaces that day's rows)."""
import csv
import os
import sys
from datetime import datetime, timezone

PROPS = "data/props.csv"
PROPS_B = "data/props_b.csv"
OUT = "data/pick_history.csv"
FIELDS = ["saved_on", "game_id", "gameday", "gsis_id", "name", "pos", "team", "opp", "stat",
          "a_line", "a_mean", "a_p_over", "b_line", "b_mean", "b_p_over", "book_line"]


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    props = read(PROPS)
    if not props:
        print("data/props.csv is missing or empty; nothing to save.")
        sys.exit(0)
    pb = {(r["gsis_id"], r["stat"]): r for r in read(PROPS_B)}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new = []
    for p in props:
        b = pb.get((p["gsis_id"], p["stat"]), {})
        new.append({"saved_on": today, "game_id": p["game_id"], "gameday": p["gameday"], "gsis_id": p["gsis_id"],
                    "name": p["name"], "pos": p["pos"], "team": p["team"], "opp": p["opp"], "stat": p["stat"],
                    "a_line": p.get("line", ""), "a_mean": p.get("mean", ""), "a_p_over": p.get("p_over", ""),
                    "b_line": b.get("b_line", ""), "b_mean": b.get("b_mean", ""), "b_p_over": b.get("b_p_over", ""),
                    "book_line": b.get("book_line", "")})
    old = [r for r in read(OUT) if r.get("saved_on") != today]
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in FIELDS} for r in old])
        w.writerows(new)
    print(f"Saved {len(new)} rows for {today}. History now holds {len(old) + len(new)} rows.")


if __name__ == "__main__":
    main()

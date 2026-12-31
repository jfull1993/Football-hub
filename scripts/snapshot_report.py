"""Saves a weekly snapshot of every team's defense grades so the report card can show week-over-week change.

Reads data/dash_games.csv (to find the latest week with final scores) and the pass defense, pass rush and run defense team files.
Writes data/report_history.csv with one row per team, unit and week: season, week, team, unit, grade. The unit is pass, rush, run or index
(the average of the three). Running it again in the same week replaces that week's rows, so it is safe to run more than once.
Nothing here touches any other file."""
import csv
import os

DATA = "data"
UNITS = [("pass", "grades_def_seasons.csv", "grade"), ("rush", "grades_rush_seasons.csv", "rush_grade"), ("run", "grades_rundef_seasons.csv", "run_grade")]
OUT = os.path.join(DATA, "report_history.csv")
FIELDS = ["season", "week", "team", "unit", "grade"]


def read(name):
    path = os.path.join(DATA, name)
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(v):
    try:
        return float(v) if v not in ("", None) else None
    except ValueError:
        return None


def latest_week():
    best = None
    for g in read("dash_games.csv"):
        if g.get("game_type", "REG") not in ("REG", "") or num(g.get("home_score")) is None or num(g.get("away_score")) is None:
            continue
        key = (int(float(g["season"])), int(float(g["week"])))
        if best is None or key > best:
            best = key
    return best


def main():
    cur = latest_week()
    if not cur:
        print("No finished games found in data/dash_games.csv; nothing saved.")
        return
    season, week = cur
    grades = {}
    for unit, fname, col in UNITS:
        for r in read(fname):
            if num(r.get("season")) != season or not r.get("team"):
                continue
            g = num(r.get(col))
            if g is not None:
                grades.setdefault(r["team"], {})[unit] = g
    new = []
    for team in sorted(grades):
        u = grades[team]
        for unit in ("pass", "rush", "run"):
            if unit in u:
                new.append({"season": season, "week": week, "team": team, "unit": unit, "grade": round(u[unit], 2)})
        if all(k in u for k in ("pass", "rush", "run")):
            new.append({"season": season, "week": week, "team": team, "unit": "index", "grade": round(sum(u[k] for k in ("pass", "rush", "run")) / 3, 2)})
    old = [r for r in read("report_history.csv") if not (num(r.get("season")) == season and num(r.get("week")) == week)]
    os.makedirs(DATA, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(old)
        w.writerows(new)
    print("Saved %d rows for season %d week %d (%d teams). File now holds %d rows." % (len(new), season, week, len(grades), len(old) + len(new)))


if __name__ == "__main__":
    main()

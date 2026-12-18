"""Scores the saved picks (data/pick_history.csv) against what really happened, and writes a bias report.

Writes:
  data/graded_picks.csv  one row per player, stat and game that has been played (kept and added to every run)
  data/bias_report.csv   per stat and per source: how often the source said Over, how often Over really hit,
                         and a score (Brier, lower is better) next to the sportsbook's score on the same props

Sources: Model A (at its own line), Model B and Model B+ (at the sportsbook's line), and the Sportsbook itself
(its price with the margin removed). A prop where the player did not play, or landed exactly on the line, is skipped.
Playoff games are not included because the stat files used here cover the regular season only."""
import csv
import os
import sys
from datetime import datetime, timezone

from fetch_splits import current_season, load_games, load_stats
from fetch_props import build_logs

HISTORY = "data/pick_history.csv"
GRADED = "data/graded_picks.csv"
REPORT = "data/bias_report.csv"
LINE_STATS = ["pass_yds", "completions", "pass_tds", "rush_yds", "carries", "receptions", "rec_yds"]
ALL_STATS = LINE_STATS + ["anytime_td"]
GRADED_FIELDS = ["gameday", "game_id", "gsis_id", "name", "pos", "team", "stat", "saved_on", "actual",
                 "a_line", "a_p", "a_over", "b_line", "b_p", "b_over", "book_line", "bk_over",
                 "b_book_p", "bp_book_p", "book_p"]
REPORT_FIELDS = ["stat", "source", "n", "avg_pred_over", "actual_over", "gap", "brier", "book_brier_same_props",
                 "pick_hit_rate", "first_gameday", "last_gameday", "updated"]
SOURCES = [("Model A", "a_p", "a_over"), ("Model B", "b_book_p", "bk_over"),
           ("Model B+", "bp_book_p", "bk_over"), ("Sportsbook", "book_p", "bk_over")]


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(v):
    try:
        return float(v) if v not in ("", None) else None
    except (TypeError, ValueError):
        return None


def actuals_from_logs(logs, games):
    """(player id, game day) -> {stat: value} for every game a player played."""
    out = {}
    for pid, gl in logs.items():
        for g in gl:
            game = games.get((str(g["season"]), str(g["week"]), g["team"])) or {}
            day = game.get("gameday") or ""
            if not day:
                continue
            out[(pid, day)] = {"pass_yds": g["pass_yds"], "completions": g["completions"], "pass_tds": g["pass_tds"],
                               "rush_yds": g["rush_yds"], "carries": g["carries"], "receptions": g["receptions"],
                               "rec_yds": g["rec_yds"], "anytime_td": 1.0 if g["tds"] > 0 else 0.0}
    return out


def outcome(actual, line):
    """1 if the Over hit, 0 if the Under hit, None if there is no line or it landed exactly on the line."""
    if actual is None or line is None or actual == line:
        return None
    return 1.0 if actual > line else 0.0


def latest_snapshots(history):
    """One row per (game, player, stat): the last snapshot saved on or before the game day."""
    best = {}
    for r in history:
        if (r.get("saved_on") or "") > (r.get("gameday") or "9"):
            continue
        k = (r.get("game_id"), r.get("gsis_id"), r.get("stat"))
        if k not in best or (r.get("saved_on") or "") >= (best[k].get("saved_on") or ""):
            best[k] = r
    return list(best.values())


def grade(history, actuals, today):
    rows = []
    for r in latest_snapshots(history):
        day = r.get("gameday") or ""
        if not day or day >= today:
            continue
        act = actuals.get((r.get("gsis_id"), day))
        if act is None:
            continue
        stat = r.get("stat")
        a = act.get(stat)
        if a is None:
            continue
        td = stat == "anytime_td"
        a_line, b_line, bk_line = num(r.get("a_line")), num(r.get("b_line")), num(r.get("book_line"))
        row = {"gameday": day, "game_id": r.get("game_id"), "gsis_id": r.get("gsis_id"), "name": r.get("name"),
               "pos": r.get("pos"), "team": r.get("team"), "stat": stat, "saved_on": r.get("saved_on"), "actual": a,
               "a_line": r.get("a_line", ""), "a_p": r.get("a_p_over", ""), "b_line": r.get("b_line", ""),
               "b_p": r.get("b_p_over", ""), "book_line": r.get("book_line", ""),
               "b_book_p": r.get("b_p_over", "") if td else r.get("b_p_at_book", ""),
               "bp_book_p": "" if td else r.get("bp_p_at_book", ""), "book_p": r.get("book_p_over", "")}
        row["a_over"] = a if td else outcome(a, a_line)
        row["b_over"] = a if td else outcome(a, b_line)
        row["bk_over"] = a if td else outcome(a, bk_line)
        for k in ("a_over", "b_over", "bk_over"):
            if row[k] is None:
                row[k] = ""
        rows.append(row)
    return rows


def report(graded, updated):
    out = []
    for stat in ["ALL lines"] + ALL_STATS:
        pool = [r for r in graded if (r["stat"] in LINE_STATS if stat == "ALL lines" else r["stat"] == stat)]
        for name, pcol, ocol in SOURCES:
            rows = [r for r in pool if num(r.get(pcol)) is not None and num(r.get(ocol)) is not None]
            if name in ("Model B", "Model B+"):
                # judge the models on exactly the props the sportsbook also priced, so the comparison is fair
                rows = [r for r in rows if num(r.get("book_p")) is not None and num(r.get("bk_over")) is not None]
            if not rows:
                continue
            ps = [num(r[pcol]) for r in rows]
            os_ = [num(r[ocol]) for r in rows]
            n = len(rows)
            brier = sum((p - o) ** 2 for p, o in zip(ps, os_)) / n
            bb = ""
            if name in ("Model B", "Model B+"):
                bb = round(sum((num(r["book_p"]) - num(r["bk_over"])) ** 2 for r in rows) / n, 4)
            elif name == "Sportsbook":
                bb = round(brier, 4)
            hit = sum(1 for p, o in zip(ps, os_) if (p >= 0.5) == (o >= 0.5)) / n
            days = sorted(r["gameday"] for r in rows)
            out.append({"stat": stat, "source": name, "n": n, "avg_pred_over": round(sum(ps) / n, 4),
                        "actual_over": round(sum(os_) / n, 4), "gap": round(sum(ps) / n - sum(os_) / n, 4),
                        "brier": round(brier, 4), "book_brier_same_props": bb, "pick_hit_rate": round(hit, 4),
                        "first_gameday": days[0], "last_gameday": days[-1], "updated": updated})
    return out


def write(path, fields, rows):
    os.makedirs("data", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in fields} for r in rows])


def main():
    history = read(HISTORY)
    if not history:
        print("data/pick_history.csv is empty or missing; nothing to score yet.")
        return
    this_season = current_season()
    games = load_games()
    stats = {}
    for season in (this_season, this_season - 1):
        rows = load_stats(season)
        if rows:
            stats[season] = rows
    if not stats:
        print("No player stats could be loaded; leaving the report untouched.")
        sys.exit(1)
    logs, _ = build_logs(games, stats, [])
    actuals = actuals_from_logs(logs, games)
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    new = grade(history, actuals, today)
    old = {(r["game_id"], r["gsis_id"], r["stat"]): r for r in read(GRADED)}
    for r in new:
        old[(r["game_id"], r["gsis_id"], r["stat"])] = r
    graded = sorted(old.values(), key=lambda r: (r["gameday"], r["name"], r["stat"]))
    write(GRADED, GRADED_FIELDS, graded)
    rep = report(graded, now.strftime("%Y-%m-%d %H:%M UTC"))
    write(REPORT, REPORT_FIELDS, rep)
    print(f"Scored {len(new)} props this run; {len(graded)} scored in total.")
    allrows = [r for r in rep if r["stat"] == "ALL lines"]
    for r in allrows:
        print(f"  {r['source']}: said Over {float(r['avg_pred_over']) * 100:.1f}% of the time, "
              f"Over hit {float(r['actual_over']) * 100:.1f}% (n={r['n']}, score {r['brier']})")


if __name__ == "__main__":
    main()

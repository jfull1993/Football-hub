"""Do running backs do better (or does the book miss it) when a backup quarterback is playing?

A team-game is flagged "backup QB" when the quarterback who threw the most passes in that game is not the quarterback who led
the team in games led that season. Part 1 needs no sportsbook lines: it compares each running back's result with his own
average of his previous 8 games. Part 2 uses the real lines in data/backtest_vs_book.csv: how often the Over hit and what the
book and our models expected.

Needs the same packages as the other scripts (none extra). Uses no Odds API credits.
Writes data/backup_qb_games.csv (the flagged games, so they can be checked) and data/backup_qb_analysis.csv."""
import csv
import os
import sys
from collections import defaultdict

import fetch_model_b as fb
from fetch_coordinators import load_stints

GAMES_OUT = "data/backup_qb_games.csv"
OUT = "data/backup_qb_analysis.csv"
LINES = "data/backtest_vs_book.csv"
MIN_QB_ATT = 10          # a game only gets a QB flag if somebody threw at least this many passes
PRIOR = 8                # games used for a player's own average
MIN_PRIOR = 4
RB_MIN_CARRIES = 6.0     # average carries in prior games for a back to count as a real running back
STATS = ["rush_yds", "carries", "receptions", "rec_yds"]


def qb_flags(logs, info):
    """{(season, week, team): (flag, qb name)} and {(season, team): starter name}."""
    led = defaultdict(lambda: defaultdict(int))
    att = defaultdict(float)
    best = {}
    for pid, gl in logs.items():
        if info[pid]["pos"] != "QB":
            continue
        for g in gl:
            a = g["attempts"]
            att[(g["season"], g["team"], pid)] += a
            k = (g["season"], g["week"], g["team"])
            if a > best.get(k, (None, 0.0))[1]:
                best[k] = (pid, a)
    for (s, w, t), (pid, a) in best.items():
        if a >= MIN_QB_ATT:
            led[(s, t)][pid] += 1
    starter = {}
    for (s, t), d in led.items():
        starter[(s, t)] = sorted(d, key=lambda p: (-d[p], -att[(s, t, p)]))[0]
    flags = {}
    for (s, w, t), (pid, a) in best.items():
        if a >= MIN_QB_ATT and (s, t) in starter:
            flags[(s, w, t)] = (pid != starter[(s, t)], info[pid]["name"], info[starter[(s, t)]]["name"])
    return flags


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def se(xs):
    n = len(xs)
    if n < 2:
        return 0.0
    m = mean(xs)
    return (sum((x - m) ** 2 for x in xs) / (n - 1) / n) ** 0.5


def fnum(x, d=3):
    return "" if x is None else round(x, d)


def part1(logs, info, flags, out):
    print("PART 1: running backs against their own recent average (no sportsbook lines needed)")
    print("  'diff' = result minus the average of his previous 8 games; positive means he did better than usual")
    groups = defaultdict(lambda: defaultdict(list))
    for pid, gl in logs.items():
        if info[pid]["pos"] != "RB":
            continue
        for i, g in enumerate(gl):
            prior = gl[max(0, i - PRIOR):i]
            if len(prior) < MIN_PRIOR or mean([p["carries"] for p in prior]) < RB_MIN_CARRIES:
                continue
            fl = flags.get((g["season"], g["week"], g["team"]))
            if not fl:
                continue
            for stat in STATS:
                base = mean([p[stat] for p in prior])
                for key in (("ALL", stat, fl[0]), (str(g["season"]), stat, fl[0])):
                    groups[key]["diff"].append(g[stat] - base)
                    groups[key]["base"].append(base)
    for stat in STATS:
        print(f"  {stat}")
        for season in ["ALL"] + sorted({k[0] for k in groups if k[0] != "ALL"}):
            row = {}
            for flag in (False, True):
                d = groups.get((season, stat, flag))
                if not d:
                    continue
                row[flag] = d
                out.append({"section": "part1", "stat": stat, "group": season, "backup_qb": "yes" if flag else "no",
                            "n": len(d["diff"]), "avg_baseline": fnum(mean(d["base"]), 2), "avg_diff": fnum(mean(d["diff"]), 2),
                            "diff_luck": fnum(se(d["diff"]), 2)})
            if len(row) == 2:
                a, b = row[False], row[True]
                print(f"    {season:5s} starter QB: n={len(a['diff']):5d} avg diff {mean(a['diff']):+.2f} (+/-{se(a['diff']):.2f})"
                      f"   backup QB: n={len(b['diff']):4d} avg diff {mean(b['diff']):+.2f} (+/-{se(b['diff']):.2f})"
                      f"   usual {mean(b['base']):.1f}")


def profit(price, win):
    try:
        p = float(price)
    except (TypeError, ValueError):
        return None
    if abs(p) < 100:
        return None
    if not win:
        return -1.0
    return p / 100 if p > 0 else 100 / -p


def part2(flags, out):
    print("\nPART 2: against the real sportsbook lines")
    if not os.path.exists(LINES):
        print("  data/backtest_vs_book.csv is missing; run 'Test models against real sportsbook lines' first.")
        return
    rows = []
    with open(LINES, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                key = (int(r["season"]), int(r["week"]), r["team"])
                line, actual, bp = float(r["line"]), float(r["actual"]), float(r["book_p_over"])
            except (ValueError, KeyError, TypeError):
                continue
            fl = flags.get(key)
            if fl is None:
                continue
            r["_f"], r["_line"], r["_act"], r["_bp"] = fl[0], line, actual, bp
            rows.append(r)
    print("  'book expected' = the book's own chance of the Over; 'Over hit' = how often it really went Over")
    print("  'Over profit' = profit per 1 unit from blindly betting every Over at the real price")
    for label, pos in (("Running backs", {"RB"}), ("Receivers and tight ends (comparison)", {"WR", "TE"})):
        print(f"  {label}")
        for stat in ("rush_yds", "receptions", "rec_yds"):
            if pos != {"RB"} and stat == "rush_yds":
                continue
            for season in ("ALL", "2024", "2025"):
                cells = {}
                for flag in (False, True):
                    sel = [r for r in rows if r["stat"] == stat and r["pos"] in pos and r["_f"] == flag
                           and (season == "ALL" or r["season"] == season) and r["_act"] != r["_line"]]
                    if not sel:
                        continue
                    n = len(sel)
                    over = [1.0 if r["_act"] > r["_line"] else 0.0 for r in sel]
                    bk = mean([r["_bp"] for r in sel])
                    prof = [p for p in (profit(r["over_price"], o == 1.0) for r, o in zip(sel, over)) if p is not None]
                    miss = mean([r["_act"] - r["_line"] for r in sel])
                    cell = {"n": n, "over": mean(over), "bk": bk, "z": (mean(over) - bk) / max((bk * (1 - bk) / n) ** 0.5, 1e-9),
                            "roi": mean(prof) if prof else None, "roi_se": se(prof), "miss": miss}
                    for k in ("b", "bp", "f"):
                        vals = [float(r[k + "_p_over"]) for r in sel if r.get(k + "_p_over") not in (None, "")]
                        cell["m_" + k] = mean(vals) if vals else None
                    cells[flag] = cell
                    out.append({"section": "part2", "stat": stat, "group": f"{label.split(' (')[0]} {season}",
                                "backup_qb": "yes" if flag else "no", "n": n, "over_hit": fnum(cell["over"], 4),
                                "book_expected": fnum(bk, 4), "over_roi": fnum(cell["roi"], 4), "over_roi_luck": fnum(cell["roi_se"], 4),
                                "avg_miss_vs_line": fnum(miss, 2), "model_b_p": fnum(cell["m_b"], 4),
                                "model_bp_p": fnum(cell["m_bp"], 4), "model_f_p": fnum(cell["m_f"], 4)})
                for flag, c in sorted(cells.items()):
                    roi = "n/a" if c["roi"] is None else f"{c['roi']:+.3f} (+/-{c['roi_se']:.3f})"
                    mb = "" if c["m_bp"] is None else f" | model B+ expected {c['m_bp']:.3f}"
                    print(f"    {stat:10s} {season:4s} {'BACKUP QB ' if flag else 'starter QB'} n={c['n']:5d} Over hit {c['over']:.3f}"
                          f" vs book expected {c['bk']:.3f} (z={c['z']:+.1f}) | avg result minus line {c['miss']:+.2f}"
                          f" | Over profit {roi}{mb}")


def main():
    this_season = fb.current_season()
    games = fb.load_games()
    stats = {}
    for season in range(this_season - fb.YEARS_BACK, this_season + 1):
        r = fb.load_stats(season)
        if r:
            stats[season] = r
    if not stats:
        print("No player stats could be loaded; nothing saved.")
        sys.exit(1)
    stints = load_stints() if os.path.exists("data/coordinators.csv") else []
    logs, info = fb.build_logs(games, stats, stints)
    flags = qb_flags(logs, info)
    n_backup = sum(1 for v in flags.values() if v[0])
    print(f"{len(flags)} team-games have a clear quarterback; {n_backup} of them were played by someone other than the team's main QB.")
    os.makedirs("data", exist_ok=True)
    with open(GAMES_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["season", "week", "team", "backup_qb_game", "qb_who_played", "main_qb_of_season"])
        for (s, wk, t), (flag, who, main_qb) in sorted(flags.items()):
            w.writerow([s, wk, t, "yes" if flag else "no", who, main_qb])
    print("Backup-QB games by season: " + ", ".join(
        f"{s}: {sum(1 for k, v in flags.items() if k[0] == s and v[0])}" for s in sorted({k[0] for k in flags})))
    print("Teams with the most backup-QB games this past season (check these look right):")
    last = max(k[0] for k in flags)
    by_team = defaultdict(list)
    for (s, wk, t), v in sorted(flags.items()):
        if s == last and v[0]:
            by_team[t].append((wk, v[1]))
    for t, lst in sorted(by_team.items(), key=lambda x: -len(x[1]))[:12]:
        print(f"  {t}: {len(lst)} games, QBs: {', '.join(sorted({q for _, q in lst}))}; weeks {', '.join(str(w) for w, _ in lst)}")
    out = []
    part1(logs, info, flags, out)
    part2(flags, out)
    cols = ["section", "stat", "group", "backup_qb", "n", "avg_baseline", "avg_diff", "diff_luck", "over_hit", "book_expected",
            "over_roi", "over_roi_luck", "avg_miss_vs_line", "model_b_p", "model_bp_p", "model_f_p"]
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(out)
    print(f"\nSaved {len(out)} rows to {OUT} and the flagged games to {GAMES_OUT}.")


if __name__ == "__main__":
    main()

"""Backup quarterbacks, backup running backs and team totals.

A team-game is flagged "backup QB" when the quarterback who threw the most passes in it is not the quarterback who threw the
most passes in the team's first three games of that season (the team's opening-day starter).

Part 1  running backs against their own average of the previous 8 games (no sportsbook lines needed)
Part 2  running backs against the real lines: 2024 and 2025 from data/backtest_vs_book.csv, this year from data/graded_picks.csv
Part 3  team totals: how much the team runs and passes with a backup QB, and what happens to the carries when the lead back is out
Part 4  the backup running back's lines when the lead back is out

Uses no Odds API credits. Writes data/backup_qb_games.csv (flagged games, to check) and data/backup_qb_analysis.csv."""
import csv
import os
import sys
from collections import defaultdict

import fetch_model_b as fb
from fetch_coordinators import load_stints

GAMES_OUT = "data/backup_qb_games.csv"
OUT = "data/backup_qb_analysis.csv"
LINES = "data/backtest_vs_book.csv"
GRADED = "data/graded_picks.csv"
MIN_QB_ATT = 10          # a game only gets a QB flag if somebody threw at least this many passes
OPENER_GAMES = 3         # the starter is the QB with the most passes in the team's first this-many games
PRIOR = 8                # games used for a player's own average
MIN_PRIOR = 4
RB_MIN_CARRIES = 6.0     # average carries in prior games for a back to count as a real running back
RB1_MIN_CARRIES = 8.0    # the lead back must average at least this many carries
STATS = ["rush_yds", "carries", "receptions", "rec_yds"]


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


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def profit(price, win):
    p = num(price)
    if p is None or abs(p) < 100:
        return None
    if not win:
        return -1.0
    return p / 100 if p > 0 else 100 / -p


# ------------------------------------------------------------------ flags and team totals
def qb_flags(logs, info):
    att = defaultdict(lambda: defaultdict(float))        # (season, week, team) -> {qb: pass attempts}
    for pid, gl in logs.items():
        if info[pid]["pos"] != "QB":
            continue
        for g in gl:
            att[(g["season"], g["week"], g["team"])][pid] += g["attempts"]
    top = {}
    weeks = defaultdict(list)
    for k, d in att.items():
        pid, a = max(d.items(), key=lambda x: x[1])
        if a >= MIN_QB_ATT:
            top[k] = pid
            weeks[(k[0], k[2])].append(k[1])
    starter = {}
    for (s, t), wl in weeks.items():
        tot = defaultdict(float)
        for w in sorted(wl)[:OPENER_GAMES]:
            for pid, a in att[(s, w, t)].items():
                tot[pid] += a
        starter[(s, t)] = max(tot.items(), key=lambda x: x[1])[0]
    return {k: (pid != starter[(k[0], k[2])], info[pid]["name"], info[starter[(k[0], k[2])]]["name"]) for k, pid in top.items()}


def team_games(logs):
    tg = defaultdict(lambda: {"car": 0.0, "att": 0.0, "ryd": 0.0, "pids": set()})
    pc = {}
    for pid, gl in logs.items():
        for g in gl:
            t = tg[(g["season"], g["week"], g["team"])]
            t["car"] += g["carries"]
            t["att"] += g["attempts"]
            t["ryd"] += g["rush_yds"]
            t["pids"].add(pid)
            pc[(g["season"], g["week"], g["team"], pid)] = g
    return tg, pc


# ------------------------------------------------------------------ part 1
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


# ------------------------------------------------------------------ lines (parts 2 and 4)
def load_line_rows(games, this_season):
    """Real lines for 2024 and 2025, plus this year's live lines from the graded picks."""
    rows = []
    if os.path.exists(LINES):
        with open(LINES, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                line, act, bp = num(r.get("line")), num(r.get("actual")), num(r.get("book_p_over"))
                if line is None or act is None or bp is None or act == line:
                    continue
                try:
                    key = (int(r["season"]), int(r["week"]), r["team"])
                except (ValueError, KeyError):
                    continue
                rows.append({"key": key, "season": r["season"], "name": r["player"], "pid": None, "stat": r["stat"], "pos": r["pos"],
                             "line": line, "act": act, "over": 1.0 if act > line else 0.0, "bp": bp,
                             "op": r.get("over_price"), "up": r.get("under_price"), "assumed": False,
                             "m": {k: num(r.get(k + "_p_over")) for k in ("b", "bp", "f")}})
    else:
        print("  (data/backtest_vs_book.csv is missing; run 'Test models against real sportsbook lines' for 2024 and 2025)")
    if os.path.exists(GRADED):
        where = {}
        for (s, w, t), g in games.items():
            where[(t, g.get("gameday"))] = (int(s), int(w))
        with open(GRADED, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                loc = where.get((r.get("team"), r.get("gameday")))
                over, line, bp = num(r.get("bk_over")), num(r.get("book_line")), num(r.get("book_p"))
                if not loc or loc[0] != this_season or over is None or line is None or bp is None or r.get("stat") not in STATS:
                    continue
                rows.append({"key": (loc[0], loc[1], r["team"]), "season": f"{this_season} live", "name": r.get("name"),
                             "pid": r.get("gsis_id"), "stat": r["stat"], "pos": r.get("pos"), "line": line,
                             "act": num(r.get("actual")), "over": over, "bp": bp, "op": "-110", "up": "-110", "assumed": True,
                             "m": {"b": num(r.get("b_book_p")), "bp": num(r.get("bp_book_p")), "f": num(r.get("f_book_p"))}})
    else:
        print("  (data/graded_picks.csv is missing, so this year's live lines are not included)")
    return rows


def cell(sel):
    n = len(sel)
    over = [r["over"] for r in sel]
    bk = mean([r["bp"] for r in sel])
    po = [p for p in (profit(r["op"], r["over"] == 1.0) for r in sel) if p is not None]
    pu = [p for p in (profit(r["up"], r["over"] == 0.0) for r in sel) if p is not None]
    miss = [r["act"] - r["line"] for r in sel if r["act"] is not None]
    c = {"n": n, "over": mean(over), "bk": bk, "z": (mean(over) - bk) / max((bk * (1 - bk) / n) ** 0.5, 1e-9),
         "ro": mean(po) if po else None, "ru": mean(pu) if pu else None, "ru_se": se(pu), "miss": mean(miss) if miss else None,
         "assumed": any(r["assumed"] for r in sel)}
    for k in ("b", "bp", "f"):
        vals = [r["m"][k] for r in sel if r["m"].get(k) is not None]
        c["m_" + k] = mean(vals) if vals else None
    return c


def show(label, stat, season, c):
    under = 1 - c["over"]
    pu = "n/a" if c["ru"] is None else f"{c['ru']:+.3f} (+/-{c['ru_se']:.3f}){' at an assumed -110' if c['assumed'] else ''}"
    miss = "n/a" if c["miss"] is None else f"{c['miss']:+.2f}"
    mb = "" if c["m_bp"] is None else f" | model B+ expected Over {c['m_bp']:.3f}"
    print(f"    {stat:10s} {season:9s} {label:11s} n={c['n']:5d} Over hit {c['over']:.3f} (Under {under:.3f}) vs book expected {c['bk']:.3f}"
          f" (z={c['z']:+.1f}) | result minus line {miss} | Under profit {pu}{mb}")


def add_out(out, section, stat, group, flag, c):
    out.append({"section": section, "stat": stat, "group": group, "backup_qb": flag, "n": c["n"], "over_hit": fnum(c["over"], 4),
                "book_expected": fnum(c["bk"], 4), "over_roi": fnum(c["ro"], 4), "under_roi": fnum(c["ru"], 4),
                "under_roi_luck": fnum(c["ru_se"], 4), "avg_miss_vs_line": fnum(c["miss"], 2), "model_b_p": fnum(c["m_b"], 4),
                "model_bp_p": fnum(c["m_bp"], 4), "model_f_p": fnum(c["m_f"], 4)})


def part2(lines, flags, out, seasons):
    print("\nPART 2: against the sportsbook lines (2024 and 2025 real lines; this year from your graded picks)")
    print("  'book expected' = the book's own chance of the Over. 'Under profit' = profit per 1 unit from betting every Under.")
    for label, pos in (("Running backs", {"RB"}), ("Receivers and tight ends (comparison)", {"WR", "TE"})):
        print(f"  {label}")
        for stat in ("rush_yds", "receptions", "rec_yds"):
            if pos != {"RB"} and stat == "rush_yds":
                continue
            for season in seasons:
                for flag in (False, True):
                    sel = [r for r in lines if r["stat"] == stat and r["pos"] in pos and flags.get(r["key"], (None,))[0] is flag
                           and (season == "ALL 2024-25" and not r["assumed"] or r["season"] == season)]
                    if not sel:
                        continue
                    c = cell(sel)
                    show("BACKUP QB" if flag else "starter QB", stat, season, c)
                    add_out(out, "part2", stat, f"{label.split(' (')[0]} {season}", "yes" if flag else "no", c)


# ------------------------------------------------------------------ part 3
def part3a(flags, tg, out):
    print("\nPART 3: team totals")
    print("  3a) The team's own numbers in backup-QB games minus its numbers in its other games the same season")
    print("      (each team-season counts once; positive means more in backup-QB games)")
    by = defaultdict(lambda: {True: [], False: []})
    for k, (flag, _, _) in flags.items():
        t = tg.get(k)
        if t:
            by[(k[0], k[2])][flag].append(t)
    for season in ["ALL"] + sorted({str(s) for s, _ in by}):
        diffs = defaultdict(list)
        for (s, t), d in by.items():
            if (season != "ALL" and str(s) != season) or len(d[True]) < 2 or len(d[False]) < 2:
                continue
            for name, fn in (("carries", lambda x: x["car"]), ("pass attempts", lambda x: x["att"]), ("rushing yards", lambda x: x["ryd"]),
                             ("run share of plays", lambda x: x["car"] / max(x["car"] + x["att"], 1.0))):
                diffs[name].append(mean([fn(x) for x in d[True]]) - mean([fn(x) for x in d[False]]))
        if not diffs["carries"]:
            continue
        txt = "; ".join(f"{k} {mean(v):+.2f} (+/-{se(v):.2f})" for k, v in diffs.items())
        print(f"    {season:5s} {len(diffs['carries'])} team-seasons: {txt}")
        for k, v in diffs.items():
            out.append({"section": "part3a", "stat": k, "group": season, "n": len(v), "avg_diff": fnum(mean(v), 3), "diff_luck": fnum(se(v), 3)})


def lead_back_out(logs, info, tg, pc):
    """List of dicts, one per team-game where the team's lead back (by recent carries) did not play."""
    keys = defaultdict(list)
    for (s, w, t) in tg:
        keys[t].append((s, w))
    for t in keys:
        keys[t].sort()
    res = []
    for t, ks in keys.items():
        for j, k in enumerate(ks):
            prev = ks[max(0, j - PRIOR):j]
            if len(prev) < MIN_PRIOR:
                continue
            usual = defaultdict(list)
            for pk in prev:
                for pid in tg[(pk[0], pk[1], t)]["pids"]:
                    if info[pid]["pos"] == "RB":
                        usual[pid].append(pc[(pk[0], pk[1], t, pid)])
            cand = {pid: gs for pid, gs in usual.items() if len(gs) >= 3}
            if not cand:
                continue
            rb1 = max(cand, key=lambda p: mean([g["carries"] for g in cand[p]]))
            rb1_usual = mean([g["carries"] for g in cand[rb1]])
            now = tg[(k[0], k[1], t)]
            if rb1_usual < RB1_MIN_CARRIES or rb1 in now["pids"]:
                continue
            others = [(pc[(k[0], k[1], t, p)]["carries"], p) for p in now["pids"] if info[p]["pos"] == "RB"]
            # the replacement is picked by his role BEFORE the game (most carries over the team's previous games among the
            # backs who played), never by how many carries he got that day, which would flatter him
            ready = [(mean([x["carries"] for x in usual[p]]), p) for c, p in others if p != rb1 and len(usual.get(p, [])) >= 2]
            if not ready:
                continue
            repl = max(ready)[1]
            ug = usual[repl]
            g = pc[(k[0], k[1], t, repl)]
            prior_team_car = mean([tg[(pk[0], pk[1], t)]["car"] for pk in prev])
            res.append({"key": (k[0], k[1], t), "rb1": rb1, "repl": repl, "rb1_usual": rb1_usual,
                        "repl_usual": mean([x["carries"] for x in ug]), "repl_car": g["carries"],
                        "repl_usual_yds": mean([x["rush_yds"] for x in ug]), "repl_yds": g["rush_yds"],
                        "team_car": now["car"], "team_prior_car": prior_team_car,
                        "others_car": sum(c for c, p in others) })
    return res


def part3b(outs, out):
    print("\n  3b) Games where the team's lead back did not play (lead back = most carries over the team's previous 8 games)")
    print("      The replacement is the back who played with the most carries over the team's previous 8 games (picked before the game).")
    print("      'Usual' = his own average before the game.")
    for season in ["ALL"] + sorted({str(r["key"][0]) for r in outs}):
        rs = [r for r in outs if season == "ALL" or str(r["key"][0]) == season]
        if len(rs) < 3:
            continue
        inh = [(r["repl_car"] - r["repl_usual"]) / r["rb1_usual"] for r in rs]
        print(f"    {season:5s} n={len(rs):3d} lead back usually {mean([r['rb1_usual'] for r in rs]):.1f} carries | replacement usually "
              f"{mean([r['repl_usual'] for r in rs]):.1f}, that day {mean([r['repl_car'] for r in rs]):.1f} carries"
              f" | his yards usually {mean([r['repl_usual_yds'] for r in rs]):.1f}, that day {mean([r['repl_yds'] for r in rs]):.1f}"
              f" | team carries {mean([r['team_car'] for r in rs]):.1f} vs {mean([r['team_prior_car'] for r in rs]):.1f} before"
              f" | replacement took {mean(inh):.2f} (+/-{se(inh):.2f}) of the lead back's usual carries")
        out.append({"section": "part3b", "stat": "replacement back", "group": season, "n": len(rs),
                    "avg_baseline": fnum(mean([r["repl_usual"] for r in rs]), 2), "avg_diff": fnum(mean([r["repl_car"] - r["repl_usual"] for r in rs]), 2),
                    "diff_luck": fnum(se([r["repl_car"] - r["repl_usual"] for r in rs]), 2), "book_expected": fnum(mean(inh), 3)})


def part4(lines, outs, out, seasons):
    print("\nPART 4: the replacement back's lines when the lead back is out (rushing yards)")
    by_name = {(r["key"], r["repl"]): r for r in outs}
    repl_keys = {r["key"]: r["repl"] for r in outs}
    for season in seasons:
        base = [r for r in lines if r["stat"] == "rush_yds" and r["pos"] == "RB"
                and (season == "ALL 2024-25" and not r["assumed"] or r["season"] == season)]
        yes, no = [], []
        for r in base:
            hit = r["pid"] is not None and repl_keys.get(r["key"]) == r["pid"]
            if not hit and r["pid"] is None:
                hit = r["key"] in repl_keys and r["name"] == NAMES.get(repl_keys[r["key"]])
            (yes if hit else no).append(r)
        for label, sel in (("REPLACEMENT", yes), ("other backs", no)):
            if sel:
                c = cell(sel)
                show(label, "rush_yds", season, c)
                add_out(out, "part4", "rush_yds", f"replacement when lead back out {season}", "replacement" if sel is yes else "other", c)


NAMES = {}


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
    NAMES.update({pid: v["name"] for pid, v in info.items()})
    flags = qb_flags(logs, info)
    n_backup = sum(1 for v in flags.values() if v[0])
    print(f"{len(flags)} team-games have a clear quarterback; {n_backup} of them were played by someone other than the team's opening-day starter.")
    os.makedirs("data", exist_ok=True)
    with open(GAMES_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["season", "week", "team", "backup_qb_game", "qb_who_played", "opening_day_starter"])
        for (s, wk, t), (flag, who, main_qb) in sorted(flags.items()):
            w.writerow([s, wk, t, "yes" if flag else "no", who, main_qb])
    print("Backup-QB games by season: " + ", ".join(
        f"{s}: {sum(1 for k, v in flags.items() if k[0] == s and v[0])}" for s in sorted({k[0] for k in flags})))
    last = max(k[0] for k in flags)
    print(f"Teams with the most backup-QB games in {last} (check these look right):")
    by_team = defaultdict(list)
    for (s, wk, t), v in sorted(flags.items()):
        if s == last and v[0]:
            by_team[t].append((wk, v[1], v[2]))
    for t, lst in sorted(by_team.items(), key=lambda x: -len(x[1]))[:12]:
        print(f"  {t}: {len(lst)} games, {', '.join(sorted({q for _, q, _ in lst}))} instead of {lst[0][2]}; weeks {', '.join(str(w) for w, _, _ in lst)}")
    out = []
    part1(logs, info, flags, out)
    lines = load_line_rows(games, this_season)
    seasons = ["ALL 2024-25", "2024", "2025", f"{this_season} live"]
    part2(lines, flags, out, seasons)
    tg, pc = team_games(logs)
    part3a(flags, tg, out)
    outs = lead_back_out(logs, info, tg, pc)
    part3b(outs, out)
    part4(lines, outs, out, seasons)
    cols = ["section", "stat", "group", "backup_qb", "n", "avg_baseline", "avg_diff", "diff_luck", "over_hit", "book_expected",
            "over_roi", "under_roi", "under_roi_luck", "avg_miss_vs_line", "model_b_p", "model_bp_p", "model_f_p"]
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(out)
    print(f"\nSaved {len(out)} rows to {OUT} and the flagged games to {GAMES_OUT}.")


if __name__ == "__main__":
    main()

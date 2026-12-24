"""Replays the past against REAL sportsbook lines.

For every player-game that has a real line saved in data/book_history.csv, each model (trained only on games before
it, the same way as the normal backtest) is asked for its chance of the Over at that real line. The result is then
compared with what happened and with the sportsbook's own price.

Writes:
  data/backtest_vs_book.csv          one row per player-game-stat: real line and prices, what happened, each model's
                                     average and Over chance at that line
  data/backtest_vs_book_summary.csv  per stat and model: Brier score against the sportsbook's own, hit rate and profit
                                     for confident picks (60%+) and for picks that beat the book by 4 to 15 points
"""
import csv
import datetime
import os
import sys
import time
from collections import defaultdict

import fetch_model_b as fb
from fetch_coordinators import load_stints
from fetch_splits import norm_team

HIST = "data/book_history.csv"
OUT_ROWS = "data/backtest_vs_book.csv"
OUT_SUM = "data/backtest_vs_book_summary.csv"
BOOK_STATS = ["pass_yds", "rush_yds", "rec_yds", "receptions"]
CODE = {"Baseline": "base", "Model A": "a", "Model B": "b", "Model B+": "bp", "Model C": "c", "Model D": "d",
        "Model E": "e", "Model F": "f"}
MIN_BOOKS = 2          # skip lines posted by fewer books than this (rested-starter games and thin markets)
EDGE_LO, EDGE_HI = 0.04, 0.15


def price_of(price):
    """An American price as a number, or None when it is blank or not a real price (real ones are 100 or more apart from 0)."""
    try:
        p = float(price)
    except (TypeError, ValueError):
        return None
    return p if abs(p) >= 100 else None


def implied(price):
    p = price_of(price)
    if p is None:
        return None
    return -p / (-p + 100) if p < 0 else 100 / (p + 100)


def profit(price, win):
    p = price_of(price)
    if p is None:
        return None
    if not win:
        return -1.0
    return p / 100 if p > 0 else 100 / -p


def day(s):
    return datetime.date.fromisoformat(s[:10])


def load_lines():
    ev, lines = defaultdict(dict), {}
    for r in fb.read_csv(HIST):
        try:
            away, home = r["game"].split("@")
        except ValueError:
            continue
        ev[(norm_team(away), norm_team(home))][r["event_id"]] = r["commence_time"][:10]
        lines[(r["event_id"], r["stat"], fb.norm_name(r["player"]))] = r
    return ev, lines


def match_rows(c, rows, ev, lines):
    """Pair every feature row with its real line. Returns {stat: [match dict]} and coverage counts."""
    team_at = {}
    out = {s: [] for s in BOOK_STATS}
    seen = {s: 0 for s in BOOK_STATS}
    for stat in BOOK_STATS:
        for r in rows[stat]:
            pid, key = r["pid"], r["key"]
            if pid not in team_at:
                team_at[pid] = {(g["season"], g["week"]): g["team"] for g in c.logs[pid]}
            team = team_at[pid].get(key)
            game = c.games.get((str(key[0]), str(key[1]), team)) if team else None
            if not game:
                continue
            home, away = norm_team(game["home_team"]), norm_team(game["away_team"])
            cand = ev.get((away, home), {})
            eid = None
            for e, d in cand.items():
                try:
                    if abs((day(d) - day(game["gameday"])).days) <= 1:
                        eid = e
                except ValueError:
                    pass
            if not eid:
                continue
            seen[stat] += 1
            h = lines.get((eid, stat, fb.norm_name(c.info[pid]["name"])))
            if not h or (fb.to_float(h.get("books")) or 0) < MIN_BOOKS:
                continue
            L = fb.to_float(h.get("line"))
            if L is None or r["y"] == L:
                continue
            o, u = implied(h.get("over_price")), implied(h.get("under_price"))
            book_p = o / (o + u) if (o is not None and u is not None) else o
            out[stat].append({"row": r, "line": L, "h": h, "team": team, "game": game, "book_p": book_p,
                              "name": c.info[pid]["name"], "pos": c.info[pid]["pos"]})
    return out, seen


def model_specs(models):
    spec = [("Model B", {"ncols": fb.NBASE})]
    if "Model B+" in models:
        spec.append(("Model B+", {"ncols": fb.NPLUS}))
    for name, cols in (("Model C", fb.C_COLS), ("Model D", fb.D_COLS), ("Model E", fb.E_COLS), ("Model F", fb.F_COLS)):
        if name in models:
            spec.append((name, {"cols": cols}))
    return spec


def replay(c, rows, matched):
    keys = sorted({m["row"]["key"] for s in BOOK_STATS for m in matched[s]})
    blocks = [keys[i:i + fb.BLOCK_WEEKS] for i in range(0, len(keys), fb.BLOCK_WEEKS)]
    spec = model_specs(fb.MODELS)
    results = []
    for b, blk in enumerate(blocks):
        first, keyset = blk[0], set(blk)
        print(f"  replay block {b + 1}/{len(blocks)} starting {first[0]} week {first[1]}")
        for stat in BOOK_STATS:
            test = [m for m in matched[stat] if m["row"]["key"] in keyset]
            train = [r for r in rows[stat] if r["key"] < first]
            if not test or len(train) < fb.MIN_TRAIN:
                continue
            xs = [m["row"]["x"] for m in test]
            fitted = {name: fb.ModelB(stat, train, **kw) for name, kw in spec}
            mus = {name: mdl.mean(xs) for name, mdl in fitted.items()}
            for i, m in enumerate(test):
                r, L = m["row"], m["line"]
                mua = fb.model_a(c, r)
                preds = {"Baseline": (r["f"]["w8"], fb.p_over_samples(r["last10"], r["f"]["w8"], L) if r["last10"] else 0.5),
                         "Model A": (mua, fb.p_over_samples(r["last10"], mua, L))}
                for name, _ in spec:
                    mu = float(mus[name][i])
                    preds[name] = (mu, fitted[name].p_over(mu, L))
                results.append({"m": m, "preds": preds, "stat": stat})
    return results


def write_rows(results):
    models = [k for k in CODE if any(k in x["preds"] for x in results)]
    cols = ["season", "week", "gameday", "game", "player", "pos", "team", "stat", "line", "line_min", "line_max", "books",
            "over_price", "under_price", "book_p_over", "actual"]
    for k in models:
        cols += [CODE[k] + "_mean", CODE[k] + "_p_over"]
    os.makedirs("data", exist_ok=True)
    with open(OUT_ROWS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for x in sorted(results, key=lambda z: (z["m"]["row"]["key"], z["m"]["game"]["gameday"], z["m"]["name"], z["stat"])):
            m, h = x["m"], x["m"]["h"]
            row = {"season": m["row"]["key"][0], "week": m["row"]["key"][1], "gameday": m["game"]["gameday"],
                   "game": h["game"], "player": m["name"], "pos": m["pos"], "team": m["team"], "stat": x["stat"],
                   "line": m["line"], "line_min": h.get("line_min", ""), "line_max": h.get("line_max", ""),
                   "books": h.get("books", ""), "over_price": h.get("over_price", ""), "under_price": h.get("under_price", ""),
                   "book_p_over": "" if m["book_p"] is None else round(m["book_p"], 4), "actual": m["row"]["y"]}
            for k in models:
                if k in x["preds"]:
                    mu, p = x["preds"][k]
                    row[CODE[k] + "_mean"] = round(mu, 3)
                    row[CODE[k] + "_p_over"] = round(p, 4)
            w.writerow(row)
    return models


def summarize(results, models):
    out = []
    for stat in BOOK_STATS + ["ALL"]:
        sel = [x for x in results if stat == "ALL" or x["stat"] == stat]
        if not sel:
            continue
        for k in models + ["Sportsbook"]:
            n = br = 0.0
            conf = [0, 0, 0.0, 0]          # picks, wins, profit, priced picks
            edge = [0, 0, 0.0, 0]
            for x in sel:
                m = x["m"]
                bp = m["book_p"]
                hit_over = 1.0 if m["row"]["y"] > m["line"] else 0.0
                p = bp if k == "Sportsbook" else (x["preds"][k][1] if k in x["preds"] else None)
                if p is None:
                    continue
                n += 1
                br += (p - hit_over) ** 2
                if k == "Sportsbook":
                    continue
                for acc, side in ((conf, "over" if p >= 0.6 else "under" if p <= 0.4 else None),
                                  (edge, None if bp is None or not (EDGE_LO <= abs(p - bp) <= EDGE_HI) else ("over" if p > bp else "under"))):
                    if side is None:
                        continue
                    win = (hit_over == 1.0) if side == "over" else (hit_over == 0.0)
                    acc[0] += 1
                    acc[1] += 1 if win else 0
                    pr = profit(m["h"].get("over_price" if side == "over" else "under_price"), win)
                    if pr is not None:
                        acc[2] += pr
                        acc[3] += 1
            if not n:
                continue
            row = {"stat": stat, "model": k, "n": int(n), "brier": round(br / n, 4)}
            for label, acc in (("conf60", conf), ("edge4_15", edge)):
                row[label + "_picks"] = acc[0] if k != "Sportsbook" else ""
                row[label + "_hit_rate"] = round(acc[1] / acc[0], 4) if acc[0] and k != "Sportsbook" else ""
                row[label + "_roi"] = round(acc[2] / acc[3], 4) if acc[3] and k != "Sportsbook" else ""
            out.append(row)
    return out


def main():
    if not os.path.exists(HIST):
        print("data/book_history.csv is missing. Run the 'Pull past sportsbook lines' workflow first.")
        sys.exit(1)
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
    print("Building features from history...")
    c = fb.build_context(logs, info, games)
    if not c.ctx_ok:
        fb.MODELS = [m for m in fb.MODELS if m not in ("Model B+", "Model C", "Model D", "Model E", "Model F")]
        print("No context files found; testing Baseline, Model A and Model B only.")
    if "Model F" in fb.MODELS and not os.path.exists(fb.ffx.T_FILE):
        fb.MODELS = [m for m in fb.MODELS if m != "Model F"]
        print("No data/ctx_extra_team.csv; skipping Model F.")
    rows = fb.dataset(c)
    ev, lines = load_lines()
    print(f"{len(lines)} real lines loaded from {len(set(r[0] for r in lines))} games.")
    matched, seen = match_rows(c, rows, ev, lines)
    for s in BOOK_STATS:
        print(f"  {s}: {len(matched[s])} player-games matched to a real line ({seen[s]} in games that have lines)")
    if not any(matched.values()):
        print("No player-games matched a real line; nothing saved.")
        sys.exit(1)
    t0 = time.time()
    results = replay(c, rows, matched)
    print(f"Replay took {round((time.time() - t0) / 60, 1)} minutes.")
    if not results:
        print("Not enough earlier history to train before the first lined game; nothing saved.")
        sys.exit(1)
    models = write_rows(results)
    summary = summarize(results, models)
    cols = ["stat", "model", "n", "brier", "conf60_picks", "conf60_hit_rate", "conf60_roi",
            "edge4_15_picks", "edge4_15_hit_rate", "edge4_15_roi"]
    with open(OUT_SUM, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(summary)
    print(f"Saved {len(results)} player-games to {OUT_ROWS} and the summary to {OUT_SUM}.")
    print("ALL stats (lower Brier is better; roi is profit per 1 unit bet at the real price):")
    for s in summary:
        if s["stat"] == "ALL":
            print(f"  {s['model']:10s} n={s['n']:5d} brier={s['brier']} | 60%+ picks={s['conf60_picks']} hit={s['conf60_hit_rate']} roi={s['conf60_roi']}"
                  f" | beat-book picks={s['edge4_15_picks']} hit={s['edge4_15_hit_rate']} roi={s['edge4_15_roi']}")


if __name__ == "__main__":
    main()

"""Game backtest: sides, totals and team totals against real closing lines. Read-only, no packages, no Odds API credits.
Reads data/dash_games.csv (built by the dashboard workflow: scores, closing spread, closing total, weather, rest).
Writes data/game_backtest.csv (one row per game) and prints the tables.

The model is walk-forward: to predict a game it only uses games played before it. It keeps an attack and a defence rating
per team (points scored and allowed against what was expected), a home-field number, and nudges all of them after each game.
Ratings carry over between seasons but shrink toward average.

The test is not 'does it pick winners'. It is: when the model disagrees with the closing line, does the model's side win
more than 52.4 percent of the time (the break-even rate at -110)? 'z' is how many standard errors the win rate is from 52.4;
between -2 and +2 means indistinguishable from chance. Team totals have no real line in this data, so they are measured
against the line implied by spread and total: home = (total + spread) / 2, away = (total - spread) / 2."""
import csv
import math
from collections import defaultdict

GAMES = "data/dash_games.csv"
OUT = "data/game_backtest.csv"
RATE = 0.07        # how fast ratings move after each game
CARRY = 0.65       # share of a rating kept into the next season
WARMUP = 2         # first seasons only train the ratings
BE = 0.5238        # break-even win rate at -110
WIN_UNITS = 100.0 / 110.0


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def run(rows):
    off, dfn = defaultdict(float), defaultdict(float)
    hfa = 1.8
    lg_sum, lg_n = 0.0, 0
    seasons = sorted({int(r["season"]) for r in rows})
    first = seasons[0]
    last_season = None
    out = []
    for r in rows:
        season = int(r["season"])
        if last_season is not None and season != last_season:
            for t in list(off):
                off[t] *= CARRY
                dfn[t] *= CARRY
        last_season = season
        hs, as_ = num(r["home_score"]), num(r["away_score"])
        sp, tl = num(r["spread_line"]), num(r["total_line"])
        h, a = r["home"], r["away"]
        lg = lg_sum / lg_n if lg_n else 22.0
        ph = lg + off[h] + dfn[a] + hfa / 2
        pa = lg + off[a] + dfn[h] - hfa / 2
        if hs is None or as_ is None:
            continue
        if season >= first + WARMUP and sp is not None and tl is not None and r["game_type"] == "REG":
            out.append({"game_id": r["game_id"], "season": season, "week": r["week"], "home": h, "away": a,
                        "pred_home": round(ph, 2), "pred_away": round(pa, 2),
                        "pred_margin": round(ph - pa, 2), "pred_total": round(ph + pa, 2),
                        "spread_line": sp, "total_line": tl, "home_score": hs, "away_score": as_,
                        "wind": r.get("wind", ""), "temp": r.get("temp", ""), "roof": r.get("roof", ""),
                        "home_rest": r.get("home_rest", ""), "away_rest": r.get("away_rest", ""), "div_game": r.get("div_game", "")})
        eh, ea = hs - ph, as_ - pa
        off[h] += RATE * eh
        dfn[a] += RATE * eh
        off[a] += RATE * ea
        dfn[h] += RATE * ea
        # home field: nudge toward what the home/away split of the error says
        hfa += 0.01 * ((eh - ea) / 1.0)
        lg_sum += hs + as_
        lg_n += 2
    return out


def settle(side_over, actual, line):
    if actual == line:
        return None
    return (actual > line) == side_over


def z_of(w, n):
    if n == 0:
        return 0.0
    return (w / n - BE) / math.sqrt(BE * (1 - BE) / n)


def tally(results):
    n = sum(1 for x in results if x is not None)
    w = sum(1 for x in results if x)
    units = w * WIN_UNITS - (n - w)
    return n, w, units


def show(title, groups):
    print("\n" + title)
    print("%-28s %6s %6s %8s %8s %6s" % ("", "games", "won", "win %", "units", "z"))
    for name, res in groups:
        n, w, u = tally(res)
        if n == 0:
            print("%-28s %6d" % (name, 0))
            continue
        print("%-28s %6d %6d %7.1f%% %8.1f %6.2f" % (name, n, w, 100.0 * w / n, u, z_of(w, n)))


def buckets(items, key):
    """items: list of (gap, result). Groups by size of the gap."""
    edges = [(0, 1), (1, 2), (2, 3), (3, 99)]
    out = []
    for lo, hi in edges:
        out.append(("gap %g to %s" % (lo, ("%g" % hi) if hi < 99 else "more"), [res for g, res in items if lo <= abs(g) < hi]))
    out.append(("gap 2 or more", [res for g, res in items if abs(g) >= 2]))
    return out


def main():
    with open(GAMES, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    rows = [r for r in rows if r.get("home_score") not in ("", None) and r.get("season")]
    rows.sort(key=lambda r: (r["gameday"], r["game_id"]))
    games = run(rows)
    if not games:
        print("Not enough games in " + GAMES)
        return
    seasons = sorted({g["season"] for g in games})
    print("Tested %d regular-season games, seasons %s to %s (the first %d seasons only train the ratings)." % (len(games), seasons[0], seasons[-1], WARMUP))

    # how close is each prediction to the real result, compared with the market's number
    def mae(pairs):
        return sum(abs(a - b) for a, b in pairs) / len(pairs)
    mm = [(g["home_score"] - g["away_score"], g["pred_margin"]) for g in games]
    mk = [(g["home_score"] - g["away_score"], g["spread_line"]) for g in games]
    tm = [(g["home_score"] + g["away_score"], g["pred_total"]) for g in games]
    tk = [(g["home_score"] + g["away_score"], g["total_line"]) for g in games]
    print("\nAverage miss in points (smaller is better):")
    print("  Margin: model %.2f   market %.2f" % (mae(mm), mae(mk)))
    print("  Total:  model %.2f   market %.2f" % (mae(tm), mae(tk)))

    side, tot, th, ta = [], [], [], []
    for g in games:
        margin = g["home_score"] - g["away_score"]
        total = g["home_score"] + g["away_score"]
        gap = g["pred_margin"] - g["spread_line"]
        if gap != 0:
            side.append((gap, settle(gap > 0, margin, g["spread_line"]), g["season"]))
        gap = g["pred_total"] - g["total_line"]
        if gap != 0:
            tot.append((gap, settle(gap > 0, total, g["total_line"]), g["season"]))
        ih, ia = (g["total_line"] + g["spread_line"]) / 2, (g["total_line"] - g["spread_line"]) / 2
        gap = g["pred_home"] - ih
        if gap != 0:
            th.append((gap, settle(gap > 0, g["home_score"], ih), g["season"]))
        gap = g["pred_away"] - ia
        if gap != 0:
            ta.append((gap, settle(gap > 0, g["away_score"], ia), g["season"]))

    for title, items in [("SIDES: model's side vs the closing spread", side), ("TOTALS: model's Over/Under vs the closing total", tot),
                         ("HOME TEAM TOTAL vs implied line (no real line in this data)", th),
                         ("AWAY TEAM TOTAL vs implied line (no real line in this data)", ta)]:
        show(title + " - by size of disagreement", buckets([(g, r) for g, r, s in items], None))
        by_season = sorted({s for g, r, s in items})
        show("   gap 2 or more, by season", [(str(s), [r for g, r, ss in items if ss == s and abs(g) >= 2]) for s in by_season])

    # simple angles measured against the closing lines, no model involved
    print("\nSIMPLE ANGLES (no model; closing totals and spreads only). 'win %' is the share that went the stated way.")
    ang = []

    def add(name, cond, kind):
        sel = [g for g in games if cond(g)]
        res = []
        for g in sel:
            if kind == "under":
                res.append(settle(False, g["home_score"] + g["away_score"], g["total_line"]))
            elif kind == "over":
                res.append(settle(True, g["home_score"] + g["away_score"], g["total_line"]))
            elif kind == "home":
                res.append(settle(True, g["home_score"] - g["away_score"], g["spread_line"]))
            elif kind == "away":
                res.append(settle(False, g["home_score"] - g["away_score"], g["spread_line"]))
        ang.append((name, res))

    def outdoors(g):
        return (g["roof"] or "").lower() in ("outdoors", "open", "")

    add("Under, wind 15+ mph", lambda g: outdoors(g) and (num(g["wind"]) or 0) >= 15, "under")
    add("Under, temp 32F or colder", lambda g: outdoors(g) and num(g["temp"]) is not None and num(g["temp"]) <= 32, "under")
    add("Over, dome or closed roof", lambda g: (g["roof"] or "").lower() in ("dome", "closed"), "over")
    add("Under, dome or closed roof", lambda g: (g["roof"] or "").lower() in ("dome", "closed"), "under")
    add("Under, total 50 or more", lambda g: g["total_line"] >= 50, "under")
    add("Over, total 38 or less", lambda g: g["total_line"] <= 38, "over")
    add("Home, 3+ more rest days", lambda g: (num(g["home_rest"]) or 7) - (num(g["away_rest"]) or 7) >= 3, "home")
    add("Away, 3+ more rest days", lambda g: (num(g["away_rest"]) or 7) - (num(g["home_rest"]) or 7) >= 3, "away")
    add("Home, divisional games", lambda g: str(g["div_game"]) in ("1", "1.0"), "home")
    add("Away, divisional games", lambda g: str(g["div_game"]) in ("1", "1.0"), "away")
    add("Home underdogs (spread < 0)", lambda g: g["spread_line"] < 0, "home")
    add("Home favourites of 7+", lambda g: g["spread_line"] >= 7, "home")
    show("", ang)

    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(games[0]))
        w.writeheader()
        w.writerows(games)
    print("\nSaved %d games to %s" % (len(games), OUT))
    print("\nHow to read this: with this many tests a few will look good by chance. Trust a result only if it shows in most seasons, "
          "has z beyond 2, and has a reason behind it. Nothing here is a bet recommendation.")


if __name__ == "__main__":
    main()

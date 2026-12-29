"""Referee penalty test, scored against real sportsbook lines. Read-only, needs no packages and no Odds API credits.
Writes data/referee_test.csv and prints the tables.

The question: does knowing how much a referee crew throws flags (pass interference, holding, ...) help predict a
player's result beyond what the models already project? To keep it fair:
  * a referee's tendency for a game uses ONLY that referee's earlier games (never the game being tested)
  * it is the referee's average per game minus the league average, shrunk toward zero for referees with few games
  * the tendency is compared with the model's miss (actual / projection - 1), one number per game and stat, so
    many props from one game are not counted as many independent tests
Reading the tables: 'slope' is the average change in actual vs projection (in percent) for a referee one standard
deviation above average. 't' is slope divided by its error: anything between -2 and +2 is indistinguishable from
chance. With this many tests, an isolated t of 2 to 3 is not convincing; look for the same sign in BOTH seasons."""
import csv
import math
from collections import defaultdict

BT = "data/backtest_vs_book.csv"
GAMES = "data/dash_games.csv"
PENS = "data/dash_penalties.csv"
OUT = "data/referee_test.csv"
MODELS = [("b", "Model B"), ("bp", "Model B+"), ("f", "Model F")]
TESTS = {"pass_yds": ["dpi", "def_hold", "opi", "flags"], "rec_yds": ["dpi", "def_hold", "flags"],
         "receptions": ["dpi", "def_hold", "flags"], "rush_yds": ["off_hold", "flags"]}
METRIC_NAME = {"dpi": "defensive pass interference", "def_hold": "defensive holding", "opi": "offensive pass interference",
               "off_hold": "offensive holding", "flags": "all flags"}
SHRINK = 20.0       # a referee with 20 earlier games counts half
MIN_PRIOR = 5       # skip referees with fewer earlier games than this
rows_out = []


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def price(x):
    p = num(x)
    return p if p is not None and abs(p) >= 100 else None


def payout(p, win):
    if p is None:
        return None
    if not win:
        return -1.0
    return p / 100 if p > 0 else 100 / -p


def read(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def tendencies(games, per_game):
    """game_id -> {metric: shrunk referee tendency} using only earlier game days."""
    keys = sorted({k for m in per_game.values() for k in m})
    order = sorted([g for g in games if g["game_id"] in per_game], key=lambda g: g["gameday"])
    lg_sum, lg_n = defaultdict(float), 0
    rf_sum, rf_n = defaultdict(lambda: defaultdict(float)), defaultdict(int)
    out = {}
    i = 0
    while i < len(order):
        j = i
        while j < len(order) and order[j]["gameday"] == order[i]["gameday"]:
            j += 1
        day = order[i:j]
        for g in day:
            ref = g.get("referee") or ""
            if not ref or rf_n[ref] < MIN_PRIOR or lg_n < 50:
                continue
            n = rf_n[ref]
            w = n / (n + SHRINK)
            out[g["game_id"]] = {k: w * (rf_sum[ref][k] / n - lg_sum[k] / lg_n) for k in keys}
        for g in day:
            m = per_game[g["game_id"]]
            lg_n += 1
            for k in keys:
                lg_sum[k] += m.get(k, 0.0)
            ref = g.get("referee") or ""
            if ref:
                rf_n[ref] += 1
                for k in keys:
                    rf_sum[ref][k] += m.get(k, 0.0)
        i = j
    return out


def ols(xs, ys):
    n = len(xs)
    if n < 30:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    resid = sum((y - my - b * (x - mx)) ** 2 for x, y in zip(xs, ys))
    se = math.sqrt(resid / (n - 2) / sxx) if n > 2 else None
    return b, se, (b / se if se else None), n


class T:
    def __init__(self):
        self.n = self.w = self.pn = 0
        self.pr = self.sq = 0.0

    def add(self, win, pr):
        self.n += 1
        self.w += 1 if win else 0
        if pr is not None:
            self.pn += 1
            self.pr += pr
            self.sq += pr * pr

    def text(self):
        if not self.n:
            return "n=0"
        if self.pn < 2:
            return "n=%d hit %.1f%%" % (self.n, 100 * self.w / self.n)
        m = self.pr / self.pn
        se = math.sqrt(max(self.sq / self.pn - m * m, 0) / (self.pn - 1))
        return "n=%d hit %.1f%% ROI %+.1f%% +/-%.1f" % (self.n, 100 * self.w / self.n, 100 * m, 100 * se)


def main():
    games = read(GAMES)
    pens = read(PENS)
    per_game = defaultdict(lambda: defaultdict(float))
    teams_seen = defaultdict(int)
    for r in pens:
        teams_seen[r["game_id"]] += 1
        for k in ("flags", "off_hold", "def_hold", "dpi", "opi"):
            per_game[r["game_id"]][k] += num(r.get(k)) or 0.0
    per_game = {g: m for g, m in per_game.items() if teams_seen[g] >= 2}
    tend = tendencies(games, per_game)
    index = {(g["gameday"], g["away"], g["home"]): g["game_id"] for g in games}
    print("Games with penalty data: %d; games with a usable referee tendency: %d" % (len(per_game), len(tend)))

    props, miss = [], 0
    for r in read(BT):
        line, actual = num(r["line"]), num(r["actual"])
        if line is None or actual is None or r["stat"] not in TESTS:
            continue
        try:
            away, home = r["game"].split("@")
        except ValueError:
            continue
        gid = index.get((r["gameday"], away, home))
        if gid is None or gid not in tend:
            miss += 1
            continue
        props.append({"gid": gid, "stat": r["stat"], "season": r["season"], "line": line, "actual": actual,
                      "over": 1.0 if actual > line else 0.0, "op": price(r["over_price"]), "up": price(r["under_price"]),
                      "m": {c: num(r.get(c + "_mean")) for c, _ in MODELS}})
    print("Props matched to a game with a referee tendency: %d (skipped %d without one)\n" % (len(props), miss))
    if not props:
        print("Nothing to test.")
        return
    print("Reading the tables: slope = % change in actual vs projection for a referee 1 standard deviation above average;")
    print("t between -2 and +2 means no evidence. Real signals should keep the same sign in both seasons.\n")

    for st, metrics in TESTS.items():
        sub = [p for p in props if p["stat"] == st]
        if len(sub) < 100:
            continue
        print("=== %s (%d props) ===" % (st, len(sub)))
        for metric in metrics:
            xs_all = [tend[p["gid"]][metric] for p in sub]
            mu = sum(xs_all) / len(xs_all)
            sd = math.sqrt(sum((x - mu) ** 2 for x in xs_all) / len(xs_all)) or 1.0
            for code, name in MODELS:
                seg = {}
                for scope in ("both", "2024", "2025"):
                    byg = defaultdict(list)
                    for p in sub:
                        if scope != "both" and p["season"] != scope:
                            continue
                        m = p["m"][code]
                        if m and m > 0:
                            byg[p["gid"]].append(p["actual"] / m - 1)
                    xs = [(tend[g][metric] - mu) / sd for g in byg]
                    ys = [sum(v) / len(v) for v in byg.values()]
                    seg[scope] = ols(xs, ys)
                    if seg[scope]:
                        b, se, t, n = seg[scope]
                        rows_out.append({"stat": st, "metric": metric, "model": name, "scope": scope, "games": n,
                                         "slope_pct": round(100 * b, 3), "t": round(t, 2) if t is not None else ""})
                def fmt(s):
                    return "%+5.1f%% t %+5.1f" % (100 * s[0], s[2] or 0) if s else "n/a"
                print("%-28s %-9s both %s (%d games) | 2024 %s | 2025 %s" % (
                    METRIC_NAME[metric], name, fmt(seg["both"]), seg["both"][3] if seg["both"] else 0, fmt(seg["2024"]), fmt(seg["2025"])))
        print()

    print("=== Would simple bets on the referee have made money? (high third vs low third of tendency, real prices) ===")
    for st, metrics in TESTS.items():
        sub = [p for p in props if p["stat"] == st]
        if len(sub) < 150:
            continue
        for metric in metrics[:2] if st != "rush_yds" else metrics[:1]:
            xs = sorted(tend[p["gid"]][metric] for p in sub)
            lo, hi = xs[len(xs) // 3], xs[2 * len(xs) // 3]
            ov_hi, un_hi, ov_lo, un_lo = T(), T(), T(), T()
            for p in sub:
                x = tend[p["gid"]][metric]
                if x >= hi:
                    ov_hi.add(p["over"] == 1.0, payout(p["op"], p["over"] == 1.0))
                    un_hi.add(p["over"] == 0.0, payout(p["up"], p["over"] == 0.0))
                elif x <= lo:
                    ov_lo.add(p["over"] == 1.0, payout(p["op"], p["over"] == 1.0))
                    un_lo.add(p["over"] == 0.0, payout(p["up"], p["over"] == 0.0))
            print("%-10s %-26s High: Over %s | Under %s" % (st, METRIC_NAME[metric], ov_hi.text(), un_hi.text()))
            print("%-10s %-26s Low:  Over %s | Under %s" % ("", "", ov_lo.text(), un_lo.text()))
    print("\nDecision rule: keep the referee inputs only if a metric shows |t| above 2.5 with the same sign in BOTH seasons")
    print("for a stat where it also makes sense (pass interference or defensive holding for passing and receiving, offensive")
    print("holding for rushing). Anything else is noise: we drop the referee inputs from the models and keep the display.")
    keys = sorted({k for r in rows_out for k in r})
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows_out)
    print("\nSaved %s" % OUT)


if __name__ == "__main__":
    main()

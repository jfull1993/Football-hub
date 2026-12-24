"""Digs into data/backtest_vs_book.csv (made by the real-lines test): finds the best blend with the sportsbook, how each
stat and model did, and how profit changes with the size of the gap between a model and the book.

Needs no packages and no Odds API credits. Writes data/backtest_vs_book_analysis.csv and prints the key tables."""
import csv
import os
import sys
from collections import defaultdict

SRC = "data/backtest_vs_book.csv"
OUT = "data/backtest_vs_book_analysis.csv"
MODELS = [("b", "Model B"), ("bp", "Model B+"), ("c", "Model C"), ("d", "Model D"), ("e", "Model E"), ("f", "Model F")]
STATS = ["pass_yds", "rush_yds", "rec_yds", "receptions"]
BUCKETS = [(0.0, 0.02), (0.02, 0.04), (0.04, 0.06), (0.06, 0.10), (0.10, 0.15), (0.15, 1.0)]
WEIGHTS = [i / 10 for i in range(11)]       # share of the model in the blend (0 = book only, 1 = model only)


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


def load():
    rows = []
    with open(SRC, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            line, actual, bp = num(r["line"]), num(r["actual"]), num(r["book_p_over"])
            if line is None or actual is None or bp is None:
                continue
            x = {"stat": r["stat"], "season": r.get("season", ""), "bp": bp, "over": 1.0 if actual > line else 0.0,
                 "op": price(r["over_price"]), "up": price(r["under_price"]), "p": {}}
            for code, _ in MODELS:
                v = num(r.get(code + "_p_over"))
                if v is not None:
                    x["p"][code] = v
            rows.append(x)
    return rows


def pick(x, side):
    """(win, profit or None) for betting 'over' or 'under' on this row."""
    win = x["over"] == 1.0 if side == "over" else x["over"] == 0.0
    return win, payout(x["op"] if side == "over" else x["up"], win)


class Tally:
    def __init__(self):
        self.n = self.w = self.pn = 0
        self.pr = self.sq = 0.0

    def add(self, x, side):
        win, pr = pick(x, side)
        self.n += 1
        self.w += 1 if win else 0
        if pr is not None:
            self.pn += 1
            self.pr += pr
            self.sq += pr * pr

    def hit(self):
        return round(self.w / self.n, 4) if self.n else ""

    def roi(self):
        return round(self.pr / self.pn, 4) if self.pn else ""

    def se(self):
        """Rough size of the luck in the profit number: about 2 of these either way is still within chance."""
        if self.pn < 2:
            return ""
        m = self.pr / self.pn
        return round(((self.sq / self.pn - m * m) / self.pn) ** 0.5, 4)

    def txt(self):
        return f"picks={self.n:5d} hit={self.hit()} roi={self.roi()} (+/-{self.se()} luck)"


def brier(rows, code, w):
    s = n = 0
    for x in rows:
        if code not in x["p"]:
            continue
        p = w * x["p"][code] + (1 - w) * x["bp"]
        s += (p - x["over"]) ** 2
        n += 1
    return (s / n if n else None), n


def main():
    if not os.path.exists(SRC):
        print("data/backtest_vs_book.csv is missing. Run 'Test models against real sportsbook lines' first.")
        sys.exit(1)
    rows = load()
    if not rows:
        print("No usable rows in data/backtest_vs_book.csv.")
        sys.exit(1)
    out = []
    groups = {"ALL": rows}
    for s in STATS:
        groups[s] = [x for x in rows if x["stat"] == s]

    print(f"{len(rows)} player-games with a real line.\n")
    print("1) BEST BLEND WITH THE BOOK (share of the model in the final chance; 0.0 = the book only; lower Brier is better)")
    for g, rs in groups.items():
        if not rs:
            continue
        book = sum((x["bp"] - x["over"]) ** 2 for x in rs) / len(rs)
        out.append({"section": "blend", "stat": g, "model": "Sportsbook", "setting": "0.0", "n": len(rs), "brier": round(book, 4)})
        print(f"  {g:10s} n={len(rs):5d}  book alone {book:.4f}")
        for code, name in MODELS:
            best = None
            for w in WEIGHTS:
                b, n = brier(rs, code, w)
                if b is None:
                    continue
                out.append({"section": "blend", "stat": g, "model": name, "setting": f"{w:.1f}", "n": n, "brier": round(b, 4)})
                if best is None or b < best[1]:
                    best = (w, b)
            if best:
                print(f"      {name:9s} best share of model {best[0]:.1f}  brier {best[1]:.4f}  ({'better' if best[1] < book else 'not better'} than the book by {abs(book - best[1]):.4f})")

    print("\n2) PICKS BY STAT (model alone, 60%+ sure; hit rate and profit per 1 unit at the real price)")
    for g, rs in groups.items():
        if not rs:
            continue
        for code, name in MODELS:
            t = Tally()
            for x in rs:
                p = x["p"].get(code)
                if p is None:
                    continue
                if p >= 0.6:
                    t.add(x, "over")
                elif p <= 0.4:
                    t.add(x, "under")
            if t.n:
                out.append({"section": "conf60", "stat": g, "model": name, "setting": "60%+", "n": t.n, "picks": t.n,
                            "hit_rate": t.hit(), "roi": t.roi(), "roi_luck": t.se()})
                print(f"  {g:10s} {name:9s} {t.txt()}")

    print("\n3) PROFIT BY SIZE OF THE GAP BETWEEN MODEL AND BOOK (bet the side the model prefers; all stats together)")
    print("   a gap of 0.04 means the model's chance of the Over is 4 points away from the book's")
    for code, name in MODELS:
        print(f"  {name}")
        for lo, hi in BUCKETS:
            t = Tally()
            for x in rows:
                p = x["p"].get(code)
                if p is None:
                    continue
                gap = p - x["bp"]
                if lo <= abs(gap) < hi:
                    t.add(x, "over" if gap > 0 else "under")
            if t.n:
                out.append({"section": "gap", "stat": "ALL", "model": name, "setting": f"{lo:.2f}-{hi:.2f}", "n": t.n,
                            "picks": t.n, "hit_rate": t.hit(), "roi": t.roi(), "roi_luck": t.se()})
                print(f"      gap {lo:.2f} to {hi:.2f}: {t.txt()}")

    print("\n4) AGREEMENT: B+, E and F all lean the same side of the book by at least the gap shown (all stats; by gap of the smallest of the three)")
    for lo in (0.0, 0.02, 0.04, 0.06, 0.08):
        t = Tally()
        for x in rows:
            ps = [x["p"].get(c) for c in ("bp", "e", "f")]
            if any(p is None for p in ps):
                continue
            gaps = [p - x["bp"] for p in ps]
            if all(g > lo for g in gaps):
                t.add(x, "over")
            elif all(g < -lo for g in gaps):
                t.add(x, "under")
        if t.n:
            out.append({"section": "agree", "stat": "ALL", "model": "B+/E/F", "setting": f">{lo:.2f}", "n": t.n,
                        "picks": t.n, "hit_rate": t.hit(), "roi": t.roi(), "roi_luck": t.se()})
            print(f"  all three beyond {lo:.2f}: {t.txt()}")

    print("\n5) BY SEASON (60%+ picks from the model alone; do both years agree?)")
    seasons = sorted(set(x["season"] for x in rows if x["season"]))
    for g in ("ALL", "rush_yds", "rec_yds", "receptions", "pass_yds"):
        for season in seasons:
            rs = [x for x in groups.get(g, []) if x["season"] == season]
            if not rs:
                continue
            for code, name in MODELS:
                t = Tally()
                for x in rs:
                    p = x["p"].get(code)
                    if p is None:
                        continue
                    if p >= 0.6:
                        t.add(x, "over")
                    elif p <= 0.4:
                        t.add(x, "under")
                if t.n:
                    out.append({"section": "season", "stat": g, "model": name, "setting": season, "n": len(rs), "picks": t.n,
                                "hit_rate": t.hit(), "roi": t.roi(), "roi_luck": t.se()})
                    print(f"  {g:10s} {season} {name:9s} {t.txt()}")
    print("\n   AGREEMENT RULE BY SEASON (B+, E and F all on the same side, 6+ points from the book)")
    for g in ("ALL", "rush_yds"):
        for season in seasons:
            t = Tally()
            for x in groups.get(g, []):
                if x["season"] != season:
                    continue
                ps = [x["p"].get(c) for c in ("bp", "e", "f")]
                if any(p is None for p in ps):
                    continue
                gaps = [p - x["bp"] for p in ps]
                if all(v > 0.06 for v in gaps):
                    t.add(x, "over")
                elif all(v < -0.06 for v in gaps):
                    t.add(x, "under")
            if t.n:
                out.append({"section": "agree_season", "stat": g, "model": "B+/E/F", "setting": season, "picks": t.n,
                            "hit_rate": t.hit(), "roi": t.roi(), "roi_luck": t.se()})
                print(f"  {g:10s} {season} {t.txt()}")

    cols = ["section", "stat", "model", "setting", "n", "brier", "picks", "hit_rate", "roi", "roi_luck"]
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(out)
    print(f"\nSaved {len(out)} rows to {OUT}.")


if __name__ == "__main__":
    main()

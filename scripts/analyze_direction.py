"""Over-versus-Under check on the real-lines test (data/backtest_vs_book.csv, made by the real-lines test).
Read-only: needs no packages and no Odds API credits. Prints the tables and writes data/direction_analysis.csv.

Questions it answers:
 1. Do the Over picks or the Under picks make money? (per model, using real prices)
 2. Is the answer the same in 2024 and 2025?
 3. Which stats are the Over picks good or bad at?
 4. What happens if you bet every Over or every Under at the book (the market's own tilt)?
 5. Are the projected numbers too low or too high, by stat, and would a correction fitted on one season have
    helped in the other? (This is the fair test of "move toward more Overs".)"""
import csv
import math
from collections import defaultdict

SRC = "data/backtest_vs_book.csv"
OUT = "data/direction_analysis.csv"
MODELS = [("b", "Model B"), ("bp", "Model B+"), ("c", "Model C"), ("d", "Model D"), ("e", "Model E"), ("f", "Model F")]
STATS = ["pass_yds", "rush_yds", "rec_yds", "receptions"]
LEAN = 0.05      # a "clear" lean: model chance of Over at least 55% or at most 45%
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


def load():
    rows = []
    with open(SRC, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            line, actual = num(r["line"]), num(r["actual"])
            if line is None or actual is None or actual == line:
                continue
            x = {"stat": r["stat"], "season": r.get("season", ""), "line": line, "actual": actual,
                 "over": 1.0 if actual > line else 0.0, "op": price(r["over_price"]), "up": price(r["under_price"]),
                 "bp": num(r.get("book_p_over")), "p": {}, "m": {}}
            for code, _ in MODELS:
                v = num(r.get(code + "_p_over"))
                if v is not None:
                    x["p"][code] = v
                m = num(r.get(code + "_mean"))
                if m is not None:
                    x["m"][code] = m
            rows.append(x)
    return rows


class T:
    def __init__(self):
        self.n = self.w = self.pn = 0
        self.pr = self.sq = 0.0

    def add(self, x, side):
        win = x["over"] == 1.0 if side == "over" else x["over"] == 0.0
        pr = payout(x["op"] if side == "over" else x["up"], win)
        self.n += 1
        self.w += 1 if win else 0
        if pr is not None:
            self.pn += 1
            self.pr += pr
            self.sq += pr * pr

    def hit(self):
        return self.w / self.n if self.n else None

    def roi(self):
        return self.pr / self.pn if self.pn else None

    def se(self):
        if self.pn < 2:
            return None
        m = self.pr / self.pn
        var = max(self.sq / self.pn - m * m, 0.0) * self.pn / (self.pn - 1)
        return math.sqrt(var / self.pn)

    def text(self):
        if not self.n:
            return "%5s" % "-"
        roi, se = self.roi(), self.se()
        return "n=%-5d hit %5.1f%%  ROI %+6.1f%% +/-%.1f" % (self.n, 100 * self.hit(), 100 * roi if roi is not None else 0.0, 100 * se if se is not None else 0.0)


def log(section, label, t, **kw):
    r = {"section": section, "label": label, "n": t.n, "hit": "" if t.hit() is None else round(t.hit(), 4),
         "roi": "" if t.roi() is None else round(t.roi(), 4), "roi_se": "" if t.se() is None else round(t.se(), 4)}
    r.update(kw)
    rows_out.append(r)


def leans(rows, code, strong=None):
    """Yield (row, side) for clear leans of one model."""
    thr = LEAN if strong is None else strong
    for x in rows:
        p = x["p"].get(code)
        if p is None:
            continue
        if p >= 0.5 + thr:
            yield x, "over"
        elif p <= 0.5 - thr:
            yield x, "under"


def main():
    rows = load()
    print("Props with a real line and a result: %d" % len(rows))
    seasons = sorted({x["season"] for x in rows})
    print("Seasons: %s" % ", ".join(seasons))
    print("ROI is profit per 1 unit bet at the real price. '+/-' is one standard error: a result inside +/- 2 of zero is not proof of anything.\n")

    print("=== 1. Over leans versus Under leans (clear leans: model chance of Over 55%+ or 45%-) ===")
    for code, name in MODELS:
        for side in ("over", "under"):
            t = T()
            for x, s in leans(rows, code):
                if s == side:
                    t.add(x, side)
            if t.n:
                print("%-9s %-5s %s" % (name, side, t.text()))
                log("1 direction", name + " " + side, t)
    print("\nStrong leans (60%+ or 40%-):")
    for code, name in MODELS:
        for side in ("over", "under"):
            t = T()
            for x, s in leans(rows, code, 0.10):
                if s == side:
                    t.add(x, side)
            if t.n:
                print("%-9s %-5s %s" % (name, side, t.text()))
                log("1b strong", name + " " + side, t)

    print("\n=== 2. By season ===")
    for code, name in (("bp", "Model B+"), ("e", "Model E"), ("f", "Model F")):
        for sea in seasons:
            sub = [x for x in rows if x["season"] == sea]
            for side in ("over", "under"):
                t = T()
                for x, s in leans(sub, code):
                    if s == side:
                        t.add(x, side)
                if t.n:
                    print("%-9s %s %-5s %s" % (name, sea, side, t.text()))
                    log("2 season", "%s %s %s" % (name, sea, side), t)

    print("\n=== 3. By stat (Model B+ and Model F) ===")
    for code, name in (("bp", "Model B+"), ("f", "Model F")):
        for st in STATS:
            sub = [x for x in rows if x["stat"] == st]
            for side in ("over", "under"):
                t = T()
                for x, s in leans(sub, code):
                    if s == side:
                        t.add(x, side)
                if t.n >= 20:
                    print("%-9s %-10s %-5s %s" % (name, st, side, t.text()))
                    log("3 stat", "%s %s %s" % (name, st, side), t)

    print("\n=== 4. The market's own tilt: bet every Over, or every Under, at the book's price ===")
    for st in STATS + ["ALL"]:
        sub = rows if st == "ALL" else [x for x in rows if x["stat"] == st]
        for sea in seasons + ["both"]:
            s2 = sub if sea == "both" else [x for x in sub if x["season"] == sea]
            if len(s2) < 30:
                continue
            to, tu = T(), T()
            for x in s2:
                to.add(x, "over")
                tu.add(x, "under")
            print("%-10s %-5s Over %s | Under hit %5.1f%% ROI %+5.1f%%" % (st, sea, to.text(), 100 * tu.hit(), 100 * (tu.roi() or 0)))
            log("4 all overs", "%s %s" % (st, sea), to)
            log("4 all unders", "%s %s" % (st, sea), tu)

    print("\n=== 5. Are the projections low or high, and would a correction have helped? ===")
    print("Factor = actual total / projected total, fitted on ONE season and tested on the OTHER, so the test is fair.")
    print("Test bets: Over if corrected projection is 8%+ above the line, Under if 8%+ below.")
    if len(seasons) >= 2:
        for code, name in MODELS:
            for st in STATS:
                line = []
                for fit, test in ((seasons[0], seasons[-1]), (seasons[-1], seasons[0])):
                    a = [x for x in rows if x["season"] == fit and x["stat"] == st and x["m"].get(code, 0) > 0]
                    b = [x for x in rows if x["season"] == test and x["stat"] == st and x["m"].get(code, 0) > 0]
                    if len(a) < 100 or len(b) < 100:
                        continue
                    fac = sum(x["actual"] for x in a) / sum(x["m"][code] for x in a)
                    raw = {"over": T(), "under": T()}
                    adj = {"over": T(), "under": T()}
                    for x in b:
                        for tag, mult, acc in (("raw", 1.0, raw), ("adj", fac, adj)):
                            m = x["m"][code] * mult
                            if m >= x["line"] * 1.08:
                                acc["over"].add(x, "over")
                            elif m <= x["line"] * 0.92:
                                acc["under"].add(x, "under")
                    line.append((fit, test, fac, raw, adj))
                    for side in ("over", "under"):
                        log("5 correction", "%s %s fit %s test %s %s raw" % (name, st, fit, test, side), raw[side], factor=round(fac, 4))
                        log("5 correction", "%s %s fit %s test %s %s corrected" % (name, st, fit, test, side), adj[side], factor=round(fac, 4))
                for fit, test, fac, raw, adj in line:
                    def short(t):
                        return "n=%d ROI %+5.1f%%" % (t.n, 100 * (t.roi() or 0)) if t.n else "n=0"
                    print("%-9s %-10s fit %s -> test %s  factor %.3f | Over raw %s, corrected %s | Under raw %s, corrected %s" % (
                        name, st, fit, test, fac, short(raw["over"]), short(adj["over"]), short(raw["under"]), short(adj["under"])))
    else:
        print("Needs two seasons of data.")

    keys = sorted({k for r in rows_out for k in r})
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows_out)
    print("\nSaved %s" % OUT)


if __name__ == "__main__":
    main()

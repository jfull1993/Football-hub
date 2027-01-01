"""Second audit: are there any honest paths to a profit? Read-only, no packages, no Odds API credits.
Reads data/backtest_vs_book.csv (real lines and prices, what happened, each model's chance of the Over). Writes data/audit_paths.csv.

It tests, at the real prices, and always splits 2024 and 2025 (a real edge has to show up in both):
  1. The market's own tilt: bet every Under, or every Over.
  2. The models' picks, split by side (Over picks and Under picks separately).
  3. Consensus picks: only when every model agrees on the side and their average gap to the book is 3+ points.
  4. Line shopping (an UPPER BOUND): the same bets, but Overs taken at the lowest line any book posted and Unders at the highest
     (columns line_min and line_max). It assumes you could get those lines at the same price, which needs accounts at many books.
  5. Pockets: consensus and Under bets broken down by stat, position, line size, number of books and part of season.
Reading it: ROI is profit per 1 unit risked. 'luck' is about how far chance alone moves that ROI; within 2 luck-units of zero is noise.
Because many pockets are tested, a few will look good by chance: only trust one that is positive in BOTH seasons with 150+ bets."""
import csv
import os
import sys
from collections import defaultdict

SRC, OUT = "data/backtest_vs_book.csv", "data/audit_paths.csv"
MODELS = ["b", "bp", "c", "d", "e", "f"]
out = []


def num(x):
    try:
        return float(x) if x not in ("", None) else None
    except (TypeError, ValueError):
        return None


def price(x):
    p = num(x)
    return p if p is not None and abs(p) >= 100 else None


def payout(p, win):
    return -1.0 if not win else (p / 100 if p > 0 else 100 / -p)


def load():
    rows = []
    with open(SRC, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            line, act, bp = num(r.get("line")), num(r.get("actual")), num(r.get("book_p_over"))
            if line is None or act is None or bp is None:
                continue
            x = {"season": r.get("season") or "?", "week": num(r.get("week")) or 0, "pos": r.get("pos") or "?", "stat": r["stat"], "line": line,
                 "lmin": num(r.get("line_min")), "lmax": num(r.get("line_max")), "books": num(r.get("books")) or 0, "act": act, "bp": bp,
                 "op": price(r.get("over_price")), "up": price(r.get("under_price")), "p": {}}
            for c in MODELS:
                v = num(r.get(c + "_p_over"))
                if v is not None:
                    x["p"][c] = v
            rows.append(x)
    return rows


class T:
    def __init__(self):
        self.n = 0
        self.w = 0
        self.pn = 0
        self.pr = 0.0
        self.sq = 0.0

    def add(self, x, side, shop):
        L = x["line"]
        if shop:
            L = (x["lmin"] if side == "over" else x["lmax"])
            if L is None:
                L = x["line"]
        if x["act"] == L:
            return
        win = x["act"] > L if side == "over" else x["act"] < L
        self.n += 1
        self.w += win
        pr = x["op"] if side == "over" else x["up"]
        if pr is not None:
            g = payout(pr, win)
            self.pn += 1
            self.pr += g
            self.sq += g * g

    def txt(self):
        if not self.n:
            return "n=0"
        roi = self.pr / self.pn if self.pn else None
        lk = None
        if self.pn > 1:
            m = self.pr / self.pn
            lk = ((self.sq / self.pn - m * m) / self.pn) ** 0.5
        return "n=%-5d hit %5.1f%%  roi %s (+/-%s)" % (self.n, 100 * self.w / self.n, ("%+.3f" % roi) if roi is not None else "  -  ", ("%.3f" % lk) if lk else "-")

    def roi(self):
        return self.pr / self.pn if self.pn else None


def consensus(x, edge=0.03):
    gaps = [x["p"][c] - x["bp"] for c in MODELS if c in x["p"]]
    if len(gaps) < 3:
        return None
    if all(g > 0 for g in gaps) and sum(gaps) / len(gaps) >= edge:
        return "over"
    if all(g < 0 for g in gaps) and -sum(gaps) / len(gaps) >= edge:
        return "under"
    return None


def model_pick(x, c, edge=0.03):
    if c not in x["p"]:
        return None
    g = x["p"][c] - x["bp"]
    return None if abs(g) < edge else ("over" if g > 0 else "under")


def run(rows, chooser, shop=False):
    t = T()
    for x in rows:
        s = chooser(x)
        if s:
            t.add(x, s, shop)
    return t


def show(label, rows, chooser, tag, shop=False, seasons=True):
    t = run(rows, chooser, shop)
    line = "  %-46s %s" % (label, t.txt())
    if seasons:
        for se in sorted({x["season"] for x in rows}):
            line += "  | %s %s" % (se, ("%+.3f" % run([x for x in rows if x["season"] == se], chooser, shop).roi()) if run([x for x in rows if x["season"] == se], chooser, shop).roi() is not None else "-")
    print(line)
    out.append({"section": tag, "label": label, "n": t.n, "hit": round(t.w / t.n, 4) if t.n else "", "roi": round(t.roi(), 4) if t.roi() is not None else ""})
    return t


def main():
    if not os.path.exists(SRC):
        print("data/backtest_vs_book.csv is missing. Run 'Test models against real sportsbook lines' first.")
        sys.exit(1)
    rows = load()
    print("%d props with a real line. (Break-even at -110 is a 52.4%% hit rate; a coin flip loses about 4.5%%.)" % len(rows))
    under, over = (lambda x: "under"), (lambda x: "over")
    print("\n1) THE MARKET'S OWN TILT (no model at all); the last columns are ROI by season")
    for shop in (False, True):
        tag = " [line shopping]" if shop else ""
        show("Bet every Under" + tag, rows, under, "tilt", shop)
        show("Bet every Over" + tag, rows, over, "tilt", shop)
    print("\n2) EACH MODEL'S PICKS, 3+ points from the book, split by side")
    for c in MODELS:
        for side in ("over", "under"):
            show("Model %s, %s picks only" % (c.upper().replace("P", "+"), side), rows, lambda x, c=c, side=side: (model_pick(x, c) if model_pick(x, c) == side else None), "model_side")
    print("\n3) CONSENSUS: every model agrees and the average gap is 3+ points (also 5+)")
    for edge in (0.03, 0.05):
        for shop in (False, True):
            tag = " [line shopping]" if shop else ""
            show("Consensus, both sides, %d+ pts%s" % (round(edge * 100), tag), rows, lambda x, e=edge: consensus(x, e), "consensus", shop)
            show("Consensus Unders only, %d+ pts%s" % (round(edge * 100), tag), rows, lambda x, e=edge: (consensus(x, e) if consensus(x, e) == "under" else None), "consensus", shop)
            show("Consensus Overs only, %d+ pts%s" % (round(edge * 100), tag), rows, lambda x, e=edge: (consensus(x, e) if consensus(x, e) == "over" else None), "consensus", shop)

    print("\n4) POCKETS (bets: consensus 3+ pts and every Under). Look for positive ROI in BOTH seasons with 150+ bets.")
    tested = flagged = 0
    for name, chooser in (("consensus", lambda x: consensus(x, 0.03)), ("every Under", under)):
        groups = {
            "stat": lambda x: x["stat"], "position": lambda x: x["pos"],
            "books posting": lambda x: "2-3" if x["books"] <= 3 else ("4-6" if x["books"] <= 6 else "7+"),
            "part of season": lambda x: "wk 1-6" if x["week"] <= 6 else ("wk 7-12" if x["week"] <= 12 else "wk 13+"),
        }
        qs = {}
        for s in {x["stat"] for x in rows}:
            ls = sorted(x["line"] for x in rows if x["stat"] == s)
            if len(ls) >= 30:
                qs[s] = (ls[len(ls) // 3], ls[2 * len(ls) // 3])
        groups["line size (per stat)"] = lambda x: "low" if x["line"] <= qs.get(x["stat"], (0, 0))[0] else ("high" if x["line"] > qs.get(x["stat"], (0, 0))[1] else "mid")
        print("\n  -- %s --" % name)
        for gname, key in groups.items():
            buckets = defaultdict(list)
            for x in rows:
                buckets[key(x)].append(x)
            for k in sorted(buckets):
                sub = buckets[k]
                t = run(sub, chooser)
                if t.n < 60:
                    continue
                by = {se: run([x for x in sub if x["season"] == se], chooser) for se in sorted({x["season"] for x in sub})}
                both = len(by) > 1 and all(b.roi() is not None and b.roi() > 0 and b.n >= 40 for b in by.values())
                tested += 1
                flag = ""
                if both and t.n >= 150 and t.roi() is not None and t.roi() > 0:
                    flag = "   <== positive in both seasons"
                    flagged += 1
                print("    %-22s %-10s %s%s" % (gname, k, t.txt(), flag) + "  | " + "  ".join("%s %s" % (se, ("%+.3f" % b.roi()) if b.roi() is not None else "-") for se, b in by.items()))
                out.append({"section": "pocket " + name, "label": "%s: %s" % (gname, k), "n": t.n, "hit": round(t.w / t.n, 4) if t.n else "", "roi": round(t.roi(), 4) if t.roi() is not None else ""})
    print("\n%d pockets tested, %d flagged. With that many tries a few look good by chance alone; a flagged pocket is only a lead to re-test on new games." % (tested, flagged))
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["section", "label", "n", "hit", "roi"])
        w.writeheader()
        w.writerows(out)
    print("Saved %d rows to %s." % (len(out), OUT))


if __name__ == "__main__":
    main()

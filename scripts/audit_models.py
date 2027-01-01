"""One honest scorecard for every prop model. Read-only: no packages, no Odds API credits, changes nothing except data/model_audit.csv.

It answers one question: do the models beat the sportsbook's own line? Two sets of real results are used:
  TEST  data/backtest_vs_book.csv  past seasons with the real closing lines and prices (the fair test; the models had not seen these)
  LIVE  data/graded_picks.csv      picks the hub saved before games and graded afterwards

For each model it prints:
  Brier      average squared miss of the chance of an Over (0.2500 = a coin flip). Lower is better.
  vs book    model Brier minus the sportsbook's Brier on the same props, and t (its size against the luck in it).
             Negative means the model was closer than the book. t between -2 and +2 is indistinguishable from chance.
  Picks      betting the model's side at the real prices: all picks, then only picks where the model's chance differs from the
             book's by at least 3 points and at least 6 points. Hit rate needs about 52.4% to break even at -110.
             ROI is profit per 1 unit risked; 'luck' is about how far chance alone moves it (2 of them either way is noise).
  Season     the same ROI split by season, because a real edge should show up in both."""
import csv
import math
import os
import sys
from collections import defaultdict

TEST, LIVE, OUT = "data/backtest_vs_book.csv", "data/graded_picks.csv", "data/model_audit.csv"
MODELS = [("b", "Model B"), ("bp", "Model B+"), ("c", "Model C"), ("d", "Model D"), ("e", "Model E"), ("f", "Model F")]
LIVE_COL = {"b": "b_book_p", "bp": "bp_book_p", "c": "c_book_p", "d": "d_book_p", "e": "e_book_p", "f": "f_book_p"}
STATS = ["pass_yds", "rush_yds", "rec_yds", "receptions"]
EDGES = [0.0, 0.03, 0.06]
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
    if not win:
        return -1.0
    return p / 100 if p > 0 else 100 / -p


def read_test():
    rows = []
    if not os.path.exists(TEST):
        return rows
    with open(TEST, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            line, act, bp = num(r.get("line")), num(r.get("actual")), num(r.get("book_p_over"))
            if line is None or act is None or bp is None or act == line:
                continue
            x = {"stat": r["stat"], "season": r.get("season") or "?", "bp": bp, "over": 1.0 if act > line else 0.0,
                 "op": price(r.get("over_price")), "up": price(r.get("under_price")), "p": {}}
            for c, _ in MODELS:
                v = num(r.get(c + "_p_over"))
                if v is not None:
                    x["p"][c] = v
            rows.append(x)
    return rows


def read_live():
    rows = []
    if not os.path.exists(LIVE):
        return rows
    with open(LIVE, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            line, act, bp = num(r.get("book_line")), num(r.get("actual")), num(r.get("book_p"))
            if line is None or act is None or bp is None or act == line:
                continue
            x = {"stat": r["stat"], "season": (r.get("gameday") or "????")[:4], "bp": bp, "over": 1.0 if act > line else 0.0,
                 "op": price(r.get("book_over_price")), "up": price(r.get("book_under_price")), "p": {}}
            for c, _ in MODELS:
                v = num(r.get(LIVE_COL[c]))
                if v is not None:
                    x["p"][c] = v
            rows.append(x)
    return rows


class T:
    def __init__(self):
        self.n = self.w = self.pn = 0
        self.pr = self.sq = 0.0

    def add(self, x, side):
        win = (x["over"] == 1.0) if side == "over" else (x["over"] == 0.0)
        self.n += 1
        self.w += win
        pr = x["op"] if side == "over" else x["up"]
        if pr is not None:
            g = payout(pr, win)
            self.pn += 1
            self.pr += g
            self.sq += g * g

    def hit(self):
        return self.w / self.n if self.n else None

    def roi(self):
        return self.pr / self.pn if self.pn else None

    def luck(self):
        if self.pn < 2:
            return None
        m = self.pr / self.pn
        return ((self.sq / self.pn - m * m) / self.pn) ** 0.5


def fmt(v, d=3, pct=False):
    if v is None:
        return "  -  "
    return ("%.1f%%" % (v * 100)) if pct else ("%+.*f" % (d, v))


def brier_vs_book(rows, c):
    d = [((x["p"][c] - x["over"]) ** 2, (x["bp"] - x["over"]) ** 2) for x in rows if c in x["p"]]
    if len(d) < 30:
        return None
    m = sum(a for a, _ in d) / len(d)
    b = sum(b for _, b in d) / len(d)
    diffs = [a - b for a, b in d]
    md = sum(diffs) / len(diffs)
    sd = (sum((v - md) ** 2 for v in diffs) / (len(diffs) - 1)) ** 0.5
    return len(d), m, b, md, (md / (sd / math.sqrt(len(d))) if sd else 0.0)


def picks(rows, c, edge):
    t = T()
    for x in rows:
        if c not in x["p"]:
            continue
        gap = x["p"][c] - x["bp"]
        if abs(gap) < edge or gap == 0:
            continue
        t.add(x, "over" if gap > 0 else "under")
    return t


def report(title, rows, tag):
    print("\n" + "=" * 100)
    print(title)
    if not rows:
        print("  No usable rows. (%s is missing or empty.)" % (TEST if tag == "test" else LIVE))
        return
    seasons = sorted({x["season"] for x in rows})
    print("  %d props with a real line. Seasons: %s. Sportsbook alone: Brier %.4f; always betting Over hits %.1f%%." % (
        len(rows), ", ".join(seasons), sum((x["bp"] - x["over"]) ** 2 for x in rows) / len(rows), 100 * sum(x["over"] for x in rows) / len(rows)))
    print("\n  %-9s %6s %8s %8s %8s %6s | %-34s | %-34s | %s" % ("Model", "props", "Brier", "book", "vs book", "t", "Picks, gap 3+ pts (n hit ROI luck)", "Picks, gap 6+ pts", "Verdict"))
    for c, name in MODELS:
        b = brier_vs_book(rows, c)
        if not b:
            continue
        n, m, bk, md, t = b
        p3, p6 = picks(rows, c, 0.03), picks(rows, c, 0.06)
        ps = lambda p: "%5d %6s %7s +/-%s" % (p.n, fmt(p.hit(), pct=True), fmt(p.roi(), 3), ("%.3f" % p.luck()) if p.luck() else "-")
        roi3, lk3 = p3.roi(), p3.luck()
        if t <= -2 and roi3 is not None and roi3 > 0:
            verdict = "adds real value"
        elif t <= -2:
            verdict = "closer than book, not yet profitable"
        elif t >= 2:
            verdict = "WORSE than the book"
        else:
            verdict = "no better than the book"
        print("  %-9s %6d %8.4f %8.4f %+8.4f %+6.1f | %-34s | %-34s | %s" % (name, n, m, bk, md, t, ps(p3), ps(p6), verdict))
        out.append({"set": tag, "model": name, "stat": "ALL", "season": "ALL", "n": n, "brier": round(m, 4), "book_brier": round(bk, 4), "diff": round(md, 4), "t": round(t, 2),
                    "picks3": p3.n, "hit3": round(p3.hit(), 4) if p3.hit() is not None else "", "roi3": round(roi3, 4) if roi3 is not None else "",
                    "picks6": p6.n, "roi6": round(p6.roi(), 4) if p6.roi() is not None else "", "verdict": verdict})
    print("\n  By stat (picks where the model differs from the book by 3+ points; hit needs ~52.4%):")
    for s in STATS:
        sub = [x for x in rows if x["stat"] == s]
        if len(sub) < 30:
            continue
        line = "  %-10s n=%-5d" % (s, len(sub))
        for c, name in MODELS:
            p = picks(sub, c, 0.03)
            if p.n >= 10:
                line += "  %s %s/%s" % (name.replace("Model ", ""), fmt(p.hit(), pct=True), fmt(p.roi(), 2))
                out.append({"set": tag, "model": name, "stat": s, "season": "ALL", "n": len(sub), "picks3": p.n, "hit3": round(p.hit(), 4), "roi3": round(p.roi(), 4) if p.roi() is not None else ""})
        print(line)
    if len(seasons) > 1:
        print("\n  By season (gap 3+ points; a real edge shows in every season):")
        for c, name in MODELS:
            line = "  %-9s" % name
            for se in seasons:
                p = picks([x for x in rows if x["season"] == se], c, 0.03)
                if p.n >= 10:
                    line += "  %s: n=%d hit %s roi %s" % (se, p.n, fmt(p.hit(), pct=True), fmt(p.roi(), 2))
                    out.append({"set": tag, "model": name, "stat": "ALL", "season": se, "picks3": p.n, "hit3": round(p.hit(), 4), "roi3": round(p.roi(), 4) if p.roi() is not None else ""})
            print(line)
    # calibration: when the best-calibrated model says X%, how often does Over hit? (pooled across all models' lean away from the book)
    print("\n  Does the model's disagreement with the book mean anything? (all models pooled)")
    print("  When a model says Over is MORE likely than the book does by ...   Over really hit   the book expected   n")
    for lo, hi in [(-1, -0.06), (-0.06, -0.03), (-0.03, 0), (0, 0.03), (0.03, 0.06), (0.06, 1)]:
        n = hit = exp = 0
        for x in rows:
            for c in x["p"]:
                g = x["p"][c] - x["bp"]
                if lo <= g < hi:
                    n += 1
                    hit += x["over"]
                    exp += x["bp"]
        if n >= 20:
            label = "%+d to %+d points" % (round(lo * 100), round(hi * 100)) if abs(lo) < 1 and hi < 1 else ("%d+ points fewer" % abs(round(hi * 100)) if hi <= 0 else "%d+ points more" % round(lo * 100))
            print("      %-22s %16.1f%% %18.1f%% %8d" % (label, 100 * hit / n, 100 * exp / n, n))
    print("  If the model's disagreements were real, 'Over really hit' would rise as the gap rises and beat 'the book expected'.")


def main():
    report("TEST: past seasons with real sportsbook lines and prices", read_test(), "test")
    report("LIVE: picks the hub saved before games and graded afterwards", read_live(), "live")
    fields = ["set", "model", "stat", "season", "n", "brier", "book_brier", "diff", "t", "picks3", "hit3", "roi3", "picks6", "roi6", "verdict"]
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
    print("\nSaved %d rows to %s." % (len(out), OUT))


if __name__ == "__main__":
    main()

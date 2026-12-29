"""Market-anchored test: does any model add something the sportsbook line does not already contain? Read-only, no packages,
no Odds API credits. Reads data/backtest_vs_book.csv (made by the real-lines test: 2024 and 2025 real lines and prices,
what happened, and each model's chance of the Over at that exact line). Writes data/stack_test.csv and prints the tables.

How it works. Start from the sportsbook's own chance of the Over (vig removed). Then fit a small correction:
    chance = sigmoid( a + b * book + c * (model - book) )         (all on the log-odds scale)
  a  = a fixed lean toward Over or Under      b = how much to trust the book's number
  c  = how much to add the model's disagreement with the book
Everything is scored on seasons the correction was NOT fitted on (fit on 2024, test on 2025, and the reverse), so a
correction that only memorised one season shows up as no better than the book.

Reading the tables:
  Brier: lower is better (0.25 = a coin flip). 'book' is the sportsbook alone; 'book fixed' is the book with only a and b
  fitted (the fair thing to beat, since it already fixes any Over lean); 'stack' adds the model.
  diff and t: stack minus 'book fixed', in Brier units, per bet; negative means the model helped. t between -2 and +2 is
  indistinguishable from chance. c near 0 means the model adds nothing; c of 0.3 would mean it adds a third of its gap.
  Profit: bets only where the stack's chance beats the real price by the stated expected profit, at the real prices."""
import csv
import math
import os
import sys
from collections import defaultdict

SRC = "data/backtest_vs_book.csv"
OUT = "data/stack_test.csv"
MODELS = [("b", "Model B"), ("bp", "Model B+"), ("c", "Model C"), ("d", "Model D"), ("e", "Model E"), ("f", "Model F")]
STATS = ["pass_yds", "rush_yds", "rec_yds", "receptions"]
RIDGE = 1.0          # gentle pull of b and c toward their defaults (b=1, c=0) so small groups do not overfit
EDGES = [0.03, 0.06]


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def price(x):
    p = num(x)
    return p if p is not None and abs(p) >= 100 else None


def logit(p):
    p = min(max(p, 0.02), 0.98)
    return math.log(p / (1 - p))


def sig(z):
    return 1 / (1 + math.exp(-max(min(z, 30), -30)))


def solve(A, b):
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(M[r][i]))
        M[i], M[piv] = M[piv], M[i]
        d = M[i][i] or 1e-9
        for j in range(i, n + 1):
            M[i][j] /= d
        for r in range(n):
            if r != i:
                f = M[r][i]
                for j in range(i, n + 1):
                    M[r][j] -= f * M[i][j]
    return [M[i][n] for i in range(n)]


def fit(X, y, prior):
    """Logistic regression by Newton steps; the ridge pulls each coefficient (not the intercept) toward 'prior'."""
    k = len(X[0])
    w = list(prior)
    w[0] = 0.0
    for _ in range(30):
        g = [0.0] * k
        H = [[0.0] * k for _ in range(k)]
        for xi, yi in zip(X, y):
            p = sig(sum(a * b for a, b in zip(w, xi)))
            r = p - yi
            for i in range(k):
                g[i] += r * xi[i]
                for j in range(k):
                    H[i][j] += p * (1 - p) * xi[i] * xi[j]
        for i in range(1, k):
            g[i] += RIDGE * (w[i] - prior[i])
            H[i][i] += RIDGE
        H[0][0] += 1e-6
        step = solve(H, g)
        w = [a - b for a, b in zip(w, step)]
        if max(abs(s) for s in step) < 1e-7:
            break
    return w


def load():
    rows = []
    if not os.path.exists(SRC):
        print("data/backtest_vs_book.csv is missing. Run 'Test models against real sportsbook lines' first.")
        sys.exit(1)
    with open(SRC, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            line, actual, bp = num(r["line"]), num(r["actual"]), num(r["book_p_over"])
            if line is None or actual is None or bp is None or actual == line:
                continue
            x = {"stat": r["stat"], "season": r.get("season", "") or "?", "bp": bp, "y": 1.0 if actual > line else 0.0,
                 "op": price(r["over_price"]), "up": price(r["under_price"]), "p": {}}
            for code, _ in MODELS:
                v = num(r.get(code + "_p_over"))
                if v is not None:
                    x["p"][code] = v
            rows.append(x)
    return rows


def payout(p):
    return p / 100 if p > 0 else 100 / -p


def folds(rows):
    seasons = sorted({r["season"] for r in rows})
    if len(seasons) >= 2:
        return seasons, "season"
    return ["a", "b"], "parity"


def out_of_sample(rows, code):
    """Returns list of (row, book_fixed_p, stack_p) with every probability produced by a fit that never saw that row."""
    rows = [r for r in rows if code is None or code in r["p"]]
    seasons, mode = folds(rows)
    res = []
    for k, s in enumerate(seasons):
        if mode == "season":
            train = [r for r in rows if r["season"] != s]
            test = [r for r in rows if r["season"] == s]
        else:
            train = [r for i, r in enumerate(rows) if i % 2 != k]
            test = [r for i, r in enumerate(rows) if i % 2 == k]
        if len(train) < 50 or not test:
            continue
        y = [r["y"] for r in train]
        wb = fit([[1.0, logit(r["bp"])] for r in train], y, [0.0, 1.0])
        ws = None
        if code:
            ws = fit([[1.0, logit(r["bp"]), logit(r["p"][code]) - logit(r["bp"])] for r in train], y, [0.0, 1.0, 0.0])
        for r in test:
            zb = logit(r["bp"])
            fixed = sig(wb[0] + wb[1] * zb)
            st = sig(ws[0] + ws[1] * zb + ws[2] * (logit(r["p"][code]) - zb)) if ws else fixed
            res.append((r, fixed, st, ws[2] if ws else 0.0))
    return res


def mean_se(vals):
    n = len(vals)
    if n < 2:
        return 0.0, 0.0
    m = sum(vals) / n
    v = sum((x - m) ** 2 for x in vals) / (n - 1)
    return m, math.sqrt(v / n)


def profit(res, edge):
    pr = []
    for r, fixed, st, c in res:
        for side in ("over", "under"):
            p_win = st if side == "over" else 1 - st
            pc = r["op"] if side == "over" else r["up"]
            if pc is None:
                continue
            ev = p_win * payout(pc) - (1 - p_win)
            if ev >= edge:
                win = r["y"] == 1.0 if side == "over" else r["y"] == 0.0
                pr.append(payout(pc) if win else -1.0)
    return pr


def main():
    rows = load()
    if not rows:
        print("No usable rows.")
        return
    seasons = sorted({r["season"] for r in rows})
    print("%d player-games with real lines. Seasons: %s. Every number below is on data the correction was not fitted on.\n" % (len(rows), ", ".join(seasons)))
    groups = [("ALL STATS", rows)] + [(s, [r for r in rows if r["stat"] == s]) for s in STATS]
    out = []
    for gname, rs in groups:
        if len(rs) < 100:
            continue
        base = out_of_sample(rs, None)
        if not base:
            continue
        book = sum((r["bp"] - r["y"]) ** 2 for r, f, s, c in base) / len(base)
        fixed = sum((f - r["y"]) ** 2 for r, f, s, c in base) / len(base)
        print("== %s: %d bets   Brier: book %.4f   book fixed %.4f" % (gname, len(base), book, fixed))
        print("   %-9s %6s %9s %7s %7s   profit if bet where stack beats the price by %s" % ("model", "n", "Brier", "diff", "t", " / ".join("%d%%" % round(e * 100) for e in EDGES)))
        txt0 = []
        for e in EDGES:
            pr = profit([(r, f, f, c) for r, f, s, c in base], e)
            if len(pr) >= 20:
                mm, ss = mean_se(pr)
                txt0.append("n=%d roi %+.1f%% (+/-%.1f)" % (len(pr), 100 * mm, 100 * ss))
            else:
                txt0.append("n=%d" % len(pr))
        print("   %-9s %6d %9.4f %7s %7s   %s" % ("book fixed", len(base), fixed, "", "", "  |  ".join(txt0)))
        for code, name in MODELS:
            res = out_of_sample(rs, code)
            if len(res) < 100:
                continue
            fx = [(f - r["y"]) ** 2 for r, f, s, c in res]
            st = [(s - r["y"]) ** 2 for r, f, s, c in res]
            diff = [a - b for a, b in zip(st, fx)]
            m, se = mean_se(diff)
            t = m / se if se else 0.0
            cs = sum(c for r, f, s, c in res) / len(res)
            txt = []
            for e in EDGES:
                pr = profit(res, e)
                if len(pr) >= 20:
                    mm, ss = mean_se(pr)
                    txt.append("n=%d roi %+.1f%% (+/-%.1f)" % (len(pr), 100 * mm, 100 * ss))
                else:
                    txt.append("n=%d" % len(pr))
            print("   %-9s %6d %9.4f %+7.4f %7.2f   %s   c=%.2f" % (name, len(res), sum(st) / len(st), m, t, "  |  ".join(txt), cs))
            out.append({"stat": gname, "model": name, "n": len(res), "brier_book": round(book, 4), "brier_book_fixed": round(fixed, 4),
                        "brier_stack": round(sum(st) / len(st), 4), "diff": round(m, 5), "t": round(t, 2), "c": round(cs, 3)})
        print()
    if out:
        with open(OUT, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(out[0]))
            w.writeheader()
            w.writerows(out)
        print("Saved %s" % OUT)
    print("\nHow to read this: if no row has t below -2 and a positive profit at every edge, public data is not adding to the book. "
          "With this many rows, one good-looking line is expected by chance; look for the same model helping in most stats.")


if __name__ == "__main__":
    main()

"""Fixes the models' overconfidence and measures how much that alone helps. Read-only apart from data/calibration.csv.
No packages, no Odds API credits. Reads data/backtest_vs_book.csv (real lines, prices, what happened, each model's chance of the Over).

For every model it fits two corrections on one season and scores them on the OTHER season (both directions, pooled), so nothing is judged on data it was fitted on:
  shrink    chance = sigmoid(alpha + beta * logit(model))                       beta near 1 = the model is honest; near 0 = it is far too sure of itself
  anchored  chance = sigmoid(a + b * logit(book) + c * (logit(model) - logit(book)))   starts from the sportsbook and adds only the part of the model that earns it
Each is compared with the raw model and with the book on the same props (Brier: lower is better; 0.2500 = coin flip).
'vs book' is the Brier difference from the book with a t value (beyond -2 = genuinely closer than the book).
It also prints a reliability table (when a model says X%, how often the Over really hits) before and after the shrink fix,
and saves the fitted numbers for every model and stat to data/calibration.csv so they can be used in the hub."""
import csv
import math
import os
import sys

SRC, OUT = "data/backtest_vs_book.csv", "data/calibration.csv"
MODELS = [("b", "Model B"), ("bp", "Model B+"), ("c", "Model C"), ("d", "Model D"), ("e", "Model E"), ("f", "Model F")]
STATS = ["pass_yds", "rush_yds", "rec_yds", "receptions"]
EPS = 0.02
out = []


def num(x):
    try:
        return float(x) if x not in ("", None) else None
    except (TypeError, ValueError):
        return None


def lg(p):
    p = min(1 - EPS, max(EPS, p))
    return math.log(p / (1 - p))


def sg(z):
    if z > 30:
        return 1.0
    if z < -30:
        return 0.0
    return 1 / (1 + math.exp(-z))


def load():
    rows = []
    if not os.path.exists(SRC):
        return rows
    with open(SRC, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            line, act, bp = num(r.get("line")), num(r.get("actual")), num(r.get("book_p_over"))
            if line is None or act is None or bp is None or act == line:
                continue
            x = {"season": r.get("season") or "?", "stat": r["stat"], "bp": bp, "y": 1.0 if act > line else 0.0, "p": {}}
            for c, _ in MODELS:
                v = num(r.get(c + "_p_over"))
                if v is not None:
                    x["p"][c] = v
            rows.append(x)
    return rows


def solve(A, b):
    n = len(b)
    M = [A[i][:] + [b[i]] for i in range(n)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(M[r][i]))
        if abs(M[piv][i]) < 1e-12:
            return None
        M[i], M[piv] = M[piv], M[i]
        for r in range(n):
            if r != i:
                f = M[r][i] / M[i][i]
                for k in range(i, n + 1):
                    M[r][k] -= f * M[i][k]
    return [M[i][n] / M[i][i] for i in range(n)]


def fit(X, y, prior, ridge=1.0):
    """Logistic regression by Newton steps; a gentle pull toward 'prior' (the honest values) keeps small groups from overfitting."""
    k = len(prior)
    w = prior[:]
    for _ in range(30):
        g = [ridge * (w[j] - prior[j]) for j in range(k)]
        H = [[ridge if i == j else 0.0 for j in range(k)] for i in range(k)]
        for xi, yi in zip(X, y):
            p = sg(sum(w[j] * xi[j] for j in range(k)))
            for i in range(k):
                g[i] += (p - yi) * xi[i]
                for j in range(k):
                    H[i][j] += p * (1 - p) * xi[i] * xi[j]
        d = solve(H, g)
        if d is None:
            break
        w = [w[j] - d[j] for j in range(k)]
        if max(abs(v) for v in d) < 1e-6:
            break
    return w


def feats_shrink(x, c):
    return [1.0, lg(x["p"][c])]


def feats_anchor(x, c):
    b = lg(x["bp"])
    return [1.0, b, lg(x["p"][c]) - b]


def brier(ps, ys):
    return sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ys)


def oos(rows, c):
    """Out-of-sample predictions for raw, shrink and anchored, plus the book, fitting on each season and predicting the other."""
    seasons = sorted({x["season"] for x in rows})
    have = [x for x in rows if c in x["p"]]
    res = {"y": [], "book": [], "raw": [], "shrink": [], "anch": []}
    params = {}
    if len(seasons) < 2:
        return None, params
    for te in seasons:
        tr = [x for x in have if x["season"] != te]
        ts = [x for x in have if x["season"] == te]
        if len(tr) < 100 or not ts:
            continue
        ws = fit([feats_shrink(x, c) for x in tr], [x["y"] for x in tr], [0.0, 1.0])
        wa = fit([feats_anchor(x, c) for x in tr], [x["y"] for x in tr], [0.0, 1.0, 0.0])
        for x in ts:
            res["y"].append(x["y"])
            res["book"].append(x["bp"])
            res["raw"].append(x["p"][c])
            res["shrink"].append(sg(sum(w * f for w, f in zip(ws, feats_shrink(x, c)))))
            res["anch"].append(sg(sum(w * f for w, f in zip(wa, feats_anchor(x, c)))))
    return (res if res["y"] else None), params


def tstat(a, b, y):
    d = [(p - t) ** 2 - (q - t) ** 2 for p, q, t in zip(a, b, y)]
    m = sum(d) / len(d)
    sd = (sum((v - m) ** 2 for v in d) / (len(d) - 1)) ** 0.5
    return m, (m / (sd / math.sqrt(len(d))) if sd else 0.0)


def main():
    rows = load()
    if not rows:
        print("data/backtest_vs_book.csv is missing or empty. Run 'Test models against real sportsbook lines' first.")
        sys.exit(1)
    print("%d props with a real line. Every score below is on the season the fix was NOT fitted on.\n" % len(rows))
    print("1) ALL STATS TOGETHER                 Brier:   raw   shrink  anchored |  book  | beta (honesty)  c (share of model kept) | anchored vs book (t)")
    for c, name in MODELS:
        r, _ = oos(rows, c)
        if not r:
            continue
        have = [x for x in rows if c in x["p"]]
        w_s = fit([feats_shrink(x, c) for x in have], [x["y"] for x in have], [0.0, 1.0])
        w_a = fit([feats_anchor(x, c) for x in have], [x["y"] for x in have], [0.0, 1.0, 0.0])
        m, t = tstat(r["anch"], r["book"], r["y"])
        print("   %-9s n=%-6d            %7.4f %7.4f %8.4f | %6.4f |   beta %5.2f           c %5.2f               | %+.4f (t %+.1f)" % (
            name, len(r["y"]), brier(r["raw"], r["y"]), brier(r["shrink"], r["y"]), brier(r["anch"], r["y"]), brier(r["book"], r["y"]), w_s[1], w_a[2], m, t))
        out.append({"model": name, "stat": "ALL", "n": len(have), "alpha": round(w_s[0], 4), "beta": round(w_s[1], 4), "a": round(w_a[0], 4), "b": round(w_a[1], 4), "c": round(w_a[2], 4),
                    "brier_raw": round(brier(r["raw"], r["y"]), 4), "brier_shrunk": round(brier(r["shrink"], r["y"]), 4), "brier_anchored": round(brier(r["anch"], r["y"]), 4), "brier_book": round(brier(r["book"], r["y"]), 4)})
    print("\n2) BY STAT (anchored Brier vs the book; negative = closer than the book)")
    for s in STATS:
        sub = [x for x in rows if x["stat"] == s]
        if len(sub) < 200:
            continue
        line = "   %-10s n=%-5d" % (s, len(sub))
        for c, name in MODELS:
            r, _ = oos(sub, c)
            if not r:
                continue
            m, t = tstat(r["anch"], r["book"], r["y"])
            line += "  %s %+.4f(t%+.1f)" % (name.replace("Model ", ""), m, t)
            have = [x for x in sub if c in x["p"]]
            w_s = fit([feats_shrink(x, c) for x in have], [x["y"] for x in have], [0.0, 1.0])
            w_a = fit([feats_anchor(x, c) for x in have], [x["y"] for x in have], [0.0, 1.0, 0.0])
            out.append({"model": name, "stat": s, "n": len(have), "alpha": round(w_s[0], 4), "beta": round(w_s[1], 4), "a": round(w_a[0], 4), "b": round(w_a[1], 4), "c": round(w_a[2], 4),
                        "brier_raw": round(brier(r["raw"], r["y"]), 4), "brier_shrunk": round(brier(r["shrink"], r["y"]), 4), "brier_anchored": round(brier(r["anch"], r["y"]), 4), "brier_book": round(brier(r["book"], r["y"]), 4)})
        print(line)
    print("\n3) RELIABILITY: when the models say X% for the Over, how often does it really happen? (all models pooled; the fix is the shrink correction)")
    print("   model says      n      Over really hit   fixed model says")
    bins = [(0, .30), (.30, .40), (.40, .45), (.45, .50), (.50, .55), (.55, .60), (.60, .70), (.70, 1.01)]
    acc = {b: [0, 0.0, 0.0, 0.0] for b in bins}
    for c, _ in MODELS:
        r, _ = oos(rows, c)
        if not r:
            continue
        for p, q, y in zip(r["raw"], r["shrink"], r["y"]):
            for b in bins:
                if b[0] <= p < b[1]:
                    a = acc[b]
                    a[0] += 1
                    a[1] += p
                    a[2] += y
                    a[3] += q
    for b in bins:
        n, sp, sy, sq = acc[b]
        if n >= 50:
            print("   %4.0f%% to %3.0f%% %7d       %5.1f%%             %5.1f%%   (model average %4.1f%%)" % (b[0] * 100, min(b[1], 1) * 100, n, 100 * sy / n, 100 * sq / n, 100 * sp / n))
    print("\nReading it: if 'raw' is much worse than the book, 'shrink' closes most of that gap, and 'anchored' lands at about the book's score, then the models were overconfident")
    print("and carry little extra information. 'anchored' is the honest version to build on: any new information should be tested for whether it beats it.")
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["model", "stat", "n", "alpha", "beta", "a", "b", "c", "brier_raw", "brier_shrunk", "brier_anchored", "brier_book"])
        w.writeheader()
        w.writerows(out)
    print("Saved %d rows to %s." % (len(out), OUT))


if __name__ == "__main__":
    main()

"""Compares the models on picks that have really been played. Read-only: it prints a report and writes data/live_model_check.csv.

Uses data/graded_picks.csv: every saved prop that has a sportsbook line and a result (a result exactly on the line is skipped).
To keep it fair, every comparison uses only the props where ALL models gave a number.

How to read it:
  score  = Brier score, the average squared miss of the model's chance of an Over. Lower is better. A model that always
           said 50% would score 0.2500.
  pair   = model X minus model Y on the same props. Negative means X was better. 't' is the difference divided by its
           uncertainty; anything between -2 and +2 is within the noise of a small sample.
  lean   = a pick where the model's chance is 55% or more (Over) or 45% or less (Under). Units assume a -110 price."""
import csv
import math
import os

GRADED = "data/graded_picks.csv"
OUT = "data/live_model_check.csv"
STATS = ["pass_yds", "completions", "pass_tds", "rush_yds", "carries", "receptions", "rec_yds"]
MODELS = [("Model B", "b_book_p"), ("Model B+", "bp_book_p"), ("Model C", "c_book_p"), ("Model D", "d_book_p"),
          ("Model E", "e_book_p"), ("Model F", "f_book_p")]
PAIRS = [("Model F", "Model B+"), ("Model F", "Model E"), ("Model F", "Model B"), ("Model E", "Model B"),
         ("Model B+", "Model B"), ("Model C", "Model B"), ("Model D", "Model B")]
WIN = 100 / 110
rows_out = []


def num(v):
    try:
        return float(v) if v not in ("", None) else None
    except (TypeError, ValueError):
        return None


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def out(section, **kw):
    r = {"section": section}
    r.update(kw)
    rows_out.append(r)


def load():
    if not os.path.exists(GRADED):
        return []
    res = []
    with open(GRADED, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("stat") not in STATS:
                continue
            line, act = num(r.get("book_line")), num(r.get("actual"))
            if line is None or act is None or act == line:
                continue
            p = {n: num(r.get(c)) for n, c in MODELS}
            if any(v is None for v in p.values()):
                continue
            res.append({"stat": r["stat"], "day": r["gameday"], "over": 1.0 if act > line else 0.0, "p": p})
    return res


def brier(rows, m):
    return mean([(r["p"][m] - r["over"]) ** 2 for r in rows])


def paired(rows, x, y):
    d = [(r["p"][x] - r["over"]) ** 2 - (r["p"][y] - r["over"]) ** 2 for r in rows]
    n = len(d)
    if n < 20:
        return None, None
    m = sum(d) / n
    var = sum((v - m) ** 2 for v in d) / (n - 1)
    se = math.sqrt(var / n) if var > 0 else 0.0
    return m, (m / se if se else 0.0)


def leans(rows, m):
    w = l = 0
    for r in rows:
        p = r["p"][m]
        if p >= 0.55:
            pick_over = True
        elif p <= 0.45:
            pick_over = False
        else:
            continue
        if (r["over"] == 1.0) == pick_over:
            w += 1
        else:
            l += 1
    return w, l, w * WIN - l


def main():
    rows = load()
    print("Played props with a real line where every model has a number: %d" % len(rows))
    if len(rows) < 30:
        print("Not enough played picks yet. Check again in a week or two.")
        return
    days = sorted({r["day"] for r in rows})
    print("Games from %s to %s (%d game days)" % (days[0], days[-1], len(days)))
    print("Overs that really hit: %.1f%%" % (100 * mean([r["over"] for r in rows])))

    print("\n=== 1. Overall score and clear picks, all stats ===")
    print("%-9s %7s %9s %12s %9s" % ("Model", "n", "Score", "Clear picks", "Units"))
    for m, _ in MODELS:
        w, l, u = leans(rows, m)
        s = brier(rows, m)
        print("%-9s %7d %9.4f %5d-%-5d %2s %+9.2f" % (m, len(rows), s, w, l, "", u))
        out("overall", model=m, n=len(rows), brier=round(s, 4), lean_w=w, lean_l=l, units=round(u, 2))

    print("\n=== 2. Score by stat (lower is better, * marks the best model for that stat) ===")
    head = "%-12s %5s" % ("Stat", "n") + "".join(" %8s" % m.replace("Model ", "") for m, _ in MODELS)
    print(head)
    for st in STATS:
        sub = [r for r in rows if r["stat"] == st]
        if len(sub) < 20:
            continue
        sc = {m: brier(sub, m) for m, _ in MODELS}
        best = min(sc, key=sc.get)
        line = "%-12s %5d" % (st, len(sub)) + "".join(" %7.4f%s" % (sc[m], "*" if m == best else " ") for m, _ in MODELS)
        print(line)
        for m, _ in MODELS:
            out("by_stat", stat=st, model=m, n=len(sub), brier=round(sc[m], 4))

    print("\n=== 3. Head to head on the same props (negative = first model better) ===")
    print("%-22s %-12s %5s %10s %7s" % ("Pair", "Where", "n", "Difference", "t"))
    for x, y in PAIRS:
        for where, sub in [("all stats", rows)] + [(st, [r for r in rows if r["stat"] == st]) for st in ("pass_yds", "rush_yds", "receptions", "rec_yds")]:
            d, t = paired(sub, x, y)
            if d is None:
                continue
            flag = "  <- clear" if abs(t) >= 2 else ""
            print("%-22s %-12s %5d %+10.4f %+7.1f%s" % (x + " vs " + y.replace("Model ", ""), where, len(sub), d, t, flag))
            out("pair", model_x=x, model_y=y, where=where, n=len(sub), diff=round(d, 4), t=round(t, 2))

    print("\n=== 4. Passing yards: clear picks by model ===")
    pys = [r for r in rows if r["stat"] == "pass_yds"]
    if len(pys) >= 20:
        print("n = %d props" % len(pys))
        for m, _ in MODELS:
            w, l, u = leans(pys, m)
            print("  %-9s %3d-%-3d %+7.2f units" % (m, w, l, u))
            out("pass_yds_leans", model=m, lean_w=w, lean_l=l, units=round(u, 2))
    else:
        print("Fewer than 20 played passing-yard props so far.")

    print("\n=== Plain reading ===")
    for x, y in PAIRS[:3]:
        d, t = paired(rows, x, y)
        if d is None:
            continue
        if abs(t) < 2:
            print("- %s vs %s: no real difference yet (%+.4f, t %+.1f)." % (x, y, d, t))
        else:
            print("- %s is %s than %s (%+.4f, t %+.1f)." % (x, "better" if d < 0 else "worse", y, d, t))
    for x in ("Model C", "Model D"):
        d, t = paired(rows, x, "Model B")
        if d is not None:
            print("- %s vs Model B: %s (%+.4f, t %+.1f). %s" % (x, "no real difference yet" if abs(t) < 2 else ("better" if d < 0 else "worse"), d, t,
                  "Nothing here argues for dropping it yet." if (d < 0 or abs(t) < 2) else "This is a reason to drop it if it keeps up."))

    os.makedirs("data", exist_ok=True)
    cols = ["section", "stat", "where", "model", "model_x", "model_y", "n", "brier", "diff", "t", "lean_w", "lean_l", "units"]
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows_out:
            w.writerow({c: r.get(c, "") for c in cols})
    print("\nSaved %s" % OUT)


main()

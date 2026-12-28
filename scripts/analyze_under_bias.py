"""Checks whether the models lean too much toward Unders. Read-only: it only prints a report and writes one CSV.

Uses data/graded_picks.csv (picks that have been played) and data/pick_history.csv (everything saved, including the
upcoming games). Writes data/under_bias_analysis.csv.

Questions it answers:
 1. How often does each model say Under, and how often did the Over really hit?
 2. Are the models' projected numbers too low compared with what players actually did?
 3. When a model leans Under (or Over) clearly, how often is it right?
 4. Was the day-by-day mix of Under picks lopsided, and did lopsided days lose more?
 5. For the upcoming games: how lopsided is the slate right now?
 6. What correction factor per stat would remove the bias (projection x factor)?"""
import csv
import os
from datetime import datetime, timedelta, timezone

GRADED = "data/graded_picks.csv"
HISTORY = "data/pick_history.csv"
OUT = "data/under_bias_analysis.csv"
LINE_STATS = ["pass_yds", "completions", "pass_tds", "rush_yds", "carries", "receptions", "rec_yds"]
# name, probability at the sportsbook's line, projected number
MODELS = [("Model B", "b_book_p", "b_mean"), ("Model B+", "bp_book_p", None), ("Model C", "c_book_p", "c_mean"),
          ("Model D", "d_book_p", "d_mean"), ("Model E", "e_book_p", "e_mean"), ("Model F", "f_book_p", "f_mean")]
HIST_P = {"Model B": "b_p_at_book", "Model B+": "bp_p_at_book", "Model C": "c_p_at_book", "Model D": "d_p_at_book",
          "Model E": "e_p_at_book", "Model F": "f_p_at_book"}
rows_out = []


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(v):
    try:
        return float(v) if v not in ("", None) else None
    except (TypeError, ValueError):
        return None


def pct(x):
    return "n/a" if x is None else "%.1f%%" % (100 * x)


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def out(section, label, **kw):
    r = {"section": section, "label": label}
    r.update(kw)
    rows_out.append(r)


def graded_rows():
    """Props with a sportsbook line and a real result (landing exactly on the line is skipped)."""
    res = []
    for r in read(GRADED):
        if r.get("stat") not in LINE_STATS:
            continue
        line, act = num(r.get("book_line")), num(r.get("actual"))
        if line is None or act is None or act == line:
            continue
        r["_line"], r["_act"], r["_over"] = line, act, 1.0 if act > line else 0.0
        res.append(r)
    return res


def main():
    g = graded_rows()
    print("Graded props with a real sportsbook line: %d" % len(g))
    if not g:
        print("Nothing to check yet.")
        return
    days = sorted({r["gameday"] for r in g})
    print("Games from %s to %s" % (days[0], days[-1]))
    base = mean([r["_over"] for r in g])
    print("Overs that really hit, all props: %s (the market is built so this sits near 50%%)" % pct(base))

    print("\n=== 1. How often each model says Under, and how often Over hit ===")
    print("%-11s %6s %12s %12s %12s %14s" % ("Model", "n", "Says Under", "Avg chance", "Over hit", "Gap (pts)"))
    for name, pk, mk in MODELS:
        pr = [(num(r.get(pk)), r["_over"]) for r in g if num(r.get(pk)) is not None]
        if len(pr) < 30:
            continue
        under = sum(1 for p, o in pr if p < 0.5) / len(pr)
        ap, ao = mean([p for p, o in pr]), mean([o for p, o in pr])
        print("%-11s %6d %12s %12s %12s %+13.1f" % (name, len(pr), pct(under), pct(ap), pct(ao), 100 * (ap - ao)))
        out("1 lean", name, n=len(pr), says_under=round(under, 4), avg_p_over=round(ap, 4), actual_over=round(ao, 4))
    bp = [(num(r.get("book_p")), r["_over"]) for r in g if num(r.get("book_p")) is not None]
    if bp:
        print("%-11s %6d %12s %12s %12s %+13.1f" % ("Sportsbook", len(bp), pct(sum(1 for p, o in bp if p < 0.5) / len(bp)),
                                                    pct(mean([p for p, o in bp])), pct(mean([o for p, o in bp])),
                                                    100 * (mean([p for p, o in bp]) - mean([o for p, o in bp]))))
    print("Gap = the model's average chance of Over minus how often Over really hit.")
    print("A negative gap means the model is too pessimistic, which shows up as too many Under picks.")

    print("\n=== 2. Projected number vs what players actually did (by stat) ===")
    print("%-11s %-12s %5s %9s %9s %9s %9s" % ("Model", "Stat", "n", "Line avg", "Proj avg", "Actual", "Actual/Proj"))
    factors = {}
    for name, pk, mk in MODELS:
        if not mk:
            continue
        for st in LINE_STATS:
            sub = [r for r in g if r["stat"] == st and num(r.get(mk)) is not None and num(r.get(mk)) > 0]
            if len(sub) < 25:
                continue
            la = mean([r["_line"] for r in sub])
            pa = mean([num(r[mk]) for r in sub])
            aa = mean([r["_act"] for r in sub])
            fac = aa / pa if pa else None
            factors[(name, st)] = (fac, len(sub))
            print("%-11s %-12s %5d %9.2f %9.2f %9.2f %9.3f" % (name, st, len(sub), la, pa, aa, fac or 0))
            out("2 projection", name + " " + st, n=len(sub), avg_line=round(la, 3), avg_projection=round(pa, 3),
                avg_actual=round(aa, 3), correction_factor=round(fac, 4) if fac else "")
    print("Actual/Proj above 1.00 means the model projects too low (it will lean Under too often).")

    print("\n=== 3. When a model leans clearly, how often is it right? ===")
    print("%-11s %-16s %6s %10s" % ("Model", "Clear lean", "n", "Right"))
    for name, pk, mk in MODELS:
        pr = [(num(r.get(pk)), r["_over"]) for r in g if num(r.get(pk)) is not None]
        if len(pr) < 30:
            continue
        for label, test, win in (("Under (<=40%)", lambda p: p <= 0.40, lambda o: o == 0.0),
                                 ("Over (>=60%)", lambda p: p >= 0.60, lambda o: o == 1.0)):
            sub = [(p, o) for p, o in pr if test(p)]
            if len(sub) < 10:
                continue
            right = sum(1 for p, o in sub if win(o)) / len(sub)
            print("%-11s %-16s %6d %10s" % (name, label, len(sub), pct(right)))
            out("3 clear lean", name + " " + label, n=len(sub), right=round(right, 4))

    print("\n=== 4. Day by day (Model B+ if present, otherwise Model F): share of Under leans, and how the Unders did ===")
    key = "bp_book_p" if sum(1 for r in g if num(r.get("bp_book_p")) is not None) > 30 else "f_book_p"
    print("%-11s %5s %12s %14s %14s" % ("Game day", "n", "Under leans", "Unders hit", "Overs hit"))
    for d in days:
        sub = [(num(r.get(key)), r["_over"]) for r in g if r["gameday"] == d and num(r.get(key)) is not None]
        lean_u = [(p, o) for p, o in sub if p <= 0.45]
        lean_o = [(p, o) for p, o in sub if p >= 0.55]
        if len(sub) < 10:
            continue
        uh = pct(sum(1 for p, o in lean_u if o == 0.0) / len(lean_u)) if lean_u else "n/a"
        oh = pct(sum(1 for p, o in lean_o if o == 1.0) / len(lean_o)) if lean_o else "n/a"
        print("%-11s %5d %12s %14s %14s" % (d, len(sub), pct(len(lean_u) / len(sub)), uh + " (%d)" % len(lean_u), oh + " (%d)" % len(lean_o)))
        out("4 by day", d, n=len(sub), under_leans=len(lean_u), over_leans=len(lean_o))

    print("\n=== 5. The upcoming slate (latest saved picks) ===")
    hist = read(HISTORY)
    today = (datetime.now(timezone.utc) - timedelta(hours=5)).strftime("%Y-%m-%d")
    graded_days = set(days)
    up = [r for r in hist if (r.get("gameday") or "") >= today and r.get("gameday") not in graded_days]
    if up:
        latest = max(r["saved_on"] for r in up)
        up = [r for r in up if r["saved_on"] == latest and num(r.get("book_line")) is not None and r.get("stat") in LINE_STATS]
    print("Upcoming props with a sportsbook line: %d" % len(up))
    if up:
        up_days = sorted({r["gameday"] for r in up})
        print("Game days: %s" % ", ".join(up_days))
        print("%-11s %6s %12s %16s" % ("Model", "n", "Says Under", "Clear Under 40%-"))
        for name, pk, mk in MODELS:
            col = HIST_P[name]
            ps = [num(r.get(col)) for r in up if num(r.get(col)) is not None]
            if len(ps) < 10:
                continue
            print("%-11s %6d %12s %16s" % (name, len(ps), pct(sum(1 for p in ps if p < 0.5) / len(ps)),
                                           "%d of %d" % (sum(1 for p in ps if p <= 0.40), len(ps))))
            out("5 upcoming", name, n=len(ps), says_under=round(sum(1 for p in ps if p < 0.5) / len(ps), 4))
        col = HIST_P["Model B+"]
        ps = [(num(r.get(col)), num(r.get("book_p_over"))) for r in up if num(r.get(col)) is not None and num(r.get("book_p_over")) is not None]
        big = [(p, b) for p, b in ps if abs(p - b) >= 0.08]
        if big:
            bu = sum(1 for p, b in big if p < b)
            print("Model B+ picks that differ from the book by 8+ points: %d, of which Under: %d (%s)" % (len(big), bu, pct(bu / len(big))))
        print("By stat, Model B+ average projection vs the line (negative = leaning Under):")
        for st in LINE_STATS:
            sub = [(num(r.get("bp_p_at_book")), num(r.get("book_p_over"))) for r in up if r["stat"] == st and num(r.get("bp_p_at_book")) is not None and num(r.get("book_p_over")) is not None]
            if len(sub) >= 5:
                print("  %-12s n=%3d avg model chance of Over %s vs book %s" % (st, len(sub), pct(mean([p for p, b in sub])), pct(mean([b for p, b in sub]))))
    else:
        print("No saved upcoming picks found.")

    print("\n=== 6. Suggested correction (projection x factor), where the sample is big enough ===")
    shown = 0
    for (name, st), (fac, n) in sorted(factors.items()):
        if n >= 40 and fac and abs(fac - 1) >= 0.03:
            print("  %-9s %-12s x %.3f  (n=%d)" % (name, st, fac, n))
            shown += 1
    if not shown:
        print("  No stat is off by 3% or more with enough games behind it.")
    keys = sorted({k for r in rows_out for k in r})
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows_out)
    print("\nSaved %s" % OUT)


if __name__ == "__main__":
    main()

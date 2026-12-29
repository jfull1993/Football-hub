"""Builds last week's read-out (Tuesday to Monday) from data/graded_picks.csv and writes weekly_readout.md.
Nothing personal is used: this only looks at the models' saved picks and how they did."""
import csv, datetime as dt, sys

WIN = 100 / 110
MODELS = [("Model B+", "bp_book_p"), ("Model B", "b_book_p"), ("Model C", "c_book_p"),
          ("Model D", "d_book_p"), ("Model E", "e_book_p"), ("Model F", "f_book_p")]
STATS = {"pass_yds": "Pass yds", "completions": "Completions", "pass_tds": "Pass TDs", "rush_yds": "Rush yds",
         "carries": "Carries", "receptions": "Receptions", "rec_yds": "Rec yds"}
THR = 0.05

def num(v):
    try:
        return float(v) if v not in ("", None) else None
    except ValueError:
        return None

def week_start(d):
    return d - dt.timedelta(days=(d.weekday() - 1) % 7)   # Tuesday on or before d

def picks(rows, col, lo, hi):
    out = []
    for r in rows:
        day = r["gameday"]
        if not (lo <= day <= hi):
            continue
        p, line, act = num(r.get(col)), num(r.get("book_line")), num(r.get("actual"))
        if p is None or line is None or act is None or r.get("stat") not in STATS:
            continue
        side = "Over" if p >= 0.5 + THR else "Under" if p <= 0.5 - THR else None
        if not side:
            continue
        res = "push" if act == line else ("win" if (side == "Over") == (act > line) else "loss")
        out.append({"day": day, "stat": r["stat"], "side": side, "res": res, "name": r["name"],
                    "line": line, "act": act, "conf": p if side == "Over" else 1 - p})
    return out

def agg(l):
    w = sum(x["res"] == "win" for x in l); n = sum(x["res"] == "loss" for x in l)
    return w, n, sum(x["res"] == "push" for x in l), w * WIN - n

def cells(l):
    w, n, pu, u = agg(l)
    hit = f"{100*w/(w+n):.0f}%" if w + n else "-"
    return f"{w}-{n}" + (f"-{pu}" if pu else ""), hit, f"{u:+.2f}"

def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(r) + " |" for r in rows])

def main():
    rows = list(csv.DictReader(open("data/graded_picks.csv", encoding="utf-8")))
    today = dt.date.today()
    ws = week_start(today) - dt.timedelta(days=7)
    we = ws + dt.timedelta(days=6)
    lo, hi = ws.isoformat(), we.isoformat()
    label = f"{ws:%b %d} - {we:%b %d}"
    L = [f"## Weekly read-out: {label}", "",
         "Every clear lean (55%+ or 45%-) the models suggested for last week's games, and how it did. "
         "Profit is in units at the usual -110 price (real prices are not saved with picks), so it is a guide. "
         "Picks in the same game tend to win or lose together, so judge a model over many weeks, not one.", ""]
    main_p = picks(rows, "bp_book_p", lo, hi)
    if not main_p:
        L.append("No graded picks for this week yet. Grading may not have run, or the games have no sportsbook lines saved.")
    else:
        rec, hit, un = cells(main_p)
        L += [f"### Model B+ (main model): {rec}, {hit} hit rate, {un} units", ""]
        by_side = [[s + "s"] + list(cells([x for x in main_p if x["side"] == s])) for s in ("Over", "Under")]
        L += ["**Overs and Unders**", "", table(["Side", "Record", "Hit rate", "Units"], by_side), ""]
        by_stat = [[STATS[s]] + list(cells([x for x in main_p if x["stat"] == s])) for s in STATS if any(x["stat"] == s for x in main_p)]
        L += ["**By stat**", "", table(["Stat", "Record", "Hit rate", "Units"], by_stat), ""]
        days = sorted({x["day"] for x in main_p})
        by_day = [[dt.date.fromisoformat(d).strftime("%a %b %d")] + list(cells([x for x in main_p if x["day"] == d])) for d in days]
        L += ["**By day**", "", table(["Day", "Record", "Hit rate", "Units"], by_day), ""]
        allm = [[name] + list(cells(picks(rows, col, lo, hi))) for name, col in MODELS]
        L += ["**All models, same week**", "", table(["Model", "Record", "Hit rate", "Units"], allm), ""]
        best = sorted(main_p, key=lambda x: -x["conf"])[:10]
        L += ["**Ten strongest B+ picks**", "", table(["Player", "Stat", "Pick", "Line", "Actual", "Result"],
              [[x["name"], STATS[x["stat"]], f"{x['side']} {100*x['conf']:.0f}%", f"{x['line']:g}", f"{x['act']:g}", x["res"].title()] for x in best]), ""]
    # last 6 weeks trend for B+
    trend = []
    for k in range(1, 7):
        s = week_start(today) - dt.timedelta(days=7 * k)
        l = picks(rows, "bp_book_p", s.isoformat(), (s + dt.timedelta(days=6)).isoformat())
        if l:
            o = cells([x for x in l if x["side"] == "Over"]); u = cells([x for x in l if x["side"] == "Under"])
            trend.append([f"{s:%b %d}", *cells(l), f"{o[0]} ({o[2]})", f"{u[0]} ({u[2]})"])
    if trend:
        L += ["**Last weeks, Model B+**", "", table(["Week of", "Record", "Hit rate", "Units", "Overs", "Unders"], trend), ""]
    L.append("Full detail with filters: the Weekly page on your site.")
    open("weekly_readout.md", "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))

main()

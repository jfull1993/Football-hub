"""Team points model: predicts each game's margin, total points and each team's points, and tests them against the betting lines.

Reuses the ratings, EPA and quarterback tracking from the team winner model (fetch_model_win.py). Two models:
  Model P   ratings, recent scoring, rest, EPA and quarterbacks (no betting lines)
  Model P+  starts from the betting line and learns only the small correction our data supports (held close to the line)
Every backtest prediction uses only games played before that game (2015 to now). Each model is compared with the
market's own numbers (the point spread, the game total, and the team points they imply) and called better, same or
worse once luck is accounted for. Writes:
  data/pts_backtest.csv   how each model did on games it had not seen, for margin, total and team points
  data/pts_upcoming.csv   upcoming games: market numbers, model numbers, and the typical miss size for each
If anything goes wrong the build does not fail; the files are just left as they were.
"""
import csv
import io
import math
import os
import sys
import warnings
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import fetch_model_win as fw
from fetch_splits import GAMES_URL, current_season, norm_team, to_float

warnings.filterwarnings("ignore")

FIRST_SEASON, TEST_FROM = fw.FIRST_SEASON, fw.TEST_FROM
MARGIN_PTS = 0.25      # squared points better than the market that is worth acting on
Z_CUT = 1.64
DAMP = 4000.0          # how strongly Model P+ is held to the betting line (bigger = stays closer to it)
EDGE_PTS = 1.5         # how far the model must disagree with the line before we count its pick
OUT_BACK, OUT_UP = "data/pts_backtest.csv", "data/pts_upcoming.csv"
MODELS = ["Market", "Model P", "Model P+"]
TARGETS = ["margin", "total", "team points"]


def add_totals(games):
    text = fw.get(GAMES_URL).decode("utf-8")
    tot = {}
    for r in csv.DictReader(io.StringIO(text)):
        tot[r.get("game_id", "")] = to_float(r.get("total_line"))
    for g in games:
        g["total"] = tot.get(g["id"])


def total_feats(st, g, qbs=None):
    h, a = g["home"], g["away"]
    pf8 = st.recent(h, 8)[1] + st.recent(a, 8)[1]
    pa8 = st.recent(h, 8)[2] + st.recent(a, 8)[2]
    pf16 = st.recent(h, 16)[1] + st.recent(a, 16)[1]
    pa16 = st.recent(h, 16)[2] + st.recent(a, 16)[2]
    off8 = st.epa_rate(st.off[h], 8) + st.epa_rate(st.off[a], 8)
    def8 = st.epa_rate(st.dfn[h], 8) + st.epa_rate(st.dfn[a], 8)
    qh, qa = qbs if qbs else (None, None)
    if qh is None:
        qh = st.qb_rating(g.get("hqb"))
    if qa is None:
        qa = st.qb_rating(g.get("aqb"))
    return [pf8, pa8, pf16, pa16, off8, def8, qh + qa, 0.0 if g["neutral"] else 1.0]


def fit(X, y, alpha=300.0):
    m = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
    m.fit(np.array(X), np.array(y))
    return m


def pred(m, x):
    return float(m.predict(np.array([x]))[0])


def score(rows):
    """rows: dicts with actual values and each model's margin/total predictions. Returns per (model, target) results."""
    out = []
    for name in MODELS:
        for tg in TARGETS:
            e, mk = [], []
            hits = [0, 0]
            for r in rows:
                if r.get(name) is None:
                    continue
                if tg == "margin":
                    p, m, y = r[name][0], r["Market"][0], r["y_margin"]
                    e.append((p - y) ** 2); mk.append((m - y) ** 2)
                    if abs(p - m) >= EDGE_PTS and y != m:
                        hits[1] += 1; hits[0] += 1 if (y > m) == (p > m) else 0
                elif tg == "total":
                    p, m, y = r[name][1], r["Market"][1], r["y_total"]
                    e.append((p - y) ** 2); mk.append((m - y) ** 2)
                    if abs(p - m) >= EDGE_PTS and y != m:
                        hits[1] += 1; hits[0] += 1 if (y > m) == (p > m) else 0
                else:
                    pm, pt = r[name]; mm, mt = r["Market"]
                    ph, pa = (pt + pm) / 2, (pt - pm) / 2
                    mh, ma = (mt + mm) / 2, (mt - mm) / 2
                    e.append(((ph - r["y_home"]) ** 2 + (pa - r["y_away"]) ** 2) / 2)
                    mk.append(((mh - r["y_home"]) ** 2 + (ma - r["y_away"]) ** 2) / 2)
            if not e:
                continue
            d = np.array(e) - np.array(mk)
            out.append({"model": name, "target": tg, "n": len(e), "mse": float(np.mean(e)), "diff": float(np.mean(d)),
                        "se": float(np.std(d, ddof=1) / math.sqrt(len(d))) if len(d) > 2 else 0.0,
                        "hit_n": hits[1], "hit_rate": (hits[0] / hits[1]) if hits[1] else None})
    return out


def main():
    games = fw.load_games()
    if not games:
        print("no games loaded; leaving files as they were")
        return
    add_totals(games)
    this_season = current_season()
    ts = fw.load_team_stats(range(FIRST_SEASON, this_season + 1))
    print(f"EPA stats for {len(ts)} team-games" + ("" if ts else " (none loaded, so there is no EPA or quarterback information)"))
    st = fw.State()
    hist, upcoming = [], []
    for g in games:
        st.new_season(g["season"])
        if g["played"]:
            sh, sa = ts.get((g["season"], g["week"], g["home"])), ts.get((g["season"], g["week"], g["away"]))
            g["hqb"], g["aqb"] = (sh or {}).get("qb"), (sa or {}).get("qb")
            _, x, _ = st.features(g)
            hist.append({"g": g, "x": x, "t": total_feats(st, g)})
            st.update(g, ts)
        elif g["season"] == this_season:
            upcoming.append(g)
    print(f"{len(hist)} played games since {FIRST_SEASON}; {len(upcoming)} unplayed games this season")
    for r in hist:
        g = r["g"]
        r["ym"], r["yt"] = g["hs"] - g["as"], g["hs"] + g["as"]
        r["line"] = g["spread"] is not None and g["total"] is not None

    blocks = defaultdict(list)
    for i, r in enumerate(hist):
        if r["g"]["season"] >= TEST_FROM:
            blocks[(r["g"]["season"], r["g"]["week"])].append(i)
    scored = []
    for key in sorted(blocks):
        first = blocks[key][0]
        train = [r for r in hist[:first] if r["g"]["season"] > FIRST_SEASON]
        if len(train) < 800:
            continue
        lt = [r for r in train if r["line"]]
        mpm = fit([r["x"] for r in train], [r["ym"] for r in train])
        mpt = fit([r["t"] for r in train], [r["yt"] for r in train])
        mqm = fit([r["x"] for r in lt], [r["ym"] - r["g"]["spread"] for r in lt], DAMP) if len(lt) > 800 else None
        mqt = fit([r["t"] for r in lt], [r["yt"] - r["g"]["total"] for r in lt], DAMP) if len(lt) > 800 else None
        for i in blocks[key]:
            r = hist[i]
            if not r["line"]:
                continue          # judge only games with lines, so every model is scored on the same games
            g = r["g"]
            row = {"season": g["season"], "y_margin": r["ym"], "y_total": r["yt"], "y_home": g["hs"], "y_away": g["as"],
                   "Market": (g["spread"], g["total"]),
                   "Model P": (pred(mpm, r["x"]), pred(mpt, r["t"])),
                   "Model P+": (g["spread"] + pred(mqm, r["x"]), g["total"] + pred(mqt, r["t"])) if mqm and mqt else None}
            scored.append(row)
    results = score(scored)
    os.makedirs("data", exist_ok=True)
    tested = f"{TEST_FROM}-{this_season} seasons, {len(scored)} games with betting lines"
    sd = {}
    with open(OUT_BACK, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "target", "n", "rmse", "mse_vs_market", "std_error", "verdict", "beats_market", "big_disagreements", "hit_rate", "tested"])
        for r in results:
            if r["model"] == "Market":
                verdict = "baseline"
            elif r["se"] > 0 and r["diff"] < -MARGIN_PTS and r["diff"] / r["se"] < -Z_CUT:
                verdict = "better"
            elif r["se"] > 0 and r["diff"] / r["se"] > Z_CUT:
                verdict = "worse"
            else:
                verdict = "same"
            if r["model"] == "Model P+" or (r["model"] == "Market" and r["target"] not in sd):
                sd[r["target"]] = math.sqrt(r["mse"]) if r["model"] == "Model P+" else sd.get(r["target"], math.sqrt(r["mse"]))
            hr = "" if r["hit_rate"] is None else f"{r['hit_rate']:.4f}"
            w.writerow([r["model"], r["target"], r["n"], f"{math.sqrt(r['mse']):.3f}", f"{r['diff']:+.4f}", f"{r['se']:.4f}", verdict,
                        "Y" if verdict == "better" else "N", r["hit_n"], hr, tested])
            print(f"  {r['model']:9} {r['target']:11} n={r['n']} rmse {math.sqrt(r['mse']):.2f} (vs market {r['diff']:+.3f} +/- {r['se']:.3f}) {verdict}"
                  + ("" if r["hit_rate"] is None else f" | picks {r['hit_n']} games, right {r['hit_rate']:.1%}"))

    # this week's numbers: fit on every played game, then predict the unplayed ones
    train = [r for r in hist if r["g"]["season"] > FIRST_SEASON]
    lt = [r for r in train if r["line"]]
    mpm = fit([r["x"] for r in train], [r["ym"] for r in train])
    mpt = fit([r["t"] for r in train], [r["yt"] for r in train])
    mqm = fit([r["x"] for r in lt], [r["ym"] - r["g"]["spread"] for r in lt], DAMP)
    mqt = fit([r["t"] for r in lt], [r["yt"] - r["g"]["total"] for r in lt], DAMP)
    live = {}
    try:
        for c in csv.DictReader(open("data/game_context.csv", encoding="utf-8")):
            live[(norm_team(c["away"]), norm_team(c["home"]))] = c
    except Exception:
        pass
    out_names = fw.read_out_names()
    horizon = (datetime.now(timezone.utc) + timedelta(days=9)).strftime("%Y-%m-%d")
    rows = []
    for g in upcoming:
        if not g["day"] or g["day"] > horizon:
            continue
        hq, aq = st.expected_qb(g["home"], out_names), st.expected_qb(g["away"], out_names)
        _, x, _ = st.features(g, (hq[2], aq[2]))
        t = total_feats(st, g, (hq[2], aq[2]))
        spread, total = g["spread"], g["total"]
        c = live.get((g["away"], g["home"]))
        if c:
            hs_ = to_float(c.get("home_spread")); ct = to_float(c.get("total"))
            if hs_ is not None:
                spread = -hs_
            if ct is not None:
                total = ct
        pm, pt = pred(mpm, x), pred(mpt, t)
        if spread is not None and total is not None:
            qm, qt = spread + pred(mqm, x), total + pred(mqt, t)
        else:
            qm = qt = None
        um, ut = (qm, qt) if qm is not None else (pm, pt)
        rows.append([g["id"], g["away"], g["home"], g["day"], "" if spread is None else spread, "" if total is None else total,
                     f"{pm:.2f}", f"{pt:.2f}", "" if qm is None else f"{qm:.2f}", "" if qt is None else f"{qt:.2f}",
                     f"{(ut + um) / 2:.2f}", f"{(ut - um) / 2:.2f}",
                     f"{sd.get('margin', 13.3):.2f}", f"{sd.get('total', 13.0):.2f}", f"{sd.get('team points', 9.5):.2f}", hq[1], aq[1]])
    with open(OUT_UP, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["game_id", "away", "home", "gameday", "market_margin", "market_total", "p_margin", "p_total", "pplus_margin", "pplus_total",
                    "home_pts", "away_pts", "sd_margin", "sd_total", "sd_team", "home_qb", "away_qb"])
        w.writerows(rows)
    print(f"saved {len(rows)} games to {OUT_UP}")
    for r in rows[:20]:
        print(f"  {r[1]} @ {r[2]}: market {r[4]} / {r[5]} | model P+ margin {r[8]} total {r[9]} -> {r[2]} {r[10]}, {r[1]} {r[11]}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("points model failed (build not failed):", e)
        sys.exit(0)

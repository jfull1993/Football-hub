"""Team winner model, tested honestly against the betting market.

Reads nflverse's games file (every game since 2010 with scores, closing spread, moneylines and rest days).
Builds four chances that the home team wins:
  Market    the sportsbook's own chance (moneyline with the margin removed, else the point spread)
  Elo       a rating system that updates after every game
  Model W   logistic model on ratings, recent scoring, rest and home field (no betting lines at all)
  Model W+  the same plus the market's chance, to test whether our information adds anything to the market
Every backtest chance uses only games played before that game. Writes:
  data/win_backtest.csv   how each did on games it had not seen
  data/win_probs.csv      this week's chances (home team to win)
If anything goes wrong the build does not fail; the files are just left as they were.
"""
import csv
import io
import math
import os
import sys
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from fetch_splits import GAMES_URL, current_season, get, norm_team, to_float

FIRST_SEASON = 2010
TEST_SEASONS = 3          # this season plus the previous seasons, minus warm-up
SD = 13.5                 # points of spread that equal one standard deviation
MARGIN = 0.001            # how much better than the market (Brier) counts as "tested better"
OUT_BACK, OUT_PROBS = "data/win_backtest.csv", "data/win_probs.csv"
FEATURES = ["elo", "pd5", "pd16", "pf8", "pa8", "rest", "home", "div"]


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def implied(ml):
    if ml is None or ml == 0:
        return None
    return -ml / (-ml + 100) if ml < 0 else 100 / (ml + 100)


def market_p(g):
    """Home win chance from the closing lines: no-vig moneyline first, else the spread."""
    a, h = implied(g["aml"]), implied(g["hml"])
    if a is not None and h is not None and a + h > 0:
        return h / (a + h)
    if g["spread"] is not None:
        return phi(g["spread"] / SD)
    return None


def load_games():
    rows = list(csv.DictReader(io.StringIO(get(GAMES_URL).decode("utf-8"))))
    out = []
    for r in rows:
        if r.get("game_type") not in (None, "", "REG"):
            continue
        try:
            season = int(r["season"])
        except (TypeError, ValueError):
            continue
        if season < FIRST_SEASON:
            continue
        hs, as_ = to_float(r.get("home_score")), to_float(r.get("away_score"))
        out.append({
            "id": r.get("game_id", ""), "season": season, "week": int(to_float(r.get("week")) or 0),
            "day": r.get("gameday", ""), "home": norm_team(r["home_team"]), "away": norm_team(r["away_team"]),
            "hs": hs, "as": as_, "played": hs is not None and as_ is not None,
            "spread": to_float(r.get("spread_line")), "aml": to_float(r.get("away_moneyline")), "hml": to_float(r.get("home_moneyline")),
            "hrest": to_float(r.get("home_rest")), "arest": to_float(r.get("away_rest")),
            "neutral": (r.get("location") or "").lower() == "neutral", "div": 1.0 if str(r.get("div_game")) in ("1", "1.0", "True", "TRUE") else 0.0,
        })
    out.sort(key=lambda g: (g["season"], g["week"], g["day"], g["id"]))
    return out


class State:
    """Team ratings and recent scoring, updated one game at a time."""
    def __init__(self):
        self.elo = defaultdict(lambda: 1500.0)
        self.hist = defaultdict(lambda: deque(maxlen=16))   # (points for, points against), newest last
        self.season = None

    def new_season(self, season):
        if self.season is not None and season != self.season:
            for t in list(self.elo):
                self.elo[t] = 0.67 * self.elo[t] + 0.33 * 1505.0
        self.season = season

    def recent(self, team, n):
        h = list(self.hist[team])[-n:]
        if len(h) < 2:
            return 0.0, 0.0, 0.0
        pf, pa = np.mean([x[0] for x in h]), np.mean([x[1] for x in h])
        return pf - pa, pf, pa

    def features(self, g):
        hfa = 0.0 if g["neutral"] else 48.0
        d = self.elo[g["home"]] + hfa - self.elo[g["away"]]
        pd5 = self.recent(g["home"], 5)[0] - self.recent(g["away"], 5)[0]
        pd16 = self.recent(g["home"], 16)[0] - self.recent(g["away"], 16)[0]
        pf8 = self.recent(g["home"], 8)[1] - self.recent(g["away"], 8)[1]
        pa8 = self.recent(g["home"], 8)[2] - self.recent(g["away"], 8)[2]
        rest = (g["hrest"] if g["hrest"] is not None else 7.0) - (g["arest"] if g["arest"] is not None else 7.0)
        return [d, pd5, pd16, pf8, pa8, max(-7.0, min(7.0, rest)), 0.0 if g["neutral"] else 1.0, g["div"]], d

    def update(self, g):
        hfa = 0.0 if g["neutral"] else 48.0
        d = self.elo[g["home"]] + hfa - self.elo[g["away"]]
        p = 1 / (1 + 10 ** (-d / 400))
        margin = g["hs"] - g["as"]
        win = 1.0 if margin > 0 else (0.5 if margin == 0 else 0.0)
        winner_d = d if margin > 0 else -d
        mult = math.log(abs(margin) + 1) * 2.2 / (winner_d * 0.001 + 2.2) if margin != 0 else 1.0
        delta = 20.0 * mult * (win - p)
        self.elo[g["home"]] += delta
        self.elo[g["away"]] -= delta
        self.hist[g["home"]].append((g["hs"], g["as"]))
        self.hist[g["away"]].append((g["as"], g["hs"]))


def logit(p):
    p = min(0.995, max(0.005, p))
    return math.log(p / (1 - p))


def fit(X, y, C=0.5):
    m = make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=500))
    m.fit(np.array(X), np.array(y))
    return m


def score(rows):
    out = []
    for name in ("Market", "Elo", "Model W", "Model W+"):
        ps = [(r[name], r["y"]) for r in rows if r.get(name) is not None]
        if not ps:
            continue
        p = np.array([a for a, _ in ps]); y = np.array([b for _, b in ps])
        pc = np.clip(p, 1e-4, 1 - 1e-4)
        out.append({"model": name, "n": len(ps), "brier": float(np.mean((p - y) ** 2)),
                    "logloss": float(-np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc))),
                    "accuracy": float(np.mean((p > 0.5) == (y > 0.5)))})
    return out


def main():
    games = load_games()
    if not games:
        print("no games loaded; leaving files as they were")
        return
    this_season = current_season()
    st = State()
    hist_rows = []       # one per played game: features + outcome + market, in time order
    upcoming = []
    for g in games:
        st.new_season(g["season"])
        feats, elo_d = st.features(g)
        mp = market_p(g)
        if g["played"]:
            hist_rows.append({"g": g, "x": feats, "elo_p": 1 / (1 + 10 ** (-elo_d / 400)), "mp": mp,
                              "y": 1.0 if g["hs"] > g["as"] else (0.5 if g["hs"] == g["as"] else 0.0)})
            st.update(g)
        elif g["season"] == this_season:
            upcoming.append({"g": g, "x": feats, "elo_p": 1 / (1 + 10 ** (-elo_d / 400)), "mp": mp})
    print(f"{len(hist_rows)} played games since {FIRST_SEASON}; {len(upcoming)} unplayed games this season")

    # walk-forward backtest: for each (season, week) in the test seasons, train on every earlier game
    test_from = this_season - TEST_SEASONS + 1
    blocks = defaultdict(list)
    for i, r in enumerate(hist_rows):
        if r["g"]["season"] >= test_from:
            blocks[(r["g"]["season"], r["g"]["week"])].append(i)
    scored = []
    for key in sorted(blocks):
        first = blocks[key][0]
        train = [r for r in hist_rows[:first] if r["g"]["season"] > FIRST_SEASON]
        if len(train) < 600:
            continue
        wmodel = fit([r["x"] for r in train], [1.0 if r["y"] > 0.5 else 0.0 for r in train])
        tr_m = [r for r in train if r["mp"] is not None]
        pmodel = fit([r["x"] + [logit(r["mp"])] for r in tr_m], [1.0 if r["y"] > 0.5 else 0.0 for r in tr_m]) if len(tr_m) > 600 else None
        for i in blocks[key]:
            r = hist_rows[i]
            if r["mp"] is None:
                continue          # score only games with betting lines, so every model is judged on the same games
            scored.append({"y": r["y"], "Market": r["mp"], "Elo": r["elo_p"],
                           "Model W": float(wmodel.predict_proba(np.array([r["x"]]))[0, 1]),
                           "Model W+": float(pmodel.predict_proba(np.array([r["x"] + [logit(r["mp"])]]))[0, 1]) if pmodel else None})
    results = score(scored)
    mk = next((r for r in results if r["model"] == "Market"), None)
    os.makedirs("data", exist_ok=True)
    with open(OUT_BACK, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "n", "brier", "logloss", "accuracy", "brier_vs_market", "beats_market", "tested"])
        tested = f"{test_from}-{this_season} seasons, {len(scored)} games with betting lines"
        for r in results:
            diff = r["brier"] - mk["brier"] if mk else 0.0
            w.writerow([r["model"], r["n"], f"{r['brier']:.5f}", f"{r['logloss']:.5f}", f"{r['accuracy']:.4f}", f"{diff:+.5f}",
                        "Y" if (r["model"] != "Market" and mk and diff < -MARGIN) else "N", tested])
            print(f"  {r['model']:9} n={r['n']} Brier {r['brier']:.4f} (vs market {diff:+.4f}) logloss {r['logloss']:.4f} accuracy {r['accuracy']:.1%}")

    # this week's chances: fit on every played game, then predict the unplayed ones
    train = [r for r in hist_rows if r["g"]["season"] > FIRST_SEASON]
    wmodel = fit([r["x"] for r in train], [1.0 if r["y"] > 0.5 else 0.0 for r in train])
    tr_m = [r for r in train if r["mp"] is not None]
    pmodel = fit([r["x"] + [logit(r["mp"])] for r in tr_m], [1.0 if r["y"] > 0.5 else 0.0 for r in tr_m])
    live = {}
    try:   # prefer today's lines from the live file
        for c in csv.DictReader(open("data/game_context.csv", encoding="utf-8")):
            live[(norm_team(c["away"]), norm_team(c["home"]))] = c
    except Exception:
        pass
    horizon = (datetime.now(timezone.utc) + timedelta(days=9)).strftime("%Y-%m-%d")
    rows = []
    for u in upcoming:
        g = u["g"]
        if not g["day"] or g["day"] > horizon:
            continue
        mp = u["mp"]
        c = live.get((g["away"], g["home"]))
        if c:
            aml, hml, hs = to_float(c.get("away_ml")), to_float(c.get("home_ml")), to_float(c.get("home_spread"))
            live_g = dict(g, aml=aml, hml=hml, spread=(-hs if hs is not None else g["spread"]))
            mp = market_p(live_g) or mp
        pw = float(wmodel.predict_proba(np.array([u["x"]]))[0, 1])
        pp = float(pmodel.predict_proba(np.array([u["x"] + [logit(mp)]]))[0, 1]) if mp is not None else None
        rows.append([g["id"], g["away"], g["home"], g["day"], f"{u['elo_p']:.4f}", f"{pw:.4f}",
                     "" if pp is None else f"{pp:.4f}", "" if mp is None else f"{mp:.4f}"])
    with open(OUT_PROBS, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["game_id", "away", "home", "gameday", "elo_home", "w_home", "wplus_home", "market_home"])
        w.writerows(rows)
    print(f"saved {len(rows)} games to {OUT_PROBS}")
    for r in rows[:20]:
        print(f"  {r[1]} @ {r[2]}: home win chance Elo {float(r[4]):.0%}, W {float(r[5]):.0%}, W+ {r[6] and format(float(r[6]), '.0%')}, market {r[7] and format(float(r[7]), '.0%')}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("win model failed (build not failed):", e)
        sys.exit(0)

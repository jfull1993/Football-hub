"""Team winner model v2, tested honestly against the betting market.

Reads nflverse's games file (scores, closing lines, rest) and nflverse's weekly player stats (for EPA, a measure of
how much each play helped its team score). Builds these chances that the home team wins:
  Market    the sportsbook's own chance (moneyline with the margin removed, else the point spread)
  Elo       a rating system that updates after every game
  Model W   ratings, recent scoring, rest and home field (no betting lines, no EPA)
  Model X   Model W plus recent offense and defense EPA and a rating for each team's starting quarterback
  Model X+  Model X plus the market's chance, to test whether our information adds anything to the market
Every backtest chance uses only games played before that game. The test covers 2015 to now and reports whether a
model is better than, the same as, or worse than the market once luck is accounted for. Writes:
  data/win_backtest.csv   how each model did on games it had not seen
  data/win_probs.csv      upcoming games, with the quarterback each team is expected to start
If anything goes wrong the build does not fail; the files are just left as they were.
"""
import csv
import io
import math
import os
import re
import sys
import warnings
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from fetch_splits import GAMES_URL, current_season, get, load_stats, norm_team, to_float

warnings.filterwarnings("ignore")

FIRST_SEASON = 2010       # games before the test, used to warm up ratings
TEST_FROM = 2015          # backtest starts here
SD = 13.5                 # points of spread that equal one standard deviation
MARGIN = 0.001            # how much better than the market (Brier) is worth acting on
Z_CUT = 1.64              # how many standard errors before we call a difference real (about 95%)
OUT_BACK, OUT_PROBS = "data/win_backtest.csv", "data/win_probs.csv"
INJURIES = "data/injuries_latest.csv"
QB_PRIOR_ATT, QB_PRIOR_EPA = 150.0, -0.03   # an unknown quarterback is treated as a bit below average
MODELS = ["Market", "Elo", "Model W", "Model X", "Model X+"]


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


def nm(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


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


def load_team_stats(seasons):
    """Per (season, week, team): offense EPA per play, play count, and that team's starting quarterback."""
    ts = {}
    for season in seasons:
        rows = load_stats(season)
        agg = {}
        for r in rows:
            if r.get("season_type") not in (None, "", "REG"):
                continue
            team = norm_team(r.get("team") or r.get("recent_team") or "")
            wk = to_float(r.get("week"))
            if not team or wk is None:
                continue
            k = (season, int(wk), team)
            a = agg.setdefault(k, {"epa": 0.0, "plays": 0.0, "qb": None, "qb_att": -1.0, "qb_epa": 0.0, "qb_name": ""})
            att, car = to_float(r.get("attempts")) or 0.0, to_float(r.get("carries")) or 0.0
            pe, re_ = to_float(r.get("passing_epa")), to_float(r.get("rushing_epa"))
            a["epa"] += (pe or 0.0) + (re_ or 0.0)
            a["plays"] += att + car
            if (r.get("position") or "") == "QB" and att > a["qb_att"]:
                a["qb"], a["qb_att"], a["qb_epa"] = r.get("player_id"), att, (pe or 0.0)
                a["qb_name"] = r.get("player_display_name") or r.get("player_name") or ""
        ts.update({k: v for k, v in agg.items() if v["plays"] > 0})
    return ts


class State:
    """Ratings, recent scoring, recent EPA and quarterback ratings, updated one game at a time."""
    def __init__(self):
        self.elo = defaultdict(lambda: 1500.0)
        self.hist = defaultdict(lambda: deque(maxlen=16))      # (points for, points against)
        self.off = defaultdict(lambda: deque(maxlen=8))        # (epa, plays) on offense
        self.dfn = defaultdict(lambda: deque(maxlen=8))        # (epa, plays) allowed
        self.qbhist = defaultdict(lambda: deque(maxlen=24))    # per quarterback: (epa, attempts)
        self.team_qbs = defaultdict(dict)                      # team -> {qb id: (stamp, name)}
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

    @staticmethod
    def epa_rate(dq, n):
        h = list(dq)[-n:]
        return sum(e for e, _ in h) / (sum(p for _, p in h) + 25.0) if h else 0.0   # 25 plays of shrinkage toward 0

    def qb_rating(self, qid):
        h = self.qbhist.get(qid)
        e = sum(x[0] for x in h) if h else 0.0
        a = sum(x[1] for x in h) if h else 0.0
        return (e + QB_PRIOR_ATT * QB_PRIOR_EPA) / (a + QB_PRIOR_ATT)

    def expected_qb(self, team, out_names):
        """The quarterback most recently starting for this team who is not listed out, plus his rating."""
        for qid, (stamp, name) in sorted(self.team_qbs[team].items(), key=lambda kv: kv[1][0], reverse=True):
            if nm(name) in out_names:
                continue
            return qid, name, self.qb_rating(qid)
        return None, "unknown", self.qb_rating(None)

    def features(self, g, qbs=None):
        """qbs: (home qb rating, away qb rating) override; otherwise the quarterbacks who actually started."""
        hfa = 0.0 if g["neutral"] else 48.0
        h, a = g["home"], g["away"]
        d = self.elo[h] + hfa - self.elo[a]
        pd5 = self.recent(h, 5)[0] - self.recent(a, 5)[0]
        pd16 = self.recent(h, 16)[0] - self.recent(a, 16)[0]
        pf8 = self.recent(h, 8)[1] - self.recent(a, 8)[1]
        pa8 = self.recent(h, 8)[2] - self.recent(a, 8)[2]
        rest = (g["hrest"] if g["hrest"] is not None else 7.0) - (g["arest"] if g["arest"] is not None else 7.0)
        w = [d, pd5, pd16, pf8, pa8, max(-7.0, min(7.0, rest)), 0.0 if g["neutral"] else 1.0, g["div"]]
        off8 = self.epa_rate(self.off[h], 8) - self.epa_rate(self.off[a], 8)
        off3 = self.epa_rate(self.off[h], 3) - self.epa_rate(self.off[a], 3)
        def8 = self.epa_rate(self.dfn[a], 8) - self.epa_rate(self.dfn[h], 8)       # positive = home defense better
        def3 = self.epa_rate(self.dfn[a], 3) - self.epa_rate(self.dfn[h], 3)
        qh, qa = qbs if qbs else (None, None)
        if qh is None:
            qh = self.qb_rating(g.get("hqb"))
        if qa is None:
            qa = self.qb_rating(g.get("aqb"))
        x = w + [off8, off3, def8, def3, qh - qa]
        return w, x, d

    def update(self, g, ts):
        hfa = 0.0 if g["neutral"] else 48.0
        h, a = g["home"], g["away"]
        d = self.elo[h] + hfa - self.elo[a]
        p = 1 / (1 + 10 ** (-d / 400))
        margin = g["hs"] - g["as"]
        win = 1.0 if margin > 0 else (0.5 if margin == 0 else 0.0)
        winner_d = d if margin > 0 else -d
        mult = math.log(abs(margin) + 1) * 2.2 / (winner_d * 0.001 + 2.2) if margin != 0 else 1.0
        delta = 20.0 * mult * (win - p)
        self.elo[h] += delta
        self.elo[a] -= delta
        self.hist[h].append((g["hs"], g["as"]))
        self.hist[a].append((g["as"], g["hs"]))
        sh, sa = ts.get((g["season"], g["week"], h)), ts.get((g["season"], g["week"], a))
        stamp = (g["season"], g["week"])
        for me, mine, opp in ((h, sh, sa), (a, sa, sh)):
            if mine:
                self.off[me].append((mine["epa"], mine["plays"]))
                if mine["qb"]:
                    self.qbhist[mine["qb"]].append((mine["qb_epa"], max(mine["qb_att"], 0.0)))
                    self.team_qbs[me][mine["qb"]] = (stamp, mine["qb_name"])
            if opp:
                self.dfn[me].append((opp["epa"], opp["plays"]))


def logit(p):
    p = min(0.995, max(0.005, p))
    return math.log(p / (1 - p))


def fit(X, y, C=0.5):
    m = make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=500))
    m.fit(np.array(X), np.array(y))
    return m


def score(rows):
    out = []
    for name in MODELS:
        ps = [(r[name], r["y"], (r["Market"] - r["y"]) ** 2) for r in rows if r.get(name) is not None]
        if not ps:
            continue
        p = np.array([a for a, _, _ in ps]); y = np.array([b for _, b, _ in ps]); mb = np.array([c for _, _, c in ps])
        pc = np.clip(p, 1e-4, 1 - 1e-4)
        d = (p - y) ** 2 - mb
        out.append({"model": name, "n": len(ps), "brier": float(np.mean((p - y) ** 2)),
                    "logloss": float(-np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc))),
                    "accuracy": float(np.mean((p > 0.5) == (y > 0.5))),
                    "diff": float(np.mean(d)), "se": float(np.std(d, ddof=1) / math.sqrt(len(d))) if len(d) > 2 else 0.0})
    return out


def read_out_names():
    out = set()
    try:
        for r in csv.DictReader(open(INJURIES, encoding="utf-8")):
            s = (r.get("status") or "").lower()
            if s == "ir" or "out" in s or "reserve" in s or "doubtful" in s or s in ("pup", "sus"):
                out.add(nm(r.get("player")))
    except Exception:
        pass
    return out


def main():
    games = load_games()
    if not games:
        print("no games loaded; leaving files as they were")
        return
    this_season = current_season()
    ts = load_team_stats(range(FIRST_SEASON, this_season + 1))
    print(f"EPA stats for {len(ts)} team-games" + ("" if ts else " (none loaded, so Model X has no EPA or quarterback information)"))
    st = State()
    hist_rows, upcoming = [], []
    for g in games:
        st.new_season(g["season"])
        if g["played"]:
            sh, sa = ts.get((g["season"], g["week"], g["home"])), ts.get((g["season"], g["week"], g["away"]))
            g["hqb"], g["aqb"] = (sh or {}).get("qb"), (sa or {}).get("qb")
            w, x, elo_d = st.features(g)
            mp = market_p(g)
            hist_rows.append({"g": g, "w": w, "x": x, "elo_p": 1 / (1 + 10 ** (-elo_d / 400)), "mp": mp,
                              "y": 1.0 if g["hs"] > g["as"] else (0.5 if g["hs"] == g["as"] else 0.0)})
            st.update(g, ts)
        elif g["season"] == this_season:
            upcoming.append(g)
    print(f"{len(hist_rows)} played games since {FIRST_SEASON}; {len(upcoming)} unplayed games this season")

    # walk-forward backtest: for each (season, week) from TEST_FROM on, train on every earlier game
    blocks = defaultdict(list)
    for i, r in enumerate(hist_rows):
        if r["g"]["season"] >= TEST_FROM:
            blocks[(r["g"]["season"], r["g"]["week"])].append(i)
    yb = lambda rows: [1.0 if r["y"] > 0.5 else 0.0 for r in rows]
    scored = []
    for key in sorted(blocks):
        first = blocks[key][0]
        train = [r for r in hist_rows[:first] if r["g"]["season"] > FIRST_SEASON]
        if len(train) < 800:
            continue
        mw = fit([r["w"] for r in train], yb(train))
        mx = fit([r["x"] for r in train], yb(train))
        tm = [r for r in train if r["mp"] is not None]
        mxp = fit([r["x"] + [logit(r["mp"])] for r in tm], yb(tm)) if len(tm) > 800 else None
        for i in blocks[key]:
            r = hist_rows[i]
            if r["mp"] is None:
                continue          # judge only games with betting lines, so every model is scored on the same games
            scored.append({"y": r["y"], "season": r["g"]["season"], "Market": r["mp"], "Elo": r["elo_p"],
                           "Model W": float(mw.predict_proba(np.array([r["w"]]))[0, 1]),
                           "Model X": float(mx.predict_proba(np.array([r["x"]]))[0, 1]),
                           "Model X+": float(mxp.predict_proba(np.array([r["x"] + [logit(r["mp"])]]))[0, 1]) if mxp else None})
    results = score(scored)
    mk = next((r for r in results if r["model"] == "Market"), None)
    os.makedirs("data", exist_ok=True)
    tested = f"{TEST_FROM}-{this_season} seasons, {len(scored)} games with betting lines"
    with open(OUT_BACK, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "n", "brier", "logloss", "accuracy", "brier_vs_market", "std_error", "verdict", "beats_market", "tested"])
        for r in results:
            if r["model"] == "Market":
                verdict = "baseline"
            elif r["se"] > 0 and r["diff"] < -MARGIN and r["diff"] / r["se"] < -Z_CUT:
                verdict = "better"
            elif r["se"] > 0 and r["diff"] / r["se"] > Z_CUT:
                verdict = "worse"
            else:
                verdict = "same"
            w.writerow([r["model"], r["n"], f"{r['brier']:.5f}", f"{r['logloss']:.5f}", f"{r['accuracy']:.4f}", f"{r['diff']:+.5f}", f"{r['se']:.5f}",
                        verdict, "Y" if verdict == "better" else "N", tested])
            print(f"  {r['model']:9} n={r['n']} Brier {r['brier']:.4f} (vs market {r['diff']:+.4f} +/- {r['se']:.4f}) logloss {r['logloss']:.4f} accuracy {r['accuracy']:.1%} -> {verdict}")
    print("  by season, Brier minus the market's (negative = better than the market):")
    for s in sorted({r["season"] for r in scored}):
        sub = [r for r in scored if r["season"] == s]
        bm = lambda k: np.mean([(r[k] - r["y"]) ** 2 for r in sub if r.get(k) is not None]) - np.mean([(r["Market"] - r["y"]) ** 2 for r in sub if r.get(k) is not None])
        print(f"    {s}: n={len(sub)} W {bm('Model W'):+.4f}  X {bm('Model X'):+.4f}  X+ {bm('Model X+'):+.4f}")

    # this week's chances: fit on every played game, then predict the unplayed ones
    train = [r for r in hist_rows if r["g"]["season"] > FIRST_SEASON]
    mw, mx = fit([r["w"] for r in train], yb(train)), fit([r["x"] for r in train], yb(train))
    tm = [r for r in train if r["mp"] is not None]
    mxp = fit([r["x"] + [logit(r["mp"])] for r in tm], yb(tm))
    live = {}
    try:   # prefer today's lines from the live file
        for c in csv.DictReader(open("data/game_context.csv", encoding="utf-8")):
            live[(norm_team(c["away"]), norm_team(c["home"]))] = c
    except Exception:
        pass
    out_names = read_out_names()
    horizon = (datetime.now(timezone.utc) + timedelta(days=9)).strftime("%Y-%m-%d")
    rows = []
    for g in upcoming:
        if not g["day"] or g["day"] > horizon:
            continue
        hq, aq = st.expected_qb(g["home"], out_names), st.expected_qb(g["away"], out_names)
        w, x, elo_d = st.features(g, (hq[2], aq[2]))
        mp = market_p(g)
        c = live.get((g["away"], g["home"]))
        if c:
            hs_ = to_float(c.get("home_spread"))
            live_g = dict(g, aml=to_float(c.get("away_ml")), hml=to_float(c.get("home_ml")), spread=(-hs_ if hs_ is not None else g["spread"]))
            mp = market_p(live_g) or mp
        pw = float(mw.predict_proba(np.array([w]))[0, 1])
        px = float(mx.predict_proba(np.array([x]))[0, 1])
        pp = float(mxp.predict_proba(np.array([x + [logit(mp)]]))[0, 1]) if mp is not None else None
        rows.append([g["id"], g["away"], g["home"], g["day"], f"{1 / (1 + 10 ** (-elo_d / 400)):.4f}", f"{pw:.4f}", f"{px:.4f}",
                     "" if pp is None else f"{pp:.4f}", "" if mp is None else f"{mp:.4f}", hq[1], aq[1]])
    with open(OUT_PROBS, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["game_id", "away", "home", "gameday", "elo_home", "w_home", "x_home", "xplus_home", "market_home", "home_qb", "away_qb"])
        w.writerows(rows)
    print(f"saved {len(rows)} games to {OUT_PROBS}")
    fmt = lambda v: "n/a" if v == "" else f"{float(v):.0%}"
    for r in rows[:20]:
        print(f"  {r[1]} @ {r[2]}: home win chance W {fmt(r[5])}, X {fmt(r[6])}, X+ {fmt(r[7])}, market {fmt(r[8])} | QBs {r[10]} / {r[9]}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("win model failed (build not failed):", e)
        sys.exit(0)

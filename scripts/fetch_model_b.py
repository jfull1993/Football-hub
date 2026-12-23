"""Model B (learned from history) + a backtest of the models against what actually happened.

Writes:
  data/props_b.csv               Model B's line and Over chance for every prop in data/props.csv
  data/backtest_summary.csv      accuracy of each model by stat
  data/backtest_calibration.csv  how often each model's stated chances came true
"""
import bisect
import csv
import math
import os
import sys
import time
from collections import defaultdict

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.model_selection import KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import ctx_features as cx
import script_features as sfx
import ref_features as rfx
import role_features as rlx
import f_features as ffx
from fetch_splits import YEARS_BACK, current_season, load_games, load_stats, norm_team, to_float
from fetch_coordinators import load_stints
from fetch_props import (MIN_RECENT, PASS_TYPE, POS_STATS, POSITIONS, TD_PRIOR, build_logs, half_line,
                         mean, norm_name, read_csv)

PROPS = "data/props.csv"
BOOK = "data/book_props.csv"
INJURIES = "data/injuries_latest.csv"
UPCOMING = "data/games_upcoming.csv"
OUT_B = "data/props_b.csv"
OUT_SUM = "data/backtest_summary.csv"
OUT_CAL = "data/backtest_calibration.csv"

STATS = ["pass_yds", "completions", "pass_tds", "rush_yds", "carries", "receptions", "rec_yds", "anytime_td"]
LABELS = {"pass_yds": "Passing yards", "completions": "Completions", "pass_tds": "Passing TDs",
          "rush_yds": "Rushing yards", "carries": "Carries", "receptions": "Receptions",
          "rec_yds": "Receiving yards", "anytime_td": "Anytime TD"}
ALLOW = {"pass_yds": "pass_yds", "completions": "completions", "pass_tds": "pass_tds", "rush_yds": "rush_yds",
         "carries": "carries", "receptions": "receptions", "rec_yds": "rec_yds", "anytime_td": "tds"}
FEATURES = ["w8", "m3", "sp", "career", "n_prior", "sd8", "tgt4", "car4", "att4", "imp", "fav", "tot", "home",
            "indoor", "temp", "wind", "opp_rel", "opp_n", "pos_qb", "pos_rb", "pos_wr", "pos_te", "vo_rel",
            "miss_tgt", "miss_car", "miss_att"]
NBASE = len(FEATURES)
NPLUS = NBASE + len(cx.CTX_FEATURES)      # Model B+ = base columns + the context columns
# Model C = base columns + the game-script columns only (not the B+ context columns); tracking only
C_COLS = list(range(NBASE)) + list(range(NPLUS, NPLUS + sfx.NSCRIPT))
# Model D = base columns + the referee columns only; tracking only
D_START = NPLUS + sfx.NSCRIPT
D_COLS = list(range(NBASE)) + list(range(D_START, D_START + rfx.NREF))
# Model E = base columns + the role-change columns only; tracking only
E_START = D_START + rfx.NREF
E_COLS = list(range(NBASE)) + list(range(E_START, E_START + rlx.NROLE))
# Model F = Model B+ columns + the role-change columns + the new f_features.py columns; tracking only
F_START = E_START + rlx.NROLE
F_COLS = list(range(NPLUS)) + list(range(E_START, E_START + rlx.NROLE)) + list(range(F_START, F_START + ffx.NF))
MODELS = ["Baseline", "Model A", "Model B", "Model B+", "Model C", "Model D", "Model E", "Model F"]   # B+ = B + ctx_features.py; C = B + script_features.py; D = B + ref_features.py; E = B + role_features.py; F = B+ + role_features.py + f_features.py
MARGIN = 0.002           # Model B+ must beat Model B's Brier score by this much to be used for a stat
BLOCK_WEEKS = 6          # retrain every this many weeks during the backtest
MIN_TRAIN = 1500         # rows needed before a stat gets a model
TEST_START = None        # set in main()
BUCKETS = [0.0, 0.3, 0.4, 0.5, 0.6, 0.7, 1.01]


def sval(g, stat):
    return (1.0 if g["tds"] > 0 else 0.0) if stat == "anytime_td" else g[stat]


def wavg(vals, k=8, decay=0.85):
    r = vals[-k:]
    if not r:
        return 0.0
    w = [decay ** j for j in range(len(r))][::-1]
    return sum(a * b for a, b in zip(w, r)) / sum(w)


# ---------------------------------------------------------------- context built from the logs
class Ctx:
    pass


def build_context(logs, info, games):
    c = Ctx()
    c.logs, c.info, c.games = logs, info, games
    c.vals = {}                                  # pid -> stat -> list of values
    c.keys = {}                                  # pid -> list of (season, week)
    for pid, gl in logs.items():
        c.keys[pid] = [(g["season"], g["week"]) for g in gl]
        c.vals[pid] = {s: [sval(g, s) for g in gl] for s in STATS}
    # who played in each team-week
    c.present = defaultdict(set)
    c.team_keys = defaultdict(set)
    for pid, gl in logs.items():
        for g in gl:
            c.present[(g["season"], g["week"], g["team"])].add(pid)
            c.team_keys[g["team"]].add((g["season"], g["week"]))
    c.team_keys = {t: sorted(v) for t, v in c.team_keys.items()}
    # what each defense allowed, game by game
    allowed = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
    for pid, gl in logs.items():
        for g in gl:
            a = allowed[g["opp"]][(g["season"], g["week"])]
            for s in ("pass_yds", "completions", "pass_tds", "rush_yds", "carries", "receptions", "rec_yds", "tds"):
                a[s] += g[s]
    c.allowed_keys, c.allowed_vals = {}, {}
    totals = defaultdict(list)
    for team, d in allowed.items():
        ks = sorted(d)
        c.allowed_keys[team] = ks
        c.allowed_vals[team] = [dict(d[k]) for k in ks]
        for v in c.allowed_vals[team]:
            for s, x in v.items():
                totals[s].append(x)
    c.league = {s: (sum(v) / len(v) if v else 1.0) or 1.0 for s, v in totals.items()}
    # per-game context from nflverse games
    c.gctx = {}
    imps = []
    for (season, week, team), game in games.items():
        sp, tot = to_float(game.get("spread_line")), to_float(game.get("total_line"))
        home = norm_team(game.get("home_team", "")) == team
        fav = None if sp is None else (sp if home else -sp)
        imp = (tot / 2 + fav / 2) if (tot and fav is not None) else None
        roof = (game.get("roof") or "").lower()
        c.gctx[(int(season), int(week), team)] = {
            "imp": imp, "fav": fav, "tot": tot, "home": 1.0 if home else 0.0,
            "indoor": 1.0 if roof in ("dome", "closed") else 0.0,
            "temp": to_float(game.get("temp")), "wind": to_float(game.get("wind"))}
        if tot:
            imps.append(tot / 2)
    c.avg_imp = (sum(imps) / len(imps)) if imps else 22.0
    c.missing_cache = {}
    cx.prepare(c)
    return c


def usage_before(c, pid, key, k=8):
    gl = c.logs[pid]
    j = bisect.bisect_left(c.keys[pid], key)
    rec = gl[max(0, j - k):j]
    if not rec:
        return 0.0, 0.0, 0.0
    return (sum(g["targets"] for g in rec) / len(rec), sum(g["carries"] for g in rec) / len(rec),
            sum(g["attempts"] for g in rec) / len(rec))


def missing_teammates(c, team, key):
    """Players who played in the team's last 3 games but not this one: how much work left with them."""
    ck = (team, key)
    if ck in c.missing_cache:
        return c.missing_cache[ck]
    tk = c.team_keys.get(team, [])
    t = bisect.bisect_left(tk, key)
    prev = tk[max(0, t - 3):t]
    cands = set()
    for k in prev:
        cands |= c.present[(k[0], k[1], team)]
    now = c.present.get((key[0], key[1], team), set())
    gone = cands - now
    tgt = car = att = 0.0
    for m in gone:
        a, b, d = usage_before(c, m, key)
        tgt, car, att = tgt + a, car + b, att + d
    c.missing_cache[ck] = (tgt, car, att)
    return c.missing_cache[ck]


def eligible(pos, stat, prior):
    rec4 = prior[-4:]
    if len(prior) < 4:
        return False
    if stat == "anytime_td":
        if pos == "RB":
            return mean([g["carries"] for g in rec4]) >= 4
        return mean([g["targets"] for g in rec4]) >= 2
    if stat in ("pass_yds", "completions", "pass_tds"):
        return mean([g["attempts"] for g in rec4]) >= 15
    if stat in ("rec_yds", "receptions"):
        tg = mean([g["targets"] for g in rec4])
        if pos == "RB":
            ok = tg >= 2
        else:
            ok = tg >= 3
        return ok and mean([g[stat] for g in rec4]) >= MIN_RECENT[stat] * (0.5 if pos == "RB" else 1)
    return mean([g[stat] for g in rec4]) >= MIN_RECENT[stat]


def make_row(c, pid, i, stat, pos, g_ctx, opp, key, team, missing, gkey=None):
    """Features for predicting player `pid`'s stat in a game coming after his first `i` games."""
    gl = c.logs[pid]
    vals = c.vals[pid][stat][:i]
    prior = gl[:i]
    w8 = wavg(vals)
    m3 = mean(vals[-3:]) if vals else 0.0
    same = [v for g, v in zip(prior, vals) if g["season"] == key[0]]
    sp = mean(same) if same else w8
    career = mean(vals) if vals else 0.0
    last8 = vals[-8:]
    sd8 = (sum((v - mean(last8)) ** 2 for v in last8) / len(last8)) ** 0.5 if last8 else 0.0
    rec4 = prior[-4:]
    imp = g_ctx["imp"] if g_ctx["imp"] else c.avg_imp
    fav = g_ctx["fav"] if g_ctx["fav"] is not None else 0.0
    indoor = g_ctx["indoor"]
    temp = g_ctx["temp"] if (g_ctx["temp"] is not None and not indoor) else 70.0
    wind = g_ctx["wind"] if (g_ctx["wind"] is not None and not indoor) else 0.0
    # opponent defense: last 8 games before this one, vs league
    ks = c.allowed_keys.get(opp, [])
    j = bisect.bisect_left(ks, key)
    window = c.allowed_vals[opp][max(0, j - 8):j] if opp in c.allowed_vals else []
    akey = ALLOW[stat]
    opp_rel = (mean([w[akey] for w in window]) / c.league[akey]) if window else 1.0
    vs = [vals[x] for x in range(len(vals)) if prior[x]["opp"] == opp]
    base = max(w8, 0.5)
    vo_rel = (mean(vs) / base - 1) * len(vs) / (len(vs) + 3) if len(vs) >= 2 else 0.0
    f = {"w8": w8, "m3": m3, "sp": sp, "career": career, "n_prior": min(i, 20), "sd8": sd8,
         "tgt4": mean([g["targets"] for g in rec4]), "car4": mean([g["carries"] for g in rec4]),
         "att4": mean([g["attempts"] for g in rec4]), "imp": imp, "fav": fav, "tot": g_ctx["tot"] or 2 * c.avg_imp,
         "home": g_ctx["home"], "indoor": indoor, "temp": temp, "wind": wind, "opp_rel": opp_rel,
         "opp_n": float(len(window)), "pos_qb": 1.0 if pos == "QB" else 0.0, "pos_rb": 1.0 if pos == "RB" else 0.0,
         "pos_wr": 1.0 if pos == "WR" else 0.0, "pos_te": 1.0 if pos == "TE" else 0.0, "vo_rel": vo_rel,
         "miss_tgt": missing[0], "miss_car": missing[1], "miss_att": missing[2]}
    x = ([f[n] for n in FEATURES] + cx.features(c, pid, pos, stat, team, opp, key, i, gkey or key)
         + sfx.features(c, f, pos, team, opp, key, fav)
         + rfx.features(c, f, pos, team, opp, key, gkey or key)
         + rlx.features(c, pid, i, pos, team, key)
         + ffx.features(c, pid, pos, team, opp, key, gkey or key))
    return {"x": x, "f": f, "last10": vals[-10:], "key": key, "pid": pid, "stat": stat,
            "vs": vs, "flags12": [1.0 if g["tds"] > 0 else 0.0 for g in prior[-12:]], "pos": pos}


def dataset(c):
    """One feature row per (player, game, stat) from history."""
    rows = {s: [] for s in STATS}
    for pid, gl in c.logs.items():
        pos = c.info[pid]["pos"]
        for i in range(4, len(gl)):
            g = gl[i]
            key = (g["season"], g["week"])
            gc = c.gctx.get((g["season"], g["week"], g["team"]))
            if gc is None:
                continue
            prior = gl[:i]
            missing = None
            for stat in POS_STATS[pos]:
                if not eligible(pos, stat, prior):
                    continue
                if missing is None:
                    missing = missing_teammates(c, g["team"], key)
                r = make_row(c, pid, i, stat, pos, gc, g["opp"], key, g["team"], missing)
                r["y"] = (1.0 if g["tds"] > 0 else 0.0) if stat == "anytime_td" else g[stat]
                rows[stat].append(r)
    for s in STATS:
        rows[s].sort(key=lambda r: r["key"])
    return rows


# ---------------------------------------------------------------- Model A (rebuilt) and baseline
def model_a(c, r):
    f, stat = r["f"], r["stat"]
    tf = f["imp"] / c.avg_imp if c.avg_imp else 1.0
    if stat == "anytime_td":
        flags = r["flags12"]
        prior = TD_PRIOR.get(r["pos"], 0.2)
        p0 = (sum(flags) + 4 * prior) / (len(flags) + 4)
        lam = -math.log(1 - min(p0, 0.95)) * tf
        ratio = 1 + 0.4 * (f["opp_rel"] - 1)
        return min(0.85, max(0.03, 1 - math.exp(-lam * ratio)))
    dfac = 1 + (0.6 if f["opp_n"] >= 4 else 0.3) * (f["opp_rel"] - 1)
    dfac = min(1.2, max(0.8, dfac))
    if stat in PASS_TYPE:
        sfac = 1 + 0.6 * (tf - 1) - 0.004 * f["fav"]
    else:
        sfac = 1 + 0.4 * (tf - 1) + 0.008 * f["fav"]
    sfac = min(1.25, max(0.75, sfac))
    wfac = 1.0
    if stat in PASS_TYPE:
        if f["indoor"]:
            wfac = 1.02
        else:
            if f["wind"] >= 20:
                wfac *= 0.88
            elif f["wind"] >= 15:
                wfac *= 0.93
            if f["temp"] <= 32:
                wfac *= 0.97
    n = len(r["vs"])
    hfac = min(1.1, max(0.9, 1 + 0.15 * (n / (n + 3)) * (mean(r["vs"]) / max(f["w8"], 0.5) - 1))) if n >= 2 else 1.0
    return f["w8"] * dfac * sfac * wfac * hfac


def p_over_samples(last10, mu, L):
    """Model A's method: recent games rescaled to the model's average, share above the line."""
    if not last10:
        return 0.5
    m = mean(last10)
    scale = (mu / m) if m else 1.0
    return (sum(1 for v in last10 if v * scale > L) + 0.5) / (len(last10) + 1)


def baseline_td(r):
    flags = r["flags12"]
    prior = TD_PRIOR.get(r["pos"], 0.2)
    return (sum(flags) + 4 * prior) / (len(flags) + 4)


# ---------------------------------------------------------------- Model B
class ModelB:
    def __init__(self, stat, rows, ncols=None, cols=None):
        self.stat = stat
        self.td = stat == "anytime_td"
        self.ncols = ncols or NBASE
        self.cols = list(cols) if cols is not None else list(range(self.ncols))
        X = np.array([[r["x"][j] for j in self.cols] for r in rows], dtype=float)
        y = np.array([r["y"] for r in rows], dtype=float)
        if self.td:
            self.lin = make_pipeline(StandardScaler(), LogisticRegression(C=0.3, max_iter=400))
            self.gb = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=120,
                                                     min_samples_leaf=60, l2_regularization=2.0, random_state=0)
            self.lin.fit(X, y)
            self.gb.fit(X, y)
            return
        self.lin, self.gb = self._new(), self._newgb()
        self.lin.fit(X, y)
        self.gb.fit(X, y)
        # out-of-fold predictions give us the spread of real outcomes around each prediction
        oof = np.zeros(len(y))
        for tr, te in KFold(3, shuffle=True, random_state=0).split(X):
            a, b = self._new(), self._newgb()
            a.fit(X[tr], y[tr])
            b.fit(X[tr], y[tr])
            oof[te] = (a.predict(X[te]) + b.predict(X[te])) / 2
        oof = np.clip(oof, 0.3, None)
        order = np.argsort(oof)
        self.oof_mu, self.oof_ratio = oof[order], (y / oof)[order]

    @staticmethod
    def _new():
        return make_pipeline(StandardScaler(), Ridge(alpha=30.0))

    @staticmethod
    def _newgb():
        return HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=120, min_samples_leaf=60,
                                             l2_regularization=2.0, random_state=0)

    def mean(self, xs):
        X = np.array([[x[j] for j in self.cols] for x in xs], dtype=float)
        if self.td:
            return (self.lin.predict_proba(X)[:, 1] + self.gb.predict_proba(X)[:, 1]) / 2
        return np.clip((self.lin.predict(X) + self.gb.predict(X)) / 2, 0.0, None)

    def ratios(self, mu, width=300):
        i = int(np.searchsorted(self.oof_mu, mu))
        lo, hi = max(0, i - width // 2), min(len(self.oof_mu), i + width // 2)
        return self.oof_ratio[lo:hi]

    def p_over(self, mu, L):
        if self.td:
            return float(mu)
        r = self.ratios(mu)
        return float((np.sum(mu * r > L) + 0.5) / (len(r) + 1)) if len(r) else 0.5

    def line_and_range(self, mu):
        r = self.ratios(mu)
        if not len(r):
            return half_line(mu), mu, mu
        d = mu * r
        med = float(np.median(d))
        cands = [max(0.5, half_line(med) + k) for k in (-1, 0, 1)]
        line = min(cands, key=lambda L: (abs(self.p_over(mu, L) - 0.5), abs(L - med)))
        return line, float(np.percentile(d, 25)), float(np.percentile(d, 75))


# ---------------------------------------------------------------- backtest
def naive_line(f):
    return max(0.5, half_line(0.5 * (f["sp"] + f["w8"])))


def run_backtest(c, rows):
    acc = {(s, m): [] for s in STATS for m in MODELS}      # (mu, y, p_over_naive, hit_over)
    keys = sorted({r["key"] for s in STATS for r in rows[s]})
    test_keys = [k for k in keys if k >= TEST_START]
    if not test_keys:
        return acc, ""
    blocks = [test_keys[i:i + BLOCK_WEEKS] for i in range(0, len(test_keys), BLOCK_WEEKS)]
    for b, blk in enumerate(blocks):
        first = blk[0]
        print(f"  backtest block {b + 1}/{len(blocks)} starting {first[0]} week {first[1]}")
        for stat in STATS:
            train = [r for r in rows[stat] if r["key"] < first]
            test = [r for r in rows[stat] if r["key"] in set(blk)]
            if len(train) < MIN_TRAIN or not test:
                continue
            mb = ModelB(stat, train, NBASE)
            mus = mb.mean([r["x"] for r in test])
            mbp = ModelB(stat, train, NPLUS) if "Model B+" in MODELS else None
            if mbp is not None:
                musp = mbp.mean([r["x"] for r in test])
            else:
                musp = [None] * len(test)
            mbc = ModelB(stat, train, cols=C_COLS) if "Model C" in MODELS else None
            musc = mbc.mean([r["x"] for r in test]) if mbc is not None else [None] * len(test)
            mbd = ModelB(stat, train, cols=D_COLS) if "Model D" in MODELS else None
            musd = mbd.mean([r["x"] for r in test]) if mbd is not None else [None] * len(test)
            mbe = ModelB(stat, train, cols=E_COLS) if "Model E" in MODELS else None
            muse = mbe.mean([r["x"] for r in test]) if mbe is not None else [None] * len(test)
            mbf = ModelB(stat, train, cols=F_COLS) if "Model F" in MODELS else None
            musf = mbf.mean([r["x"] for r in test]) if mbf is not None else [None] * len(test)
            for r, mub, mup, muc, mud, mue, muf in zip(test, mus, musp, musc, musd, muse, musf):
                y = r["y"]
                if stat == "anytime_td":
                    acc[(stat, "Baseline")].append((None, y, baseline_td(r), y))
                    acc[(stat, "Model A")].append((None, y, model_a(c, r), y))
                    acc[(stat, "Model B")].append((None, y, float(mub), y))
                    if mup is not None:
                        acc[(stat, "Model B+")].append((None, y, float(mup), y))
                    if muc is not None:
                        acc[(stat, "Model C")].append((None, y, float(muc), y))
                    if mud is not None:
                        acc[(stat, "Model D")].append((None, y, float(mud), y))
                    if mue is not None:
                        acc[(stat, "Model E")].append((None, y, float(mue), y))
                    if muf is not None:
                        acc[(stat, "Model F")].append((None, y, float(muf), y))
                    continue
                nl = naive_line(r["f"])
                hit = 1.0 if y > nl else 0.0
                mua = model_a(c, r)
                acc[(stat, "Baseline")].append((r["f"]["w8"], y, p_over_samples(r["last10"], r["f"]["w8"], nl) if r["last10"] else 0.5, hit))
                acc[(stat, "Model A")].append((mua, y, p_over_samples(r["last10"], mua, nl), hit))
                acc[(stat, "Model B")].append((float(mub), y, mb.p_over(float(mub), nl), hit))
                if mup is not None:
                    acc[(stat, "Model B+")].append((float(mup), y, mbp.p_over(float(mup), nl), hit))
                if muc is not None:
                    acc[(stat, "Model C")].append((float(muc), y, mbc.p_over(float(muc), nl), hit))
                if mud is not None:
                    acc[(stat, "Model D")].append((float(mud), y, mbd.p_over(float(mud), nl), hit))
                if mue is not None:
                    acc[(stat, "Model E")].append((float(mue), y, mbe.p_over(float(mue), nl), hit))
                if muf is not None:
                    acc[(stat, "Model F")].append((float(muf), y, mbf.p_over(float(muf), nl), hit))
    span = f"{test_keys[0][0]} wk {test_keys[0][1]} to {test_keys[-1][0]} wk {test_keys[-1][1]}"
    return acc, span


def pick_variants(acc):
    """Per stat, use Model B+ only if it beat Model B in the backtest (by Brier score, with a small margin)."""
    out = {}
    for stat in STATS:
        a, b = acc.get((stat, "Model B"), []), acc.get((stat, "Model B+"), [])
        if a and b and len(a) == len(b):
            ba = sum((p - h) ** 2 for _, _, p, h in a) / len(a)
            bb = sum((p - h) ** 2 for _, _, p, h in b) / len(b)
            out[stat] = "B+" if bb < ba - MARGIN else "B"
        else:
            out[stat] = "B"
    return out


def summarize(acc, span):
    summary, cal = [], []
    for stat in STATS + ["ALL"]:
        for model in MODELS:
            data = acc[(stat, model)] if stat != "ALL" else [d for s in STATS for d in acc[(s, model)]]
            if not data:
                continue
            n = len(data)
            maes = [abs(m - y) for m, y, _, _ in data if m is not None]
            biases = [m - y for m, y, _, _ in data if m is not None]
            brier = sum((p - h) ** 2 for _, _, p, h in data) / n
            picks = [(p, h) for _, _, p, h in data if p >= 0.6 or p <= 0.4]
            pick_hit = sum(1 for p, h in picks if (p >= 0.6) == (h == 1.0)) if picks else 0
            summary.append({"stat": stat, "label": LABELS.get(stat, "All stats"), "model": model, "n": n,
                            "mae": round(sum(maes) / len(maes), 3) if maes and stat != "ALL" else "",
                            "bias": round(sum(biases) / len(biases), 3) if biases and stat != "ALL" else "",
                            "brier": round(brier, 4), "picks": len(picks),
                            "pick_hit_rate": round(pick_hit / len(picks), 4) if picks else "", "tested": span})
            for lo, hi in zip(BUCKETS[:-1], BUCKETS[1:]):
                sel = [(p, h) for _, _, p, h in data if lo <= p < hi]
                if sel:
                    cal.append({"stat": stat, "model": model, "bucket": f"{int(lo * 100)}-{min(100, int(hi * 100))}%",
                                "n": len(sel), "avg_predicted": round(sum(p for p, _ in sel) / len(sel), 4),
                                "actual_rate": round(sum(h for _, h in sel) / len(sel), 4)})
    return summary, cal


# ---------------------------------------------------------------- predictions for this week
def book_medians():
    out = defaultdict(list)
    for r in read_csv(BOOK):
        v = to_float(r.get("line"))
        if v is not None:
            out[(norm_name(r.get("player")), r.get("stat"))].append(v)
    return {k: sorted(v)[len(v) // 2] for k, v in out.items()}


def predict_upcoming(c, rows, variants):
    props = read_csv(PROPS)
    if not props:
        print("data/props.csv is missing; skipping this week's Model B lines.")
        return []
    games_up = {g["game_id"]: g for g in read_csv(UPCOMING)}
    inj = defaultdict(list)
    name_pid = {norm_name(m["name"]): pid for pid, m in c.info.items()}
    for r in read_csv(INJURIES):
        s = (r.get("status") or "").lower()
        if s == "ir" or "out" in s or "reserve" in s or "doubtful" in s or s in ("pup", "sus"):
            pid = name_pid.get(norm_name(r.get("player")))
            if pid:
                inj[norm_team(r.get("team") or "")].append(pid)
    books = book_medians()
    models = {}
    for stat in STATS:
        if len(rows[stat]) >= MIN_TRAIN:
            v = variants.get(stat)
            if v == "C":
                models[stat] = ModelB(stat, rows[stat], cols=C_COLS)
            elif v == "D":
                models[stat] = ModelB(stat, rows[stat], cols=D_COLS)
            elif v == "E":
                models[stat] = ModelB(stat, rows[stat], cols=E_COLS)
            elif v == "F":
                models[stat] = ModelB(stat, rows[stat], cols=F_COLS)
            else:
                models[stat] = ModelB(stat, rows[stat], NPLUS if v == "B+" else NBASE)
    last_key = max((k for gl in c.keys.values() for k in gl), default=(0, 0))
    far = (last_key[0], last_key[1] + 1)
    out = []
    for p in props:
        stat, pid = p["stat"], p["gsis_id"]
        if stat not in models or pid not in c.logs:
            continue
        g = games_up.get(p["game_id"])
        if not g:
            continue
        team, opp = p["team"], p["opp"]
        indoors = "indoors" in (g.get("weather_note") or "") or (g.get("roof") or "").lower() in ("dome", "closed")
        sp, tot = to_float(g.get("spread_line")), to_float(g.get("total_line"))
        home = p["home"] == "Y"
        fav = None if sp is None else (sp if home else -sp)
        gc = {"imp": (tot / 2 + fav / 2) if (tot and fav is not None) else None, "fav": fav, "tot": tot,
              "home": 1.0 if home else 0.0, "indoor": 1.0 if indoors else 0.0,
              "temp": to_float(g.get("temp_f")), "wind": to_float(g.get("wind_mph"))}
        gone = [m for m in inj.get(team, []) if m != pid]
        miss = [0.0, 0.0, 0.0]
        for m in gone:
            a, b, d = usage_before(c, m, far)
            miss = [miss[0] + a, miss[1] + b, miss[2] + d]
        n = len(c.logs[pid])
        gkey = (int(g["season"]), int(g["week"])) if (g.get("season") and g.get("week")) else far
        row = make_row(c, pid, n, stat, p["pos"], gc, opp, far, team, miss, gkey)
        mb = models[stat]
        mu = float(mb.mean([row["x"]])[0])
        rec = {"gsis_id": pid, "stat": stat, "name": p["name"], "b_mean": round(mu, 3), "variant": variants.get(stat, "B")}
        a_line = to_float(p.get("line"))
        if stat == "anytime_td":
            rec.update({"b_line": "", "b_floor": "", "b_ceiling": "", "b_p_over": round(mu, 3),
                        "b_p_at_a_line": "", "book_line": "", "b_p_at_book": ""})
        else:
            line, lo, hi = mb.line_and_range(mu)
            bl = books.get((norm_name(p["name"]), stat))
            rec.update({"b_line": line, "b_floor": round(lo, 1), "b_ceiling": round(hi, 1),
                        "b_p_over": round(mb.p_over(mu, line), 3),
                        "b_p_at_a_line": round(mb.p_over(mu, a_line), 3) if a_line is not None else "",
                        "book_line": "" if bl is None else bl,
                        "b_p_at_book": "" if bl is None else round(mb.p_over(mu, bl), 3)})
        out.append(rec)
    return out


def write_csv(path, rows, cols=None):
    if not rows:
        return
    os.makedirs("data", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols or list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main():
    global TEST_START
    this_season = current_season()
    TEST_START = (this_season - 2, 1)
    games = load_games()
    stats = {}
    for season in range(this_season - YEARS_BACK, this_season + 1):
        r = load_stats(season)
        if r:
            stats[season] = r
    if not stats:
        print("No player stats could be loaded; leaving existing data untouched.")
        sys.exit(1)
    stints = load_stints() if os.path.exists("data/coordinators.csv") else []
    logs, info = build_logs(games, stats, stints)
    print("Building features from history...")
    c = build_context(logs, info, games)
    global MODELS
    if not c.ctx_ok:
        MODELS = [m for m in MODELS if m not in ("Model B+", "Model C", "Model D", "Model E", "Model F")]
        print("No context files found (run scripts/fetch_context.py first); skipping Model B+, Models C, D, E and F.")
    else:
        print("Context files loaded; Model B+ will be tested against Model B.")
    if "Model F" in MODELS and not os.path.exists(ffx.T_FILE):
        MODELS = [m for m in MODELS if m != "Model F"]
        print("No data/ctx_extra_team.csv (run scripts/fetch_extra.py first); skipping Model F.")
    rows = dataset(c)
    print("Rows per stat:", {s: len(rows[s]) for s in STATS})
    print("Running the backtest (this takes a few minutes)...")
    t0 = time.time()
    acc, span = run_backtest(c, rows)
    print(f"Backtest took {round((time.time() - t0) / 60, 1)} minutes.")
    summary, cal = summarize(acc, span)
    variants = pick_variants(acc) if "Model B+" in MODELS else {}
    if variants:
        print("Model used per stat:", variants)
    if summary:
        write_csv(OUT_SUM, summary)
        write_csv(OUT_CAL, cal)
        print(f"Backtest saved ({span}).")
        for s in summary:
            if s["stat"] == "ALL":
                print(f"  {s['model']:9s} n={s['n']:6d} brier={s['brier']} picks={s['picks']} hit={s['pick_hit_rate']}")
    else:
        print("Not enough history for a backtest; skipping it.")
    print("Training on all history and predicting this week...")
    preds = predict_upcoming(c, rows, {})
    if preds:
        write_csv(OUT_B, preds)
        print(f"Saved Model B lines for {len(preds)} props.")
    elif not summary:
        print("Nothing to save.")
        sys.exit(1)


if __name__ == "__main__":
    main()

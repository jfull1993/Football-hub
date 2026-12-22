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
from collections import defaultdict

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.model_selection import KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import ctx_features as cx
import script_features as sfx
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
MODELS = ["Baseline", "Model A", "Model B", "Model B+", "Model C"]   # B+ = B plus ctx_features.py; C = B plus script_features.py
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
         + sfx.features(c, f, pos, team, opp, key, fav))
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

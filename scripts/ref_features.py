"""Referee inputs for Model D (tracking only). For the game's head referee, from his earlier games only:
  rf_known   1 if the referee is known for the game
  rf_flags   how many flags per team per game he calls, compared with the league
  rf_pf      pass-friendly calls (defensive pass interference, defensive holding, illegal contact) per team per game
  rf_oh      offensive holding per team per game
  rf_yds     penalty yards per team per game
  rf_plays   plays per team per game in his games
  rf_home    how much more this team (home or away) is flagged than its opponent in his games
  rf_team    how much more this team is flagged under him than the team's own usual rate (shrunk hard)
  rf_pf_pass rf_pf for quarterbacks, receivers and tight ends, 0 for others
Each rate is pulled toward the league average, because a referee works only about 17 games a season."""
import bisect
import os
from collections import defaultdict

from fetch_props import read_csv

REF_FEATURES = ["rf_known", "rf_flags", "rf_pf", "rf_oh", "rf_yds", "rf_plays", "rf_home", "rf_team", "rf_pf_pass"]
NREF = len(REF_FEATURES)
G_FILE, R_FILE = "data/ctx_game_team.csv", "data/ctx_ref_game.csv"
K_REF, K_TEAM = 16.0, 6.0
METRICS = ("n", "flags", "pf", "oh", "yds", "plays", "hs")


class _Cum:
    """Running totals over rows ordered by game key, so the totals before any key come from one bisect."""
    def __init__(self, rows):
        rows.sort(key=lambda r: r[0])
        self.keys = [r[0] for r in rows]
        self.cum = {m: [0.0] for m in METRICS}
        for _, d in rows:
            for m in METRICS:
                self.cum[m].append(self.cum[m][-1] + d.get(m, 0.0))

    def before(self, key):
        j = bisect.bisect_left(self.keys, key)
        return {m: self.cum[m][j] for m in METRICS}


def _f(v):
    try:
        return float(v) if v not in ("", None) else 0.0
    except ValueError:
        return 0.0


def _prepare(c):
    c.rf_ref = {}
    ref_rows = defaultdict(list)
    all_rows, team_rows, by_team_ref = [], defaultdict(list), defaultdict(list)
    if os.path.exists(G_FILE):
        for r in read_csv(G_FILE):
            try:
                k = (int(r["season"]), int(r["week"]))
            except (ValueError, KeyError):
                continue
            if (r.get("referee") or "").strip():
                c.rf_ref[(k[0], k[1], r["team"])] = r["referee"].strip()
    pen = {}
    if os.path.exists(R_FILE):
        for r in read_csv(R_FILE):
            try:
                pen[(int(r["season"]), int(r["week"]), r["team"])] = r
            except (ValueError, KeyError):
                continue
    played = []
    for team, ks in getattr(c, "tctx_keys", {}).items():
        for k, e in zip(ks, c.tctx[team]):
            played.append((team, k, e))
    tot_flags, n_games = defaultdict(float), defaultdict(float)
    for team, k, e in played:
        p = pen.get((k[0], k[1], team), {})
        tot_flags[team] += _f(p.get("flags"))
        n_games[team] += 1
    for team, k, e in played:
        p = pen.get((k[0], k[1], team), {})
        gc = c.gctx.get((k[0], k[1], team)) or {}
        s = 1.0 if gc.get("home", 0.0) >= 0.5 else -1.0
        d = {"n": 1.0, "flags": _f(p.get("flags")), "pf": _f(p.get("pf")), "oh": _f(p.get("oh")),
             "yds": _f(p.get("pen_yds")), "plays": e.get("plays", 0.0), "hs": s * _f(p.get("flags"))}
        all_rows.append((k, d))
        ref = c.rf_ref.get((k[0], k[1], team))
        if ref:
            ref_rows[ref].append((k, d))
            tm = tot_flags[team] / n_games[team] if n_games[team] else 0.0
            by_team_ref[(team, ref)].append((k, {"n": 1.0, "flags": d["flags"] - tm}))
    c.rf_all = _Cum(all_rows)
    c.rf_byref = {r: _Cum(v) for r, v in ref_rows.items()}
    c.rf_byteamref = {k: _Cum(v) for k, v in by_team_ref.items()}


def features(c, f, pos, team, opp, key, gkey):
    if not hasattr(c, "rf_all"):
        _prepare(c)
    zero = [0.0] * NREF
    gk = gkey or key
    ref = c.rf_ref.get((gk[0], gk[1], team))
    if not ref:
        return zero
    g = c.rf_all.before(key)
    if g["n"] <= 0:
        return zero
    lg = {m: g[m] / g["n"] for m in ("flags", "pf", "oh", "yds", "plays")}
    R = c.rf_byref[ref].before(key) if ref in c.rf_byref else {m: 0.0 for m in METRICS}

    def rate(m):
        return (R[m] + K_REF * lg[m]) / (R["n"] + K_REF) - lg[m]

    gc = c.gctx.get((gk[0], gk[1], team)) or {}
    sign = 1.0 if gc.get("home", 0.0) >= 0.5 else -1.0
    rf_home = sign * R["hs"] / (R["n"] + K_REF)
    tr = c.rf_byteamref.get((team, ref))
    if tr is not None:
        T = tr.before(key)
        rf_team = T["flags"] / (T["n"] + K_TEAM)
    else:
        rf_team = 0.0
    pf = rate("pf")
    return [1.0, rate("flags"), pf, rate("oh"), rate("yds"), rate("plays"), rf_home, rf_team,
            pf if pos in ("QB", "WR", "TE") else 0.0]

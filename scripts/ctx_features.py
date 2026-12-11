"""Extra model inputs built from data/ctx_*.csv plus the game logs: usage, pace, protection and pass rush,
rest and travel, referee tendency, and how the opponent defends the player's role (WR1, WR2, RB1 ...).
Every value uses only games played before the game being predicted."""
import bisect
import os
from collections import Counter, defaultdict

from fetch_props import read_csv

CTX_FEATURES = ["has_p", "snap4", "snap_trend", "tshare4", "ashare4", "rzt4", "rzc4", "glc4",
                "t_pass", "t_neutral", "t_plays", "ol_sack", "opp_plays", "opp_sack", "opp_hit",
                "rest", "opp_rest", "tz_shift", "short_wk", "ref_pen", "role_rel"]
STAT_KEYS = ("pass_yds", "completions", "pass_tds", "rush_yds", "carries", "receptions", "rec_yds", "tds")
P_FILE, T_FILE, G_FILE = "data/ctx_player_week.csv", "data/ctx_team_week.csv", "data/ctx_game_team.csv"


def _f(v):
    try:
        return float(v) if v not in ("", None) else None
    except ValueError:
        return None


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def prepare(c):
    """Loads the context files and builds role information. Call once after build_context."""
    c.pctx, c.pctx_keys, c.tctx, c.tctx_keys, c.gtctx = {}, {}, {}, {}, {}
    pw = read_csv(P_FILE) if os.path.exists(P_FILE) else []
    tw = read_csv(T_FILE) if os.path.exists(T_FILE) else []
    gt = read_csv(G_FILE) if os.path.exists(G_FILE) else []
    c.ctx_ok = bool(pw or tw or gt)
    tmp = defaultdict(list)
    for r in pw:
        try:
            k = (int(r["season"]), int(r["week"]))
        except (ValueError, KeyError):
            continue
        tmp[r["gsis_id"]].append((k, {"snap": _f(r.get("snap_pct")), "ts": _f(r.get("tgt_share")), "as": _f(r.get("air_share")),
                                      "rzt": _f(r.get("rz_tgt")), "rzc": _f(r.get("rz_car")), "glc": _f(r.get("gl_car"))}))
    for pid, lst in tmp.items():
        lst.sort(key=lambda x: x[0])
        c.pctx[pid] = [e for _, e in lst]
        c.pctx_keys[pid] = [k for k, _ in lst]
    tmp = defaultdict(list)
    tot = Counter()
    for r in tw:
        try:
            k = (int(r["season"]), int(r["week"]))
        except (ValueError, KeyError):
            continue
        d = {n: _f(r.get(n)) or 0.0 for n in ("plays", "pass_plays", "neutral", "neutral_pass", "dropbacks", "sacks", "hits",
                                             "def_dropbacks", "def_sacks", "def_hits")}
        tmp[r["team"]].append((k, d))
        for n, v in d.items():
            tot[n] += v
    for t, lst in tmp.items():
        lst.sort(key=lambda x: x[0])
        c.tctx[t] = [e for _, e in lst]
        c.tctx_keys[t] = [k for k, _ in lst]
    nteams = max(1, sum(len(v) for v in tmp.values()))
    c.lg = {"pass_rate": tot["pass_plays"] / tot["plays"] if tot["plays"] else 0.58,
            "neutral": tot["neutral_pass"] / tot["neutral"] if tot["neutral"] else 0.56,
            "plays": tot["plays"] / nteams if tot["plays"] else 63.0,
            "sack": tot["sacks"] / tot["dropbacks"] if tot["dropbacks"] else 0.065,
            "hit": tot["hits"] / tot["dropbacks"] if tot["dropbacks"] else 0.18}
    for r in gt:
        try:
            c.gtctx[(int(r["season"]), int(r["week"]), r["team"])] = {
                "rest": _f(r.get("rest")), "tz": _f(r.get("tz_shift")) or 0.0, "ref": _f(r.get("ref_pen")) or 0.0}
        except (ValueError, KeyError):
            continue
    # roles: WR1/WR2/WR3 by targets, RB1/RB2 by carries, TE1/TE2, QB
    by = defaultdict(list)
    for pid, gl in c.logs.items():
        pos = c.info[pid]["pos"]
        for g in gl:
            by[(g["season"], g["week"], g["team"], pos)].append((pid, g))
    role_of = {}
    for (s, w, t, pos), lst in by.items():
        if pos == "QB":
            for pid, g in lst:
                role_of[(pid, s, w)] = "QB"
            continue
        field = "carries" if pos == "RB" else "targets"
        lst.sort(key=lambda x: -x[1][field])
        for rank, (pid, g) in enumerate(lst):
            cap = 2 if pos in ("RB", "TE") else 3
            role_of[(pid, s, w)] = pos + str(min(rank + 1, cap))
    c.proles = {pid: [role_of.get((pid, g["season"], g["week"]), "") for g in gl] for pid, gl in c.logs.items()}
    ra = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: defaultdict(float))))
    for pid, gl in c.logs.items():
        for g, role in zip(gl, c.proles[pid]):
            slot = ra[g["opp"]][(g["season"], g["week"])][role]
            for k in STAT_KEYS:
                slot[k] += g[k]
    c.ra_vals = {}
    per = defaultdict(list)
    for opp, ks in c.allowed_keys.items():
        c.ra_vals[opp] = [ra[opp][k] for k in ks]
        for d in c.ra_vals[opp]:
            for role, v in d.items():
                for k in STAT_KEYS:
                    per[(role, k)].append(v[k])
    c.lgrole = {k: (sum(v) / len(v)) for k, v in per.items() if v}


def _team_before(c, team, key, n):
    ks = c.tctx_keys.get(team)
    if not ks:
        return []
    j = bisect.bisect_left(ks, key)
    return c.tctx[team][max(0, j - n):j]


def _ratio(rows, a, b, default):
    den = sum(r[b] for r in rows)
    return sum(r[a] for r in rows) / den if den > 0 else default


def features(c, pid, pos, stat, team, opp, key, i, gkey):
    """Values for CTX_FEATURES for a game coming after the player's first i games."""
    lg = getattr(c, "lg", None) or {"pass_rate": 0.58, "neutral": 0.56, "plays": 63.0, "sack": 0.065, "hit": 0.18}
    ents = []
    ks = c.pctx_keys.get(pid)
    if ks:
        j = bisect.bisect_left(ks, key)
        ents = c.pctx[pid][max(0, j - 6):j]
    last4 = ents[-4:]

    def vals(es, k):
        return [e[k] for e in es if e.get(k) is not None]
    snaps6 = vals(ents, "snap")
    snap_trend = (_mean(vals(ents[-2:], "snap")) - _mean(snaps6)) if len(snaps6) >= 3 and vals(ents[-2:], "snap") else 0.0
    tm = _team_before(c, team, key, 6)
    tm8 = _team_before(c, team, key, 8)
    op6 = _team_before(c, opp, key, 6)
    op8 = _team_before(c, opp, key, 8)
    gt = c.gtctx.get((int(gkey[0]), int(gkey[1]), team), {})
    go = c.gtctx.get((int(gkey[0]), int(gkey[1]), opp), {})
    rest = gt.get("rest") if gt.get("rest") is not None else 7.0
    # how the opponent defends this player's role, relative to the league
    roles = [r for r in c.proles.get(pid, [])[max(0, i - 4):i] if r]
    role_rel = 1.0
    if roles:
        counts = Counter(roles)
        role = max(counts, key=lambda r: (counts[r], len(roles) - roles[::-1].index(r)))
        akey = "tds" if stat == "anytime_td" else stat
        lgv = c.lgrole.get((role, akey), 0.0)
        ksd = c.allowed_keys.get(opp, [])
        j = bisect.bisect_left(ksd, key)
        window = c.ra_vals.get(opp, [])[max(0, j - 8):j]
        if lgv > 0 and len(window) >= 3:
            role_rel = (sum(w.get(role, {}).get(akey, 0.0) for w in window) / len(window)) / lgv
    d = {"has_p": 1.0 if ents else 0.0,
         "snap4": _mean(vals(last4, "snap")) or 0.0, "snap_trend": snap_trend,
         "tshare4": _mean(vals(last4, "ts")) or 0.0, "ashare4": _mean(vals(last4, "as")) or 0.0,
         "rzt4": _mean(vals(last4, "rzt")) or 0.0, "rzc4": _mean(vals(last4, "rzc")) or 0.0,
         "glc4": _mean(vals(last4, "glc")) or 0.0,
         "t_pass": _ratio(tm, "pass_plays", "plays", lg["pass_rate"]),
         "t_neutral": _ratio(tm, "neutral_pass", "neutral", lg["neutral"]),
         "t_plays": _mean([r["plays"] for r in tm]) if tm else lg["plays"],
         "ol_sack": _ratio(tm8, "sacks", "dropbacks", lg["sack"]),
         "opp_plays": _mean([r["plays"] for r in op6]) if op6 else lg["plays"],
         "opp_sack": _ratio(op8, "def_sacks", "def_dropbacks", lg["sack"]),
         "opp_hit": _ratio(op8, "def_hits", "def_dropbacks", lg["hit"]),
         "rest": rest, "opp_rest": go.get("rest") if go.get("rest") is not None else 7.0,
         "tz_shift": gt.get("tz", 0.0), "short_wk": 1.0 if rest <= 5 else 0.0, "ref_pen": gt.get("ref", 0.0),
         "role_rel": role_rel}
    return [d[n] for n in CTX_FEATURES]

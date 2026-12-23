"""Role-change inputs for Model E (tracking only): signs that a player's job just changed.
  re_gap      team games the player missed since his last game (capped at 6); 0 for a player who played last game
  re_ret      1 if he is coming back after missing 2 or more team games
  re_d_tgt    targets in his last game compared with the 3 games before it (as a share of that average)
  re_d_car    carries in his last game compared with the 3 games before it
  re_d_att    pass attempts in his last game compared with the 3 games before it
  re_snap_d   snap share in his last game minus his average over the 3 games before it
  re_qb_share (quarterbacks) his share of his team's pass attempts over its last 3 games
  re_qb_new   1 if the team's main passer in its last game was not its main passer in the 3 games before that
Every value uses only games played before the game being predicted."""
import bisect
from collections import defaultdict

ROLE_FEATURES = ["re_gap", "re_ret", "re_d_tgt", "re_d_car", "re_d_att", "re_snap_d", "re_qb_share", "re_qb_new"]
NROLE = len(ROLE_FEATURES)


def _prepare(c):
    """(season, week, team) -> {player: pass attempts} for every game in the logs."""
    c.rl_att = defaultdict(dict)
    for pid, gl in c.logs.items():
        for g in gl:
            c.rl_att[(g["season"], g["week"], g["team"])][pid] = g["attempts"]


def _delta(gl, i, field):
    """Last game's value against the average of the 3 games before it, relative to that average."""
    if i < 2:
        return 0.0
    last = gl[i - 1][field]
    prev = [g[field] for g in gl[max(0, i - 4):i - 1]]
    base = sum(prev) / len(prev) if prev else 0.0
    return (last - base) / max(base, 1.0)


def _top_passer(c, team, k):
    d = c.rl_att.get((k[0], k[1], team))
    if not d:
        return None
    pid, att = max(d.items(), key=lambda x: x[1])
    return pid if att >= 5 else None


def features(c, pid, i, pos, team, key):
    if not hasattr(c, "rl_att"):
        _prepare(c)
    gl = c.logs[pid]
    zero = [0.0] * NROLE
    if i < 1:
        return zero
    tk = c.team_keys.get(team, [])
    gap = 0.0
    last = c.keys[pid][i - 1]
    if gl[i - 1]["team"] == team and last < key:
        gap = float(max(0, bisect.bisect_left(tk, key) - bisect.bisect_right(tk, last)))
    gap = min(gap, 6.0)
    snap_d = 0.0
    ks = c.pctx_keys.get(pid) if hasattr(c, "pctx_keys") else None
    if ks:
        j = bisect.bisect_left(ks, key)
        ents = [e["snap"] for e in c.pctx[pid][max(0, j - 4):j]]
        if len(ents) >= 3 and ents[-1] is not None:
            prev = [v for v in ents[:-1] if v is not None]
            if prev:
                snap_d = ents[-1] - sum(prev) / len(prev)
    qb_share = 0.0
    qb_new = 0.0
    prior = tk[:bisect.bisect_left(tk, key)]
    if prior:
        if pos == "QB":
            mine = tot = 0.0
            for k in prior[-3:]:
                d = c.rl_att.get((k[0], k[1], team), {})
                mine += d.get(pid, 0.0)
                tot += sum(d.values())
            qb_share = mine / tot if tot > 0 else 0.0
        if len(prior) >= 4:
            now = _top_passer(c, team, prior[-1])
            before = defaultdict(float)
            for k in prior[-4:-1]:
                for p, a in c.rl_att.get((k[0], k[1], team), {}).items():
                    before[p] += a
            if now is not None and before:
                qb_new = 0.0 if max(before.items(), key=lambda x: x[1])[0] == now else 1.0
    return [gap, 1.0 if gap >= 2 else 0.0, _delta(gl, i, "targets"), _delta(gl, i, "carries"),
            _delta(gl, i, "attempts"), snap_d, qb_share, qb_new]

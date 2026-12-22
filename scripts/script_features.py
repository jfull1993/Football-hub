"""Game-script inputs for Model C: how many plays a game is likely to have and how much of that is passing versus
running, given who is favored.

Every value uses only games played before the game being predicted, plus the spread that is known before kickoff.
Nothing here is shared with Model B+; Model C adds these columns to Model B and nothing else, so its score can be
compared cleanly with B and B+."""
import bisect

SCRIPT_FEATURES = ["fav_qb", "fav_rb", "fav_wr", "fav_te", "exp_plays", "script_pass", "script_att",
                   "script_rush", "exp_touch"]
NSCRIPT = len(SCRIPT_FEATURES)
HIST_GAMES = 16        # past games used for the team's pass rate when favored / underdog
BIG = 3.0              # a spread this big counts as a real favorite or underdog
FULL = 6.0             # at this spread the script rate gets full weight
SHRINK_PLAYS = 150.0   # plays of "pull toward the team's overall rate" (about 2.5 games)


def _prepare(c):
    """Per team: the games with the team's spread, plays and passing plays, in time order."""
    c.sc_keys, c.sc_hist = {}, {}
    for team, ks in getattr(c, "tctx_keys", {}).items():
        rows = []
        for k, e in zip(ks, c.tctx[team]):
            gc = c.gctx.get((k[0], k[1], team))
            fav = gc.get("fav") if gc else None
            rows.append((k, fav, e.get("plays", 0.0), e.get("pass_plays", 0.0)))
        c.sc_keys[team] = [r[0] for r in rows]
        c.sc_hist[team] = rows


def _team_games(c, team, key, n):
    ks = c.sc_keys.get(team)
    if not ks:
        return []
    j = bisect.bisect_left(ks, key)
    return c.sc_hist[team][max(0, j - n):j]


def _per_game(c, team, key, field, n=4):
    """Average of a per-game total (attempts or carries) over the team's last n games before `key`."""
    ks = getattr(c, "eff_keys", {}).get(team)
    if not ks:
        return 0.0
    j = bisect.bisect_left(ks, key)
    rows = c.eff_off[team][max(0, j - n):j]
    return sum(r.get(field, 0.0) for r in rows) / len(rows) if rows else 0.0


def features(c, f, pos, team, opp, key, fav):
    """Values for SCRIPT_FEATURES. `f` is the feature dictionary built in make_row (it holds car4, tgt4, att4)."""
    if not hasattr(c, "sc_hist"):
        _prepare(c)
    lg = getattr(c, "lg", None) or {"pass_rate": 0.58, "plays": 63.0}
    fav = fav or 0.0
    flags = {"QB": 0, "RB": 1, "WR": 2, "TE": 3}
    fx = [0.0, 0.0, 0.0, 0.0]
    if pos in flags:
        fx[flags[pos]] = fav
    mine = _team_games(c, team, key, 6)
    theirs = _team_games(c, opp, key, 6)
    my_plays = sum(r[2] for r in mine) / len(mine) if mine else lg["plays"]
    op_plays = sum(r[2] for r in theirs) / len(theirs) if theirs else lg["plays"]
    exp_plays = (my_plays + op_plays) / 2
    hist = _team_games(c, team, key, HIST_GAMES)
    pl, pp = sum(r[2] for r in hist), sum(r[3] for r in hist)
    overall = pp / pl if pl > 0 else lg["pass_rate"]
    script_pass = overall
    if abs(fav) >= BIG:
        same = [r for r in hist if r[1] is not None and (r[1] >= BIG if fav > 0 else r[1] <= -BIG)]
        spl, spp = sum(r[2] for r in same), sum(r[3] for r in same)
        bucket = (spp + overall * SHRINK_PLAYS) / (spl + SHRINK_PLAYS)
        w = min(1.0, abs(fav) / FULL)
        script_pass = (1 - w) * overall + w * bucket
    att = exp_plays * script_pass
    rush = exp_plays * (1 - script_pass)
    team_att4, team_car4 = _per_game(c, team, key, "att"), _per_game(c, team, key, "car")
    tgt_share = min(0.5, f["tgt4"] / team_att4) if team_att4 > 0 else 0.0
    car_share = min(1.0, f["car4"] / team_car4) if team_car4 > 0 else 0.0
    if pos == "QB":
        touch = att
    elif pos == "RB":
        touch = car_share * rush + tgt_share * att
    else:
        touch = tgt_share * att
    return fx + [exp_plays, script_pass, att, rush, touch]

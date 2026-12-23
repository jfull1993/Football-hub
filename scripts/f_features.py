"""New inputs for Model F (tracking only). Model F = Model B+ (all its context inputs) + the role-change inputs of
Model E + the inputs below, none of which any other model uses.

Team tendencies (the team's last 16 games, pulled toward the league average; shown as the difference from the league):
  f_go4          how often the team goes for it on 4th and 3 or less in the middle of the field
  f_trail_pass   share of plays that are passes when trailing by 7 or more
  f_lead_pass    share of plays that are passes when leading by 7 or more
  f_state_pass   the two above blended by the spread: the underdog's trailing rate, the favorite's leading rate
  f_rz_pass      share of plays inside the 20 that are passes
  f_gtg_rush     share of plays inside the 5 that are runs
  f_sg           share of plays from shotgun
  f_t_adot       average air yards per pass attempt
Player quality (his last 6 games; receivers use targets, quarterbacks use their own throws):
  f_p_adot       air yards per target (or per attempt)
  f_p_deep       share of targets (or attempts) that travel 20+ air yards
  f_p_yac        yards after the catch per reception (receivers only)
  f_qb_sack      quarterback's sacks per dropback (quarterbacks only)
  f_qb_scr       quarterback's scrambles per dropback (quarterbacks only)
Red zone:
  f_rz_share     his share of the team's red-zone targets and carries in its last 4 games
  f_gl_share     his share of the team's goal-line carries in its last 4 games
Defense against his position:
  f_dp_ypt       yards per target the opponent allowed to his position group (last 8 games), against the league
  f_dp_vol       targets per game the opponent allowed to his position group, against the league
  f_dp_ypc       yards per carry the opponent allowed to running backs and quarterbacks, against the league
Offensive line (starters are linemen who played at least half the snaps in the team's last game):
  f_ol_miss      starters from the last game who are missing now (from the game's snap counts in past games;
                 from the injury report for the coming game)
  f_ol_cont      how many of the five starters stayed the same from game to game over the last 3 games (0 to 1)
  f_ol_miss_pass f_ol_miss for quarterbacks, receivers and tight ends
  f_ol_miss_run  f_ol_miss for running backs
Efficiency and style (team numbers use the last 8 games, player numbers the last 6):
  f_t_epa_p, f_t_epa_r   team EPA per pass play and per run play
  f_t_succ               team success rate
  f_d_epa_p, f_d_epa_r   EPA per pass and run play the opponent's defense has allowed
  f_t_nohud, f_ed_pass   no-huddle rate; pass rate on 1st and 2nd down in close games
  f_t_deep, f_t_outrun   share of passes thrown deep; share of runs outside the middle
  f_p_epa                EPA per dropback (QB), per target (WR, TE) or per touch (RB)
  f_p_cpoe               quarterback's completion rate above expected
  f_p_xyac               yards after the catch beyond what was expected (WR, TE, RB)
Schedule:
  f_prime, f_thu, f_mon, f_sat, f_div, f_late (week 17 or later, when starters can rest)
Every value uses only games played before the game being predicted, except the linemen who played in that game itself,
which is the same information the injury report and inactive list give before kickoff."""
import bisect
import os
from collections import defaultdict

from fetch_props import norm_name, read_csv
from fetch_splits import norm_team

FNEW = ["f_go4", "f_trail_pass", "f_lead_pass", "f_state_pass", "f_rz_pass", "f_gtg_rush", "f_sg", "f_t_adot",
        "f_p_adot", "f_p_deep", "f_p_yac", "f_qb_sack", "f_qb_scr", "f_rz_share", "f_gl_share",
        "f_dp_ypt", "f_dp_vol", "f_dp_ypc", "f_ol_miss", "f_ol_cont", "f_ol_miss_pass", "f_ol_miss_run",
        "f_t_epa_p", "f_t_epa_r", "f_t_succ", "f_d_epa_p", "f_d_epa_r", "f_t_nohud", "f_ed_pass", "f_t_deep", "f_t_outrun",
        "f_p_epa", "f_p_cpoe", "f_p_xyac",
        "f_prime", "f_thu", "f_mon", "f_sat", "f_div", "f_late"]
NF = len(FNEW)
T_FILE, P_FILE, O_FILE = "data/ctx_extra_team.csv", "data/ctx_extra_player.csv", "data/ctx_extra_ol.csv"
INJURIES = "data/injuries_latest.csv"
OL_POS = {"T", "G", "C", "OT", "OG", "OL", "LT", "RT", "LG", "RG"}
TEAM_METRICS = ("plays", "go_opp", "go_n", "trail_n", "trail_pass", "lead_n", "lead_pass", "rz_n", "rz_pass",
                "gtg_n", "gtg_rush", "sg", "att", "air", "epa_p", "epa_pn", "epa_r", "epa_rn", "succ", "succ_n", "nohud",
                "ed_n", "ed_pass", "dpass", "pl_n", "out_r", "rl_n", "d_epa_p", "d_epa_pn", "d_epa_r", "d_epa_rn")
PL_METRICS = ("tg", "air", "deep", "rec", "yac", "att", "pair", "pdeep", "sk", "scr",
              "t_epa", "cpoe", "cpoe_n", "xyac", "xyac_n", "car", "r_epa", "pepa")
POS_GROUPS = ("QB", "RB", "WR", "TE")


def _f(v):
    try:
        return float(v) if v not in ("", None) else 0.0
    except ValueError:
        return 0.0


class _Cum:
    """Running totals over rows ordered by game key."""
    def __init__(self, rows, metrics):
        rows.sort(key=lambda r: r[0])
        self.keys = [r[0] for r in rows]
        self.cum = {m: [0.0] for m in metrics}
        for _, d in rows:
            for m in metrics:
                self.cum[m].append(self.cum[m][-1] + d.get(m, 0.0))

    def window(self, key, n):
        j = bisect.bisect_left(self.keys, key)
        lo = max(0, j - n)
        return {m: v[j] - v[lo] for m, v in self.cum.items()}, j - lo


def _key(r):
    try:
        return (int(r["season"]), int(r["week"]))
    except (ValueError, KeyError):
        return None


def _prepare(c):
    c.fx_t, c.fx_tday, c.fx_p, c.fx_ol = {}, {}, {}, {}
    c.fx_ok = False
    tot = defaultdict(float)
    if os.path.exists(T_FILE):
        tmp = defaultdict(list)
        for r in read_csv(T_FILE):
            k = _key(r)
            if k is None:
                continue
            d = {m: _f(r.get(m)) for m in TEAM_METRICS + ("rz_tgt", "rz_car", "gl_car")}
            tmp[r["team"]].append((k, d))
            c.fx_tday[(r["team"], k)] = d
            for m in TEAM_METRICS:
                tot[m] += d[m]
        c.fx_t = {t: _Cum(v, TEAM_METRICS) for t, v in tmp.items()}
        c.fx_ok = True
    ptot = defaultdict(float)
    if os.path.exists(P_FILE):
        tmp = defaultdict(list)
        for r in read_csv(P_FILE):
            k = _key(r)
            if k is None:
                continue
            d = {m: _f(r.get(m)) for m in PL_METRICS}
            tmp[r["gsis_id"]].append((k, d))
            for m in PL_METRICS:
                ptot[m] += d[m]
        c.fx_p = {p: _Cum(v, PL_METRICS) for p, v in tmp.items()}
        c.fx_ok = True
    d = lambda a, b, default: (a / b) if b > 0 else default
    c.fx_lg = {"go4": d(tot["go_n"], tot["go_opp"], 0.3), "trail": d(tot["trail_pass"], tot["trail_n"], 0.62),
               "lead": d(tot["lead_pass"], tot["lead_n"], 0.45), "rz": d(tot["rz_pass"], tot["rz_n"], 0.5),
               "gtg": d(tot["gtg_rush"], tot["gtg_n"], 0.6), "sg": d(tot["sg"], tot["plays"], 0.6),
               "adot": d(tot["air"], tot["att"], 7.5),
               "epa_p": d(tot["epa_p"], tot["epa_pn"], 0.0), "epa_r": d(tot["epa_r"], tot["epa_rn"], 0.0),
               "succ": d(tot["succ"], tot["succ_n"], 0.45), "nohud": d(tot["nohud"], tot["plays"], 0.05),
               "ed": d(tot["ed_pass"], tot["ed_n"], 0.5), "deep": d(tot["dpass"], tot["pl_n"], 0.2),
               "outr": d(tot["out_r"], tot["rl_n"], 0.6),
               "rec_epa": d(ptot["t_epa"], ptot["tg"], 0.0), "run_epa": d(ptot["r_epa"], ptot["car"], 0.0),
               "cpoe": d(ptot["cpoe"], ptot["cpoe_n"], 0.0), "q_epa": d(ptot["pepa"], ptot["att"] + ptot["sk"], 0.0),
               "p_adot": d(ptot["air"], ptot["tg"], 8.5), "p_deep": d(ptot["deep"], ptot["tg"], 0.12),
               "p_yac": d(ptot["yac"], ptot["rec"], 4.8),
               "q_adot": d(ptot["pair"], ptot["att"], 7.5), "q_deep": d(ptot["pdeep"], ptot["att"], 0.12),
               "sk": d(ptot["sk"], ptot["att"] + ptot["sk"], 0.065),
               "scr": d(ptot["scr"], ptot["att"] + ptot["sk"] + ptot["scr"], 0.03)}
    # offensive line: team-game -> {player: snap share}
    c.fx_out = defaultdict(set)
    if os.path.exists(O_FILE):
        for r in read_csv(O_FILE):
            k = _key(r)
            if k is None:
                continue
            c.fx_ol.setdefault((r["team"], k), {})[r["player"]] = _f(r.get("snap_pct"))
        c.fx_ok = True
    if os.path.exists(INJURIES):
        for r in read_csv(INJURIES):
            s = (r.get("status") or "").lower()
            if (r.get("position") or "").upper() in OL_POS and ("out" in s or "doubtful" in s or "reserve" in s or s == "ir"):
                c.fx_out[norm_team(r.get("team") or "")].add(norm_name(r.get("player")))
    # what each defense allowed to each position group, game by game
    pa = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0.0, 0.0, 0.0])))
    for pid, gl in c.logs.items():
        pos = c.info[pid]["pos"]
        if pos not in POS_GROUPS:
            continue
        for g in gl:
            a = pa[g["opp"]][(g["season"], g["week"])][pos]
            a[0] += g["targets"]
            a[1] += g["rec_yds"]
            a[2] += g["carries"]
            a[3] += g["rush_yds"]
            a[4] += 1.0
    c.fx_pa_keys, c.fx_pa = {}, {}
    sums = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    ngames = 0
    for opp, d in pa.items():
        ks = sorted(d)
        c.fx_pa_keys[opp] = ks
        c.fx_pa[opp] = [{pos: list(v) for pos, v in d[k].items()} for k in ks]
        for k in ks:
            ngames += 1
            for pos, v in d[k].items():
                for j in range(4):
                    sums[pos][j] += v[j]
    c.fx_pa_lg = {pos: {"vol": v[0] / ngames if ngames else 0.0, "ypt": v[1] / v[0] if v[0] else 7.0,
                        "ypc": v[3] / v[2] if v[2] else 4.3} for pos, v in sums.items()}
    c.fx_pdict = {}


def _shrunk(a, b, lg, k):
    """Rate a/b pulled toward the league rate lg by k virtual observations, as a difference from lg."""
    return (a + k * lg) / (b + k) - lg


def features(c, pid, pos, team, opp, key, gkey):
    if not hasattr(c, "fx_t"):
        _prepare(c)
    gk = gkey or key
    lg = c.fx_lg
    out = dict.fromkeys(FNEW, 0.0)
    # ---- team tendencies
    tw = c.fx_t.get(team)
    if tw is not None:
        s, n = tw.window(key, 16)
        if n >= 3:
            out["f_go4"] = _shrunk(s["go_n"], s["go_opp"], lg["go4"], 6)
            out["f_trail_pass"] = _shrunk(s["trail_pass"], s["trail_n"], lg["trail"], 40)
            out["f_lead_pass"] = _shrunk(s["lead_pass"], s["lead_n"], lg["lead"], 40)
            out["f_rz_pass"] = _shrunk(s["rz_pass"], s["rz_n"], lg["rz"], 25)
            out["f_gtg_rush"] = _shrunk(s["gtg_rush"], s["gtg_n"], lg["gtg"], 8)
            out["f_sg"] = _shrunk(s["sg"], s["plays"], lg["sg"], 100)
            gc = c.gctx.get((int(gk[0]), int(gk[1]), team)) or {}
            fav = gc.get("fav")
            w = min(1.0, max(0.0, 0.5 - (fav if fav is not None else 0.0) / 14.0))
            out["f_state_pass"] = w * out["f_trail_pass"] + (1 - w) * out["f_lead_pass"]
        s8, n8 = tw.window(key, 8)
        if n8 >= 3:
            out["f_t_adot"] = _shrunk(s8["air"], s8["att"], lg["adot"], 60)
            out["f_t_epa_p"] = _shrunk(s8["epa_p"], s8["epa_pn"], lg["epa_p"], 80)
            out["f_t_epa_r"] = _shrunk(s8["epa_r"], s8["epa_rn"], lg["epa_r"], 80)
            out["f_t_succ"] = _shrunk(s8["succ"], s8["succ_n"], lg["succ"], 120)
            out["f_t_nohud"] = _shrunk(s8["nohud"], s8["plays"], lg["nohud"], 100)
            out["f_ed_pass"] = _shrunk(s8["ed_pass"], s8["ed_n"], lg["ed"], 60)
            out["f_t_deep"] = _shrunk(s8["dpass"], s8["pl_n"], lg["deep"], 60)
            out["f_t_outrun"] = _shrunk(s8["out_r"], s8["rl_n"], lg["outr"], 40)
    ow = c.fx_t.get(opp)
    if ow is not None:
        so, no = ow.window(key, 8)
        if no >= 3:
            out["f_d_epa_p"] = _shrunk(so["d_epa_p"], so["d_epa_pn"], lg["epa_p"], 80)
            out["f_d_epa_r"] = _shrunk(so["d_epa_r"], so["d_epa_rn"], lg["epa_r"], 80)
    # ---- player quality
    pw = c.fx_p.get(pid)
    if pw is not None:
        s, n = pw.window(key, 6)
        if n >= 2:
            if pos == "QB":
                out["f_p_adot"] = _shrunk(s["pair"], s["att"], lg["q_adot"], 60)
                out["f_p_deep"] = _shrunk(s["pdeep"], s["att"], lg["q_deep"], 60)
            else:
                out["f_p_adot"] = _shrunk(s["air"], s["tg"], lg["p_adot"], 10)
                out["f_p_deep"] = _shrunk(s["deep"], s["tg"], lg["p_deep"], 10)
                out["f_p_yac"] = _shrunk(s["yac"], s["rec"], lg["p_yac"], 8)
        s6, n6 = pw.window(key, 6)
        if n6 >= 2:
            if pos == "QB":
                out["f_p_epa"] = _shrunk(s6["pepa"], s6["att"] + s6["sk"], lg["q_epa"], 80)
                out["f_p_cpoe"] = _shrunk(s6["cpoe"], s6["cpoe_n"], lg["cpoe"], 60) / 100.0
            elif pos == "RB":
                out["f_p_epa"] = _shrunk(s6["r_epa"] + s6["t_epa"], s6["car"] + s6["tg"], lg["run_epa"], 25)
                out["f_p_xyac"] = _shrunk(s6["yac"] - s6["xyac"], s6["xyac_n"], 0.0, 8) if s6["xyac_n"] >= 3 else 0.0
            else:
                out["f_p_epa"] = _shrunk(s6["t_epa"], s6["tg"], lg["rec_epa"], 12)
                out["f_p_xyac"] = _shrunk(s6["yac"] - s6["xyac"], s6["xyac_n"], 0.0, 8) if s6["xyac_n"] >= 3 else 0.0
        if pos == "QB":
            s, n = pw.window(key, 8)
            if n >= 2:
                out["f_qb_sack"] = _shrunk(s["sk"], s["att"] + s["sk"], lg["sk"], 60)
                out["f_qb_scr"] = _shrunk(s["scr"], s["att"] + s["sk"] + s["scr"], lg["scr"], 60)
    # ---- red-zone share of the team's work
    tk = c.team_keys.get(team, [])
    j = bisect.bisect_left(tk, key)
    prev = tk[max(0, j - 4):j]
    ks = getattr(c, "pctx_keys", {}).get(pid)
    if prev and ks:
        pe = dict(zip(ks, c.pctx[pid]))
        pt = pg = tt = tg = 0.0
        for k in prev:
            td = c.fx_tday.get((team, k))
            e = pe.get(k)
            if td is None:
                continue
            tt += td["rz_tgt"] + td["rz_car"]
            tg += td["gl_car"]
            if e is not None:
                pt += (e.get("rzt") or 0.0) + (e.get("rzc") or 0.0)
                pg += e.get("glc") or 0.0
        out["f_rz_share"] = pt / (tt + 3.0)
        out["f_gl_share"] = pg / (tg + 2.0)
    # ---- how the opponent defends his position group
    if pos in c.fx_pa_lg:
        oks = c.fx_pa_keys.get(opp, [])
        oj = bisect.bisect_left(oks, key)
        window = c.fx_pa.get(opp, [])[max(0, oj - 8):oj]
        L = c.fx_pa_lg[pos]
        if len(window) >= 3:
            rows = [w.get(pos) for w in window if w.get(pos)]
            tg_, ry, ca, ru = (sum(r[i] for r in rows) for i in (0, 1, 2, 3)) if rows else (0.0, 0.0, 0.0, 0.0)
            if pos != "QB" and L["vol"] > 0:
                out["f_dp_vol"] = (tg_ / len(window)) / L["vol"] - 1.0
                out["f_dp_ypt"] = (ry + 25 * L["ypt"]) / (tg_ + 25) / L["ypt"] - 1.0
            if pos in ("RB", "QB"):
                out["f_dp_ypc"] = (ru + 30 * L["ypc"]) / (ca + 30) / L["ypc"] - 1.0
    # ---- offensive line
    if c.fx_ol and j >= 1:
        last = c.fx_ol.get((team, tk[j - 1]))
        if last:
            starters = {p for p, v in last.items() if v >= 0.5}
            cur = c.fx_ol.get((team, (int(gk[0]), int(gk[1]))))
            if cur is not None:
                miss = float(len(starters - set(cur)))
            else:
                miss = float(len(starters & c.fx_out.get(team, set())))
            out["f_ol_miss"] = miss
            out["f_ol_miss_pass"] = miss if pos in ("QB", "WR", "TE") else 0.0
            out["f_ol_miss_run"] = miss if pos == "RB" else 0.0
            same, cnt = 0.0, 0
            for a in range(max(1, j - 3), j):
                x, y = c.fx_ol.get((team, tk[a])), c.fx_ol.get((team, tk[a - 1]))
                if x and y:
                    sx = {p for p, v in x.items() if v >= 0.5}
                    sy = {p for p, v in y.items() if v >= 0.5}
                    same += len(sx & sy) / 5.0
                    cnt += 1
            out["f_ol_cont"] = same / cnt if cnt else 0.0
    # ---- schedule
    g = c.games.get((str(gk[0]), str(gk[1]), team)) or {}
    wd, gt = (g.get("weekday") or ""), (g.get("gametime") or "")
    out["f_prime"] = 1.0 if gt >= "19:00" else 0.0
    out["f_thu"] = 1.0 if wd == "Thursday" else 0.0
    out["f_mon"] = 1.0 if wd == "Monday" else 0.0
    out["f_sat"] = 1.0 if wd == "Saturday" else 0.0
    out["f_div"] = 1.0 if str(g.get("div_game") or "") in ("1", "1.0") else 0.0
    out["f_late"] = 1.0 if int(gk[1]) >= 17 else 0.0
    return [out[n] for n in FNEW]

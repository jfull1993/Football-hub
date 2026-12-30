"""Our own offensive line grades, built from free nflverse data. Rebuilt each run; changes nothing else in the hub.

Writes:
  data/grades_olu_games.csv    one row per team's line per game          (the "Lines" page: units)
  data/grades_olu_seasons.csv  one row per team's line per season (with rank)
  data/grades_olp_games.csv    one row per lineman per game               (the "OL" page: individual linemen)
  data/grades_olp_seasons.csv  one row per lineman per season (with rank)

Nobody outside PFF knows which lineman gave up a given pressure, so these grades work on the five linemen together.
  Pass blocking grade  sacks, hits on the quarterback (not sacks), pressures (where the participation file exists, 2022-2025) and EPA per dropback,
                       each adjusted for how strong a pass rush the line faced.   Weights: sack rate 30, hit rate 25, pressure rate 25, EPA 20.
  Run blocking grade   EPA per rush (adjusted for the run defense faced) 40, success rate 25, explosive runs (10+ yards) 15, stuffed runs (0 or fewer) 20.
  Grade                the average of the two.
A lineman's own grade is the grade of the line in the games he played, weighted by how much of each game he was on the field. On top of that:
  with/without    how the line's grades changed in games he played compared with games he missed (needs 4 games with and 3 without)
  on/off           the same comparison play by play, from the participation file (2022-2025 only)
His grade moves by half of the with/without gap (at most 6 points either way).
If a source is missing for a game, its weight is spread over the rest. Garbage time (win probability under 5% or over 95%) is left out of the adjusted stats.

These grades describe results. They cannot separate the line from the quarterback, the backs, the scheme or the pass rush it faced."""
import csv
import io
import sys
from collections import Counter, defaultdict

import fetch_qb_grades as base
import fetch_rb_grades as rb
import ol_sources as src
from fetch_context import PBP_URLS, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float

GT_LOW, GT_HIGH = 0.05, 0.95
OL_PEN = {"False Start", "Offensive Holding", "Ineligible Downfield Pass"}
MIN_UNIT = {"game": 30, "season": 300}   # plays
MIN_PLAYER = {"game": 20, "season": 200}  # offensive snaps
WO_K = 4        # games of league-average play mixed into the with/without gap
WO_WITH, WO_OFF = 4, 3
OO_K = 100      # plays mixed into the on/off gap
WO_CAP = 6.0

# metric -> (weight, +1 higher is better / -1 lower is better, component grade name)
PASS = {"adj_sack": (0.30, -1, "g_sack"), "adj_hit": (0.25, -1, "g_hit"), "adj_press": (0.25, -1, "g_press"), "adj_epa_db": (0.20, 1, "g_pepa")}
RUN = {"adj_epa_r": (0.40, 1, "g_repa"), "succ_r": (0.25, 1, "g_rsucc"), "expl_r": (0.15, 1, "g_rexpl"), "stuff_r": (0.20, -1, "g_rstuff")}

IDS_G = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"]
IDS_S = ["season", "gsis_id", "name", "team", "games"]
VOL_U = ["plays", "dropbacks", "rushes", "sacks", "hits", "rush_yards", "pnl"]
VOL_P = ["snaps", "share", "pass_n", "run_n", "pnl_p"] + VOL_U
METRICS = ["adj_sack", "adj_hit", "adj_press", "adj_epa_db", "adj_epa_r", "succ_r", "expl_r", "stuff_r"]
COUNTS = ["skn", "htn", "pen", "prn", "ren", "rl_n", "rm_n", "rr_n", "pw_n", "bx_n", "tt_n", "nb_n", "pa_n", "pr_raw_n", "cont_n"]
CTX = ["sack_rate", "hit_rate", "press_raw", "epa_db", "ttt", "pa_rate", "blitz_rate", "epa_r", "ypc", "epa_left", "epa_mid", "epa_right", "power", "box8_rate", "pen_100", "cont"]
CTX_P = ["starts", "avail", "pen_1k", "wo_pass", "wo_run", "wo_n", "oo_press", "oo_run", "oo_n"]
COMPS = [v[2] for v in list(PASS.values()) + list(RUN.values())]
GRADE_COLS = ["pass_grade", "run_grade", "grade"]
U_G = IDS_G + VOL_U + METRICS + COUNTS + CTX + COMPS + GRADE_COLS + ["sample"]
U_S = IDS_S + VOL_U + METRICS + COUNTS + CTX + COMPS + GRADE_COLS + ["rank", "sample"]
P_G = IDS_G + VOL_P + METRICS + COUNTS + CTX + COMPS + GRADE_COLS + ["sample"]
P_S = IDS_S + VOL_P + METRICS + COUNTS + CTX + CTX_P + COMPS + GRADE_COLS + ["rank", "sample"]
ROUND = {"ttt": 2, "ypc": 2, "cont": 2, "pen_100": 2, "pen_1k": 2, "share": 3, "pass_n": 1, "run_n": 1, "wo_pass": 2, "wo_run": 2, "oo_press": 2, "oo_run": 3, "epa_r": 3, "epa_db": 3,
         "epa_left": 3, "epa_mid": 3, "epa_right": 3}
KINDS = ("sk", "ht", "pe", "pr", "re")


def process(text, ol_ids, part, ftn, u, meta, ppen, tabs, po_p, pt_p, po_r, pt_r):
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
            continue
        season, week, gid = int(float(row["season"])), int(float(row["week"])), row["game_id"]
        team, dfn = norm_team(row.get("posteam") or ""), norm_team(row.get("defteam") or "")
        if not team:
            continue
        key = (season, week, gid, team)
        if row.get("penalty") == "1" and norm_team(row.get("penalty_team") or "") == team and row.get("penalty_type") in OL_PEN:
            u[key]["pnl"] += 1
            meta[key] = dfn
            if row.get("penalty_player_id") in ol_ids:
                ppen[(season, week, gid, row["penalty_player_id"])] += 1
        if row.get("play_type") in ("punt", "kickoff"):
            continue
        kneel = row.get("qb_kneel") == "1" or row.get("qb_spike") == "1"
        two = row.get("two_point_attempt") == "1"
        is_db = row.get("qb_dropback") == "1" and not kneel and not two
        is_run = row.get("play_type") == "run" and row.get("qb_dropback") != "1" and not kneel and not two
        if not (is_db or is_run):
            continue
        epa = to_float(row.get("epa"))
        if epa is None:
            continue
        pid = to_float(row.get("play_id"))
        pt = part.get((gid, int(pid))) if part and pid is not None else None
        wp = to_float(row.get("wp"))
        competitive = wp is None or GT_LOW <= wp <= GT_HIGH
        c = u[key]
        meta[key] = dfn
        yds = to_float(row.get("yards_gained")) or 0.0
        if is_db:
            sack = row.get("sack") == "1"
            hit = row.get("qb_hit") == "1" and not sack
            c["db"] += 1
            c["sk"] += sack
            c["ht"] += hit
            c["db_epa"] += epa
            press = None
            if pt is not None and pt[1] is not None:
                press = 1.0 if (pt[1] or sack) else 0.0
                c["pr_raw_n"] += 1
                c["pr_raw_c"] += press
            if competitive:
                vals = {"sk": 1.0 if sack else 0.0, "ht": 1.0 if hit else 0.0, "pe": epa}
                if press is not None:
                    vals["pr"] = press
                for k, v in vals.items():
                    c[k + "epa"] += v
                    c[k + "n"] += 1
                    rb.bump(tabs[k], season, gid, dfn, v)
            if pt is not None and pt[2] is not None:
                c["tt_sum"] += pt[2]
                c["tt_n"] += 1
            f = ftn.get((gid, int(pid))) if ftn and pid is not None else None
            if f:
                if f.get("nbl") is not None:
                    c["nb_n"] += 1
                    c["bl_c"] += 1 if f["nbl"] >= 1 else 0
                if f.get("pa") is not None:
                    c["pa_n"] += 1
                    c["pa_c"] += 1 if f["pa"] else 0
            if pt is not None and pt[0]:
                bad = 1.0 if (sack or hit or press) else 0.0
                pt_p[(season, team)][0] += 1
                pt_p[(season, team)][1] += bad
                for p in pt[0]:
                    po_p[(season, team, p)][0] += 1
                    po_p[(season, team, p)][1] += bad
            continue
        down, ytg = to_float(row.get("down")), to_float(row.get("ydstogo"))
        c["rn"] += 1
        c["re_raw"] += epa
        c["rs"] += 1 if row.get("success") == "1" else 0
        c["rx"] += 1 if yds >= 10 else 0
        c["rz"] += 1 if yds <= 0 else 0
        c["ry"] += yds
        if competitive:
            c["reepa"] += epa
            c["ren"] += 1
            rb.bump(tabs["re"], season, gid, dfn, epa)
        loc = (row.get("run_location") or "").lower()
        tag = {"left": "rl", "middle": "rm", "right": "rr"}.get(loc)
        if tag:
            c[tag + "_n"] += 1
            c[tag + "_e"] += epa
        if down is not None and ytg is not None and down >= 3 and ytg <= 2:
            c["pw_n"] += 1
            c["pw_c"] += 1 if (row.get("first_down_rush") == "1" or row.get("rush_touchdown") == "1") else 0
        if pt is not None and pt[3] is not None:
            c["bx_n"] += 1
            c["bx8"] += 1 if pt[3] >= 8 else 0
        if pt is not None and pt[0]:
            pt_r[(season, team)][0] += 1
            pt_r[(season, team)][1] += epa
            for p in pt[0]:
                po_r[(season, team, p)][0] += 1
                po_r[(season, team, p)][1] += epa


def metrics(c):
    """Every rate from a game's (or season's, or a lineman's share of a game's) running totals. Missing sources give None."""
    r = lambda a, b: a / b if b else None
    db, rn = c["db"], c["rn"]
    m = {"plays": int(round(db + rn)), "dropbacks": int(round(db)), "rushes": int(round(rn)), "sacks": int(round(c["sk"])), "hits": int(round(c["ht"])),
         "rush_yards": int(round(c["ry"])), "pnl": int(round(c["pnl"]))}
    m["adj_sack"] = c["skadj"] / c["skn"] if c["skn"] >= 8 else None
    m["adj_hit"] = c["htadj"] / c["htn"] if c["htn"] >= 8 else None
    m["adj_press"] = c["pradj"] / c["prn"] if c["prn"] >= 8 else None
    m["adj_epa_db"] = c["peadj"] / c["pen"] if c["pen"] >= 8 else None
    m["adj_epa_r"] = c["readj"] / c["ren"] if c["ren"] >= 5 else None
    m["succ_r"], m["expl_r"], m["stuff_r"] = r(c["rs"], rn), r(c["rx"], rn), r(c["rz"], rn)
    m["sack_rate"], m["hit_rate"], m["press_raw"] = r(c["sk"], db), r(c["ht"], db), r(c["pr_raw_c"], c["pr_raw_n"])
    m["epa_db"], m["ttt"] = r(c["db_epa"], db), r(c["tt_sum"], c["tt_n"])
    m["pa_rate"], m["blitz_rate"] = r(c["pa_c"], c["pa_n"]), r(c["bl_c"], c["nb_n"])
    m["epa_r"], m["ypc"] = r(c["re_raw"], rn), r(c["ry"], rn)
    m["epa_left"], m["epa_mid"], m["epa_right"] = r(c["rl_e"], c["rl_n"]), r(c["rm_e"], c["rm_n"]), r(c["rr_e"], c["rr_n"])
    m["power"], m["box8_rate"] = r(c["pw_c"], c["pw_n"]), r(c["bx8"], c["bx_n"])
    m["pen_100"] = r(c["pnl"], db + rn) * 100 if db + rn else None
    m["cont"] = r(c["cont_s"], c["cont_n"])
    for k in COUNTS:
        m[k] = int(round(c[k]))
    return m


def comp(r, sp, stats):
    num = den = 0.0
    for k, v in sp.items():
        if stats[k] is None or r.get(k) is None:
            continue
        num += v[0] * v[1] * (r[k] - stats[k][0]) / stats[k][1]
        den += v[0]
    return num / den if den else None


def zinfo(rows, minimum):
    """How the line grades are scaled, from these rows (units with enough plays)."""
    ref = [r for r in rows if r["plays"] >= minimum] or rows
    out = []
    for sp in (PASS, RUN):
        st = rb.zstats(rows, sp, ref)
        vals = [comp(r, sp, st) for r in ref]
        vals = [v for v in vals if v is not None]
        out.append((st, base.spread(vals) if len(vals) >= 5 else (0.0, 1.0)))
    return out


def apply_grades(rows, info):
    for r in rows:
        zs = []
        for sp, (st, ms), gname in ((PASS, info[0], "pass_grade"), (RUN, info[1], "run_grade")):
            for k, v in sp.items():
                r[v[2]] = base.to_grade(v[1] * (r[k] - st[k][0]) / st[k][1]) if st[k] is not None and r.get(k) is not None else None
            ct = comp(r, sp, st)
            z = max(-3, min(3, (ct - ms[0]) / ms[1])) if ct is not None else 0.0
            r[gname] = base.to_grade(z)
        r["grade"] = int(round((r["pass_grade"] + r["run_grade"]) / 2))


def rounded(r):
    for k, v in list(r.items()):
        if isinstance(v, float):
            r[k] = round(v, ROUND.get(k, 4))
    return r


def out_rows(rows, cols):
    return [{c: ("" if r.get(c) is None else r.get(c)) for c in cols} for r in rows]


def add_scaled(dst, src_, s):
    for k, v in src_.items():
        if isinstance(v, (int, float)):
            dst[k] += v * s


def rank_rows(rows):
    rows.sort(key=lambda r: (r["sample"] != "full", -r["grade"], -(r.get("epa_r") or 0)))
    for i, r in enumerate(rows):
        r["rank"] = i + 1 if r["sample"] == "full" else ""
    return rows


def main():
    this = current_season()
    years = list(range(this - YEARS_BACK, this + 1))
    ids = src.load_pfr_ids()
    snaps, names, seen = src.load_ol_snaps(years, ids)
    if not snaps:
        print("No offensive line snap counts could be loaded (positions seen: %s); leaving existing files untouched." % ", ".join("%s %d" % kv for kv in seen.most_common(12)))
        sys.exit(1)
    ol_by_year = defaultdict(set)
    for (y, wk, pl) in snaps:
        ol_by_year[y].add(pl)
    u, meta, ppen = defaultdict(Counter), {}, Counter()
    tabs = {k: rb.new_tables() for k in KINDS}
    po_p, pt_p, po_r, pt_r = (defaultdict(lambda: [0.0, 0.0]) for _ in range(4))
    for y in years:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        part = src.load_part_ol(y, ol_by_year[y])
        ftn = src.load_ftn(y)
        process(text, ol_by_year[y], part, ftn, u, meta, ppen, tabs, po_p, pt_p, po_r, pt_r)
        print("  %d: play-by-play processed" % y)
    if not u:
        print("No play-by-play could be loaded; leaving existing files untouched.")
        sys.exit(1)

    # how much of each game each lineman played, and who started
    by_team = defaultdict(list)
    for (y, wk, pl), s in snaps.items():
        by_team[(y, wk, s["team"])].append((s["snaps"], pl))
    tsnaps = {k: max(v)[0] for k, v in by_team.items()}
    share = {}
    for (y, wk, pl), s in snaps.items():
        t = tsnaps[(y, wk, s["team"])]
        sh = s["pct"] if s["pct"] is not None else s["snaps"] / t
        share[(y, wk, pl)] = max(0.0, min(1.0, sh))
    top5 = {k: set(p for _, p in sorted(v, reverse=True)[:5]) for k, v in by_team.items()}
    idx = {(k[0], k[1], k[3]): k for k in u}
    weeks = defaultdict(list)
    for (y, wk, t) in by_team:
        weeks[(y, t)].append(wk)
    for (y, t), wl in weeks.items():
        wl.sort()
        for a, b in zip(wl, wl[1:]):
            k = idx.get((y, b, t))
            if k:
                u[k]["cont_s"] += len(top5[(y, b, t)] & top5[(y, a, t)])
                u[k]["cont_n"] += 1

    for key, c in u.items():
        if c["db"] + c["rn"] == 0:
            continue
        season, week, gid, team = key
        for k in KINDS:
            if c[k + "n"]:
                rb.adjust(c, k, season, gid, meta[key], tabs[k])

    # ---- units, one row per line per game
    unit_g = []
    for key, c in u.items():
        if c["db"] + c["rn"] == 0:
            continue
        m = metrics(c)
        m.update({"season": key[0], "week": key[1], "game_id": key[2], "gsis_id": key[3], "name": key[3] + " line", "team": key[3], "opp": meta[key]})
        m["_key"] = key
        unit_g.append(m)
    info_g = zinfo(unit_g, MIN_UNIT["game"])
    apply_grades(unit_g, info_g)
    for r in unit_g:
        r["sample"] = "full" if r["plays"] >= MIN_UNIT["game"] else "small"
    unit_by = {(r["season"], r["week"], r["team"]): r for r in unit_g}

    # ---- units, one row per line per season
    tot, ngames = defaultdict(Counter), Counter()
    for key, c in u.items():
        if c["db"] + c["rn"] == 0:
            continue
        add_scaled(tot[(key[0], key[3])], c, 1.0)
        ngames[(key[0], key[3])] += 1
    unit_s = []
    for (season, team), c in tot.items():
        m = metrics(c)
        m.update({"season": season, "gsis_id": team, "name": team + " line", "team": team, "games": ngames[(season, team)]})
        unit_s.append(m)
    res = []
    for season in sorted({r["season"] for r in unit_s}, reverse=True):
        rows = [r for r in unit_s if r["season"] == season]
        apply_grades(rows, zinfo(rows, MIN_UNIT["season"]))
        for r in rows:
            r["sample"] = "full" if r["plays"] >= MIN_UNIT["season"] else "small"
        res += rank_rows(rows)
    unit_s = res
    unit_info = {season: zinfo([r for r in unit_s if r["season"] == season], MIN_UNIT["season"]) for season in {r["season"] for r in unit_s}}

    # ---- linemen, one row per lineman per game
    play_g = []
    for (y, wk, pl), s in snaps.items():
        ur = unit_by.get((y, wk, s["team"]))
        if not ur:
            continue
        sh = share[(y, wk, pl)]
        r = {k: v for k, v in ur.items() if k != "_key"}
        r.update({"gsis_id": pl, "name": names.get(pl, pl), "snaps": int(s["snaps"]), "share": sh, "pass_n": ur["dropbacks"] * sh, "run_n": ur["rushes"] * sh,
                  "pnl_p": ppen.get((y, wk, ur["game_id"], pl), 0), "_pos": s["pos"]})
        r["sample"] = "full" if s["snaps"] >= MIN_PLAYER["game"] else "small"
        play_g.append(r)

    # ---- linemen, one row per lineman per season
    acc, snap_tot, g_n, starts = defaultdict(Counter), defaultdict(float), defaultdict(int), defaultdict(int)
    team_snaps, pos_snaps, pens = defaultdict(Counter), defaultdict(Counter), Counter()
    for (y, wk, pl), s in snaps.items():
        k = unit_by.get((y, wk, s["team"]))
        if not k:
            continue
        sh = share[(y, wk, pl)]
        add_scaled(acc[(y, pl)], u[k["_key"]], sh)
        snap_tot[(y, pl)] += s["snaps"]
        g_n[(y, pl)] += 1
        starts[(y, pl)] += 1 if sh >= 0.5 else 0
        team_snaps[(y, pl)][s["team"]] += s["snaps"]
        pos_snaps[(y, pl)][s["pos"]] += s["snaps"]
    for (y, wk, gid, pl), n in ppen.items():
        pens[(y, pl)] += n
    team_games = defaultdict(set)
    for (y, wk, t) in unit_by:
        team_games[(y, t)].add(wk)
    play_s = []
    for (y, pl), c in acc.items():
        team = team_snaps[(y, pl)].most_common(1)[0][0]
        m = metrics(c)
        m.update({"season": y, "gsis_id": pl, "name": names.get(pl, pl), "team": team, "games": g_n[(y, pl)], "snaps": int(snap_tot[(y, pl)]), "starts": starts[(y, pl)]})
        m["pass_n"], m["run_n"] = c["db"], c["rn"]
        m["_pos"] = pos_snaps[(y, pl)].most_common(1)[0][0]
        m["avail"] = g_n[(y, pl)] / len(team_games[(y, team)]) if team_games[(y, team)] else None
        m["pnl_p"] = pens[(y, pl)]
        m["pen_1k"] = pens[(y, pl)] / snap_tot[(y, pl)] * 1000 if snap_tot[(y, pl)] else None
        play_s.append(m)
    mine = defaultdict(dict)
    for (y, wk, pl), s in snaps.items():
        mine[(y, pl)][wk] = (s["team"], share[(y, wk, pl)])
    for m in play_s:
        y, pl, team = m["season"], m["gsis_id"], m["team"]
        wmap = {wk: sh for wk, (t, sh) in mine[(y, pl)].items() if t == team}
        with_g = [unit_by[(y, wk, team)] for wk, sh in wmap.items() if sh >= 0.5 and (y, wk, team) in unit_by]
        off_g = [unit_by[(y, wk, team)] for wk in team_games[(y, team)] if wmap.get(wk, 0.0) < 0.2 and (y, wk, team) in unit_by]
        m["wo_n"] = len(off_g)
        m["share"] = sum(wmap.values()) / len(team_games[(y, team)]) if team_games[(y, team)] else None
        if len(with_g) >= WO_WITH and len(off_g) >= WO_OFF:
            for gk, wkey in (("pass_grade", "dropbacks"), ("run_grade", "rushes")):
                a = sum(r[wkey] for r in with_g)
                b = sum(r[wkey] for r in off_g)
                if a > 0 and b > 0:
                    gap = sum(r[gk] * r[wkey] for r in with_g) / a - sum(r[gk] * r[wkey] for r in off_g) / b
                    m["wo_pass" if gk == "pass_grade" else "wo_run"] = gap * len(off_g) / (len(off_g) + WO_K)
        pp, rp = po_p.get((y, team, pl)), po_r.get((y, team, pl))
        tp, tr = pt_p.get((y, team)), pt_r.get((y, team))
        if pp and tp and tp[0] - pp[0] >= OO_K and pp[0] >= OO_K:
            n_off = tp[0] - pp[0]
            off_rate, on_rate = (tp[1] - pp[1]) / n_off, pp[1] / pp[0]
            m["oo_press"] = (off_rate - on_rate) * 100 * n_off / (n_off + OO_K)
            m["oo_n"] = int(n_off)
        if rp and tr and tr[0] - rp[0] >= OO_K / 2 and rp[0] >= OO_K / 2:
            n_off = tr[0] - rp[0]
            m["oo_run"] = (rp[1] / rp[0] - (tr[1] - rp[1]) / n_off) * n_off / (n_off + OO_K / 2)
    res = []
    for season in sorted({r["season"] for r in play_s}, reverse=True):
        rows = [r for r in play_s if r["season"] == season]
        apply_grades(rows, unit_info.get(season) or zinfo(rows, MIN_PLAYER["season"]))
        for r in rows:
            gaps = [v for v in (r.get("wo_pass"), r.get("wo_run")) if v is not None]
            if gaps:
                adj = max(-WO_CAP, min(WO_CAP, 0.5 * sum(gaps) / len(gaps)))
                r["grade"] = int(max(20, min(99, round(r["grade"] + adj))))
            r["sample"] = "full" if r["snaps"] >= MIN_PLAYER["season"] else "small"
        res += rank_rows(rows)
    play_s = res

    cols = {"u_g": U_G, "u_s": U_S, "p_g": P_G, "p_s": P_S}
    sets = {"u_g": sorted(unit_g, key=lambda r: (r["season"], r["week"], r["team"]), reverse=True), "u_s": unit_s,
            "p_g": sorted(play_g, key=lambda r: (r["season"], r["week"], r["team"], r["name"]), reverse=True), "p_s": play_s}
    out = {"u_g": "data/grades_olu_games.csv", "u_s": "data/grades_olu_seasons.csv", "p_g": "data/grades_olp_games.csv", "p_s": "data/grades_olp_seasons.csv"}
    for k in ("u_g", "u_s", "p_g", "p_s"):
        write_csv(out[k], out_rows([rounded(dict(r)) for r in sets[k]], cols[k]), cols[k])
    latest = max(r["season"] for r in unit_s)
    full = [r for r in unit_s if r["season"] == latest and r["sample"] == "full"]
    have = lambda k: sum(1 for r in full if r.get(k) not in (None, ""))
    pf = [r for r in play_s if r["season"] == latest and r["sample"] == "full"]
    print("Sources in %d (%d lines graded): pressure rate (participation) on %d, time to throw on %d, blitz rate (FTN) on %d, box counts on %d, continuity on %d. "
          "Linemen graded: %d, with/without gap on %d, on/off on %d." % (latest, len(full), have("adj_press"), have("ttt"), have("blitz_rate"), have("box8_rate"), have("cont"),
                                                                      len(pf), sum(1 for r in pf if r.get("wo_pass") is not None), sum(1 for r in pf if r.get("oo_press") is not None)))
    print("Top lines this season:", ", ".join("%s %d" % (r["team"], r["grade"]) for r in full[:5]))
    print("Top linemen this season:", ", ".join("%s %d" % (r["name"], r["grade"]) for r in pf[:5]))


if __name__ == "__main__":
    main()

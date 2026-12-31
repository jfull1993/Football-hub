"""Defensive line grades: edge rushers and interior linemen, graded as two separate groups. Rebuilt each run; changes nothing else.

Free sources only:
  nflverse play-by-play        sacks, QB hits, tackles, tackles for loss, run stops, forced fumbles, passes defended (2018 on)
  nflverse snap counts         who played, defensive snaps, position and team in each game
  Pro Football Reference       pressures, hurries, knockdowns and missed tackles (nflverse "pfr_advstats", defense, 2018 on)
  our offensive line grades    how often each offense's line gives up sacks and hits, to adjust for the line he faced

Writes (same layout as the other grade files):
  data/grades_edge_games.csv   data/grades_edge_seasons.csv    edge rushers (DE, plus outside linebackers who rush)
  data/grades_di_games.csv     data/grades_di_seasons.csv      interior linemen (DT, NT)

Nobody outside PFF knows exactly how many snaps a player rushed the passer, so pass-rush snaps are estimated as his defensive snaps in a
game times the share of plays that game that were dropbacks. Everything per snap uses that estimate.

Grade parts (weights differ by group, see WEIGHTS): pressure rate, sack rate, hit rate (all adjusted for the opposing line), run stop rate,
tackling (share of tackle chances not missed). Each is compared with the other players of the same group in the same season, put on a
0-100 scale (60 average, 72 one standard deviation better, 84 two), and blended. A part with no data is skipped and its weight spread over the rest.
If a source cannot be loaded the existing files are left untouched."""
import csv
import io
import math
import os
import sys
from collections import Counter, defaultdict

from fetch_context import BASE, PBP_URLS, PLAYERS_URLS, SNAP_URL, download, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float
from rb_sources import load_pfr_ids, pick

PFRDEF_URLS = [BASE + "pfr_advstats/advstats_week_def_{y}.csv", BASE + "pfr_advstats/advstats_week_def_{y}.csv.gz"]
OL_SEASONS = "data/grades_olu_seasons.csv"
OUT = {"EDGE": ("data/grades_edge_games.csv", "data/grades_edge_seasons.csv"), "DI": ("data/grades_di_games.csv", "data/grades_di_seasons.csv")}

EDGE_POS = {"DE", "OLB", "EDGE"}
INT_POS = {"DT", "NT", "IDL"}
GENERIC_POS = {"DL"}     # 2025 on, the snap counts label many linemen just "DL"; sorted into edge or interior below
INTERIOR_WEIGHT = 290    # listed weight (lb) at or above which a "DL" with no other clue is treated as interior
MIN_SEASON_PR = 150      # estimated pass-rush snaps for a full-sample season
MIN_GAME_PR = 15         # and for a full-sample game
OLB_MIN_ACTIONS = 8      # an outside linebacker counts as an edge rusher only with this many sacks + hits + pressures in the season
SHRINK = 0.5             # how much of the opposing line's difference from average is applied
# metric key, component grade column, volume column
METRICS = [("adj_press", "g_press", "pr_snaps"), ("adj_sack", "g_sack", "pr_snaps"), ("run_stop", "g_stop", "run_snaps"),
           ("tackle_q", "g_tkl", "tk_att"), ("adj_hit", "g_hit", "pr_snaps")]
# weights follow how well each part predicted later results in the prediction check (analyze_dl_predict.py)
WEIGHTS = {"EDGE": {"adj_press": 30, "adj_sack": 25, "run_stop": 30, "tackle_q": 5, "adj_hit": 10},
           "DI": {"adj_press": 25, "adj_sack": 30, "run_stop": 30, "tackle_q": 5, "adj_hit": 10}}
REF_MIN = {"season": {"adj_press": 100, "adj_sack": 100, "run_stop": 100, "tackle_q": 20, "adj_hit": 100},
           "game": {"adj_press": 15, "adj_sack": 15, "run_stop": 15, "tackle_q": 3, "adj_hit": 15}}
COUNTERS = ["def_snaps", "pr_snaps", "run_snaps", "sk", "ht", "prs", "hur", "kd", "tfl", "stop", "tkl", "mt", "tk_att", "ff", "pd",
            "ex_press", "ex_sack", "ex_hit", "prs_n", "pr_p"]
METRIC_COLS = ["adj_press", "adj_sack", "adj_hit", "run_stop", "tackle_q", "press_rate", "sack_rate", "hit_rate", "snap_share"]
GRADE_COLS = [m[1] for m in METRICS] + ["grade", "sample"]


# ------------------------------------------------------------------ helpers
def to_grade(z):
    return max(20, min(99, int(round(60 + 12 * z))))


def spread(vals):
    n = len(vals)
    m = sum(vals) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / max(n - 1, 1))
    return m, sd or 1.0


def ids_of(row, cols):
    out = []
    for c in cols:
        v = (row.get(c) or "").strip()
        if v and v not in out:
            out.append(v)
    return out


# ------------------------------------------------------------------ play-by-play
def read_pbp(text, season, ev, ctx):
    """ev[(season, week, gsis)] -> Counter of events. ctx[(season, week, defteam)] -> faced dropbacks and runs, game id and opponent."""
    for r in csv.DictReader(io.StringIO(text)):
        if (r.get("season_type") or "REG") != "REG" or r.get("play_deleted") == "1":
            continue
        dfn, off = norm_team(r.get("defteam") or ""), norm_team(r.get("posteam") or "")
        if not dfn or not off:
            continue
        kneel = r.get("qb_kneel") == "1" or r.get("qb_spike") == "1"
        two = r.get("two_point_attempt") == "1"
        is_db = r.get("qb_dropback") == "1" and not kneel and not two
        is_run = r.get("play_type") == "run" and r.get("qb_dropback") != "1" and not kneel and not two
        if not (is_db or is_run):
            continue
        wk = int(float(r["week"]))
        c = ctx.setdefault((season, wk, dfn), {"gid": r["game_id"], "opp": off, "db": 0, "run": 0})
        key = (season, wk)
        if is_db:
            c["db"] += 1
            sack = r.get("sack") == "1"
            for pid in ids_of(r, ["sack_player_id"]):
                ev[key + (pid,)]["sk"] += 1.0
            if sack:
                for pid in ids_of(r, ["half_sack_1_player_id", "half_sack_2_player_id"]):
                    ev[key + (pid,)]["sk"] += 0.5
            else:
                for pid in ids_of(r, ["qb_hit_1_player_id", "qb_hit_2_player_id"]):
                    ev[key + (pid,)]["ht"] += 1
            for pid in ids_of(r, ["pass_defense_1_player_id", "pass_defense_2_player_id"]):
                ev[key + (pid,)]["pd"] += 1
        else:
            c["run"] += 1
            yds = to_float(r.get("yards_gained")) or 0.0
            tfl = ids_of(r, ["tackle_for_loss_1_player_id", "tackle_for_loss_2_player_id"])
            for pid in tfl:
                ev[key + (pid,)]["tfl"] += 1
            if yds <= 1:
                for pid in set(tfl) | set(ids_of(r, ["solo_tackle_1_player_id", "solo_tackle_2_player_id", "assist_tackle_1_player_id",
                                                     "assist_tackle_2_player_id", "assist_tackle_3_player_id", "assist_tackle_4_player_id",
                                                     "tackle_with_assist_1_player_id", "tackle_with_assist_2_player_id"])):
                    ev[key + (pid,)]["stop"] += 1
        for pid in set(ids_of(r, ["solo_tackle_1_player_id", "solo_tackle_2_player_id", "assist_tackle_1_player_id", "assist_tackle_2_player_id",
                                  "assist_tackle_3_player_id", "assist_tackle_4_player_id", "tackle_with_assist_1_player_id",
                                  "tackle_with_assist_2_player_id", "tackle_for_loss_1_player_id", "tackle_for_loss_2_player_id"])):
            ev[key + (pid,)]["tkl"] += 1
        for pid in ids_of(r, ["forced_fumble_player_1_player_id", "forced_fumble_player_2_player_id"]):
            ev[key + (pid,)]["ff"] += 1


# ------------------------------------------------------------------ snap counts and PFR
def load_snaps(years, ids):
    """Defensive linemen by game: {(season, week, gsis): {team, pos, snaps, name}}, plus a count of every position seen."""
    out, seen = {}, Counter()
    for y in years:
        try:
            rows = list(csv.DictReader(io.StringIO(download([SNAP_URL], y))))
        except Exception as e:
            print("  %d: snap counts not available (%s)" % (y, e))
            continue
        n = dl = noid = 0
        ex = []
        yseen = Counter()
        for r in rows:
            if r.get("game_type") not in (None, "", "REG"):
                continue
            pos = (r.get("position") or "").strip().upper()
            seen[pos] += 1
            yseen[pos] += 1
            if pos not in EDGE_POS and pos not in INT_POS and pos not in GENERIC_POS:
                continue
            sn = to_float(r.get("defense_snaps"))
            if not sn:
                continue
            dl += 1
            gid, wk = ids.get(r.get("pfr_player_id") or ""), to_float(r.get("week"))
            team = norm_team(r.get("team") or "")
            if not gid:
                noid += 1
                if len(ex) < 4 and (r.get("player") or "") not in ex:
                    ex.append(r.get("player") or "?")
                continue
            if wk is None or not team:
                continue
            out[(y, int(wk), gid)] = {"team": team, "pos": pos, "snaps": sn, "name": r.get("player") or gid}
            n += 1
        print("  %d: defensive line snap counts loaded (%d player-games from %d defensive line rows in the file)" % (y, n, dl))
        print("  %d: every position label in the file: %s" % (y, ", ".join("%s %d" % kv for kv in yseen.most_common(40))))
        if noid:
            print("  %d: %d of %d defensive line rows skipped because the player has no id match in the players file (for example %s)" % (y, noid, dl, ", ".join(ex)))
    return out, seen


def load_player_info():
    """{gsis_id: (listed position, listed weight in lb)} from the nflverse players file; {} if it cannot be read."""
    out = {}
    try:
        for r in csv.DictReader(io.StringIO(download(PLAYERS_URLS))):
            if r.get("gsis_id"):
                out[r["gsis_id"]] = ((r.get("position") or "").strip().upper(), to_float(r.get("weight")))
    except Exception as e:
        print("  players file not read for positions (%s)" % str(e)[:80])
    return out


def resolve_generic(snaps):
    """Turns each generic "DL" row into EDGE or IDL. Order: his own DE/DT/NT/OLB label in another season, the players file position, listed weight."""
    own = defaultdict(Counter)
    for (y, wk, gid), s in snaps.items():
        if s["pos"] in EDGE_POS or s["pos"] in INT_POS:
            own[gid][s["pos"]] += s["snaps"]
    info = load_player_info()
    how, unresolved, cache = Counter(), [], {}
    for (y, wk, gid), s in snaps.items():
        if s["pos"] not in GENERIC_POS:
            continue
        if gid not in cache:
            res, src = None, ""
            if own.get(gid):
                lab = own[gid].most_common(1)[0][0]
                res, src = ("IDL" if lab in INT_POS else "EDGE"), "his label in another season"
            else:
                pos, wt = info.get(gid, ("", None))
                if pos in INT_POS:
                    res, src = "IDL", "players file position"
                elif pos in ("DE", "OLB", "EDGE"):
                    res, src = "EDGE", "players file position"
                elif wt:
                    res, src = ("IDL" if wt >= INTERIOR_WEIGHT else "EDGE"), "listed weight"
            cache[gid] = (res, src)
            if res:
                how[src] += 1
            else:
                unresolved.append(s["name"])
        s["pos"] = cache[gid][0] or "DL"
    print("  generic DL players sorted into edge or interior: " + (", ".join("%d by %s" % (n, k) for k, n in how.most_common()) or "none") +
          ("; %d could not be sorted and are left out (for example %s)" % (len(unresolved), ", ".join(unresolved[:4])) if unresolved else ""))


def load_pfr_def(years, ids):
    """{(season, week, gsis): {prs, hur, kd, mt}} from the Pro Football Reference defense file (None for a column that is missing)."""
    out = {}
    for y in years:
        try:
            text = download(PFRDEF_URLS, y)
        except Exception as e:
            print("  %d: PFR defense file not available (%s); pressures and missed tackles skipped for this season" % (y, e))
            continue
        n = seen = 0
        for row in csv.DictReader(io.StringIO(text)):
            seen += 1
            if seen == 1:
                print("  %d: PFR defense columns: %s" % (y, ", ".join(list(row.keys())[:40])))
            if row.get("game_type") not in (None, "", "REG"):
                continue
            gid = ids.get(row.get("pfr_player_id") or row.get("pfr_id") or "")
            wk = pick(row, ["week"])
            if not gid or wk is None:
                continue
            out[(y, int(wk), gid)] = {"prs": pick(row, ["def_pressures", "pressures"]), "hur": pick(row, ["def_times_hurried", "times_hurried", "hurries"]),
                                      "kd": pick(row, ["def_times_hitqb", "times_hitqb", "knockdowns"]), "mt": pick(row, ["def_missed_tackles", "missed_tackles"])}
            n += 1
        got = sum(1 for k, v in out.items() if k[0] == y and v["prs"] is not None)
        print("  %d: PFR defense loaded (%d player-games, %d with pressures)" % (y, n, got))
    return out


def load_opp_lines():
    """How often each offense's line gives up sacks, hits and pressures, by (season, team), and the league average that season."""
    lines, lg = {}, defaultdict(lambda: defaultdict(list))
    if not os.path.exists(OL_SEASONS):
        print("  offensive line grades not found (%s); no opponent adjustment" % OL_SEASONS)
        return lines, {}
    with open(OL_SEASONS, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            y, team = int(float(r["season"])), norm_team(r.get("team") or "")
            vals = {k: to_float(r.get(k)) for k in ("sack_rate", "hit_rate", "press_raw")}
            lines[(y, team)] = vals
            for k, v in vals.items():
                if v is not None:
                    lg[y][k].append(v)
    avg = {y: {k: sum(v) / len(v) for k, v in d.items() if v} for y, d in lg.items()}
    return lines, avg


def opp_factor(lines, avg, season, opp, key):
    v, a = (lines.get((season, opp)) or {}).get(key), (avg.get(season) or {}).get(key)
    if v is None or not a:
        return 1.0
    return max(0.6, min(1.6, 1.0 + SHRINK * (v / a - 1.0)))


# ------------------------------------------------------------------ rows
def new_counter():
    return Counter({k: 0.0 for k in COUNTERS})


def add(c, g):
    for k in COUNTERS:
        c[k] += g.get(k, 0) or 0


def metrics(c, share=None):
    m = {}
    pr, rn = c["pr_snaps"], c["run_snaps"]
    have_prs = c["prs_n"] > 0
    m["adj_press"] = c["prs"] / c["ex_press"] if have_prs and c["ex_press"] else None
    m["adj_sack"] = c["sk"] / c["ex_sack"] if c["ex_sack"] else None
    m["adj_hit"] = c["ht"] / c["ex_hit"] if c["ex_hit"] else None
    m["run_stop"] = c["stop"] / rn if rn else None
    m["tackle_q"] = 1.0 - c["mt"] / c["tk_att"] if c["tk_att"] and c["prs_n"] else None
    m["press_rate"] = c["prs"] / c["pr_p"] if have_prs and c["pr_p"] else None
    m["sack_rate"] = c["sk"] / pr if pr else None
    m["hit_rate"] = c["ht"] / pr if pr else None
    m["snap_share"] = share
    return m


def grade_rows(rows, level, group):
    by_season = defaultdict(list)
    for r in rows:
        by_season[r["season"]].append(r)
    need = MIN_SEASON_PR if level == "season" else MIN_GAME_PR
    wt = WEIGHTS[group]
    for season, rs in by_season.items():
        stats = {}
        for k, g, vol in METRICS:
            vals = [r[k] for r in rs if r[k] is not None and r[vol] >= REF_MIN[level][k]]
            stats[k] = spread(vals) if len(vals) >= 8 else None

        def comp(r):
            num = den = 0.0
            for k, g, vol in METRICS:
                if stats[k] is not None and r[k] is not None:
                    z = max(-3, min(3, (r[k] - stats[k][0]) / stats[k][1]))
                    num += wt[k] * z
                    den += wt[k]
            return num / den if den else None

        ref = [v for v in (comp(r) for r in rs if r["pr_snaps"] >= need) if v is not None]
        ms = spread(ref) if len(ref) >= 8 else (0.0, 1.0)
        for r in rs:
            for k, g, vol in METRICS:
                if stats[k] is not None and r[k] is not None:
                    r[g] = to_grade(max(-3, min(3, (r[k] - stats[k][0]) / stats[k][1])))
                else:
                    r[g] = None
            c = comp(r)
            r["grade"] = to_grade(max(-3, min(3, (c - ms[0]) / ms[1]))) if c is not None else 60
            r["sample"] = "full" if r["pr_snaps"] >= need else "small"


def rounded(r):
    out = {}
    for k, v in r.items():
        if isinstance(v, float):
            out[k] = "" if math.isnan(v) else round(v, 4)
        else:
            out[k] = "" if v is None else v
    return out


# ------------------------------------------------------------------ main
def main():
    this = current_season()
    years = list(range(max(2018, this - YEARS_BACK), this + 1))
    ids = load_pfr_ids()
    if not ids:
        print("No player id list; leaving existing files untouched.")
        sys.exit(1)
    snaps, seen = load_snaps(years, ids)
    print("  positions in the snap counts: " + ", ".join("%s %d" % kv for kv in seen.most_common(14)))
    resolve_generic(snaps)
    snaps = {k: v for k, v in snaps.items() if v["pos"] in EDGE_POS or v["pos"] in INT_POS}
    if not snaps:
        print("No defensive line snap counts loaded; leaving existing files untouched.")
        sys.exit(1)
    ev, ctx = defaultdict(Counter), {}
    for y in years:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print("  %d: play-by-play not available (%s)" % (y, e))
            continue
        before = len(ctx)
        read_pbp(text, y, ev, ctx)
        print("  %d: play-by-play read (%d team-games)" % (y, len(ctx) - before))
    pfr = load_pfr_def(years, ids)
    lines, avg = load_opp_lines()

    game = {}
    for (y, wk, gid), s in snaps.items():
        cx = ctx.get((y, wk, s["team"]))
        if not cx or not (cx["db"] + cx["run"]):
            continue
        share = cx["db"] / float(cx["db"] + cx["run"])
        e, p = ev.get((y, wk, gid), {}), pfr.get((y, wk, gid)) or {}
        g = {"season": y, "week": wk, "game_id": cx["gid"], "gsis_id": gid, "name": s["name"], "team": s["team"], "opp": cx["opp"], "pos": s["pos"]}
        g["def_snaps"] = s["snaps"]
        g["pr_snaps"] = s["snaps"] * share
        g["run_snaps"] = s["snaps"] - g["pr_snaps"]
        for k in ("sk", "ht", "tfl", "stop", "tkl", "ff", "pd"):
            g[k] = float(e.get(k, 0))
        prs, hur, kd, mt = p.get("prs"), p.get("hur"), p.get("kd"), p.get("mt")
        if prs is None and hur is not None and kd is not None:
            prs = hur + kd + g["sk"]
        g["prs_n"] = 1.0 if prs is not None else 0.0
        g["prs"], g["hur"], g["kd"], g["mt"] = prs or 0.0, hur or 0.0, kd or 0.0, mt or 0.0
        g["tk_att"] = (g["tkl"] + g["mt"]) if prs is not None else 0.0
        g["pr_p"] = g["pr_snaps"] if prs is not None else 0.0
        g["ex_press"] = g["pr_snaps"] * opp_factor(lines, avg, y, cx["opp"], "press_raw") if prs is not None else 0.0
        g["ex_sack"] = g["pr_snaps"] * opp_factor(lines, avg, y, cx["opp"], "sack_rate")
        g["ex_hit"] = g["pr_snaps"] * opp_factor(lines, avg, y, cx["opp"], "hit_rate")
        game[(y, wk, gid)] = g
        g["_share"] = s["snaps"] / float(cx["db"] + cx["run"]) if (cx["db"] + cx["run"]) else None

    # group each player-season by where he played most, and keep only rushing outside linebackers in the edge group
    tot = defaultdict(lambda: defaultdict(float))
    act = defaultdict(float)
    for (y, wk, gid), g in game.items():
        tot[(y, gid)][g["pos"]] += g["def_snaps"]
        act[(y, gid)] += g["sk"] + g["ht"] + g["prs"]
    groups = {}
    for key, d in tot.items():
        pos = max(d.items(), key=lambda kv: kv[1])[0]
        if pos in INT_POS:
            groups[key] = "DI"
        elif pos in ("DE", "EDGE") or act[key] >= OLB_MIN_ACTIONS:
            groups[key] = "EDGE"
    print("  player-seasons: %d edge, %d interior (outside linebackers with fewer than %d sacks, hits and pressures are left to the linebacker grades)" % (
        sum(1 for v in groups.values() if v == "EDGE"), sum(1 for v in groups.values() if v == "DI"), OLB_MIN_ACTIONS))

    names = {(y, gid): g["name"] for (y, wk, gid), g in game.items()}
    for grp in ("EDGE", "DI"):
        grows, srows, sc, steam, sgames = [], [], {}, {}, defaultdict(set)
        for (y, wk, gid), g in game.items():
            if groups.get((y, gid)) != grp:
                continue
            c = new_counter()
            add(c, g)
            r = {k: g[k] for k in ("season", "week", "game_id", "gsis_id", "name", "team", "opp")}
            r.update({k: c[k] for k in COUNTERS})
            r.update(metrics(c, g["_share"]))
            grows.append(r)
            sk = (y, gid)
            add(sc.setdefault(sk, new_counter()), g)
            steam.setdefault(sk, Counter())[g["team"]] += g["def_snaps"]
            sgames[sk].add(wk)
        for (y, gid), c in sc.items():
            nm = names.get((y, gid), gid)
            r = {"season": y, "gsis_id": gid, "name": nm, "team": steam[(y, gid)].most_common(1)[0][0], "games": len(sgames[(y, gid)])}
            r.update({k: c[k] for k in COUNTERS})
            r.update(metrics(c, None))
            srows.append(r)
        if not grows:
            print("  %s: no rows built" % grp)
            continue
        grade_rows(grows, "game", grp)
        grade_rows(srows, "season", grp)
        by_year = defaultdict(list)
        for r in srows:
            by_year[r["season"]].append(r)
        for y, rs in by_year.items():
            for i, r in enumerate(sorted([r for r in rs if r["sample"] == "full"], key=lambda r: (-r["grade"], -(r["adj_press"] or 0))), 1):
                r["rank"] = i
        for r in srows:
            r.setdefault("rank", "")
        gcols = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"] + COUNTERS + METRIC_COLS + GRADE_COLS
        scols = ["season", "gsis_id", "name", "team", "games"] + COUNTERS + METRIC_COLS + GRADE_COLS + ["rank"]
        grows.sort(key=lambda r: (r["season"], r["week"], r["team"], r["name"]))
        srows.sort(key=lambda r: (r["season"], -r["grade"], r["name"]))
        write_csv(OUT[grp][0], [rounded(r) for r in grows], gcols)
        write_csv(OUT[grp][1], [rounded(r) for r in srows], scols)
        full = sum(1 for r in srows if r["sample"] == "full")
        print("  %s: wrote %d game rows and %d season rows (%d full-sample seasons)" % (grp, len(grows), len(srows), full))


if __name__ == "__main__":
    main()

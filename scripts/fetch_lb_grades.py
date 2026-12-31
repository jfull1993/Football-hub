"""Linebacker grades: one group, graded on run defense, coverage, ball skills, tackling and pass rush. Rebuilt each run; changes nothing else.

Free sources only:
  nflverse play-by-play        tackles, assists, tackles for loss, run stops, passes defended, forced fumbles (2018 on)
  nflverse snap counts         who played, defensive snaps, position and team in each game
  Pro Football Reference       targets, completions, yards allowed, interceptions, blitzes, pressures, missed tackles ("pfr_advstats", defense)

Writes (same layout as the other grade files):
  data/grades_lb_games.csv     one row per linebacker per game
  data/grades_lb_seasons.csv   one row per linebacker per season

Outside linebackers who rush the passer a lot (8 or more sacks, hits and pressures in a season) are graded as edge rushers, not here.
Nobody outside PFF knows exactly how many snaps a player covered, so pass snaps are estimated as his defensive snaps in a game times the share of plays
that game that were dropbacks, and coverage snaps are those minus his blitzes. If a source cannot be loaded the existing files are left untouched."""
import csv
import io
import math
import sys
from collections import Counter, defaultdict

from fetch_context import PBP_URLS, SNAP_URL, download, write_csv
from fetch_dl_grades import PFRDEF_URLS, ids_of, rounded, spread, to_grade
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float
from rb_sources import load_pfr_ids, pick

OUT = ("data/grades_lb_games.csv", "data/grades_lb_seasons.csv")
LB_POS = {"LB", "ILB", "MLB", "OLB"}
EDGE_MIN_ACTIONS = 8     # an outside linebacker with this many sacks + hits + pressures in a season is graded as an edge rusher instead
MIN_SEASON = 200         # defensive snaps for a full-sample season
MIN_GAME = 20            # and for a full-sample game
# metric key, component grade column, volume column, lower is better
METRICS = [("run_stop", "g_stop", "run_snaps", False), ("cov_ys", "g_cov", "cov_snaps", True), ("cov_ypt", "g_ypt", "tgt", True),
           ("ball", "g_ball", "cov_snaps", False), ("tackle_q", "g_tkl", "tk_att", False), ("rush", "g_rush", "pr_p", False)]
# weights follow how well each part predicted later results in the prediction check (analyze_lb_predict.py)
WEIGHTS = {"run_stop": 40, "cov_ys": 25, "cov_ypt": 5, "ball": 5, "tackle_q": 5, "rush": 20}
REF_MIN = {"season": {"run_stop": 100, "cov_ys": 100, "cov_ypt": 15, "ball": 100, "tackle_q": 20, "rush": 100},
           "game": {"run_stop": 8, "cov_ys": 8, "cov_ypt": 2, "ball": 8, "tackle_q": 3, "rush": 8}}
COUNTERS = ["def_snaps", "pr_snaps", "run_snaps", "cov_snaps", "stop", "tfl", "tkl", "mt", "tk_att", "ff", "pd", "ints", "tgt", "cmp", "cyd", "yac",
            "blz", "prs", "ryds", "rtk", "prs_n", "pr_p", "cov_n"]
METRIC_COLS = ["run_stop", "cov_ys", "cov_ypt", "ball", "tackle_q", "rush", "tgt_rate", "comp_pct", "run_yds", "snap_share"]
GRADE_COLS = [m[1] for m in METRICS] + ["grade", "sample"]
TACKLE_COLS = ["solo_tackle_1_player_id", "solo_tackle_2_player_id", "assist_tackle_1_player_id", "assist_tackle_2_player_id", "assist_tackle_3_player_id",
               "assist_tackle_4_player_id", "tackle_with_assist_1_player_id", "tackle_with_assist_2_player_id"]
TFL_COLS = ["tackle_for_loss_1_player_id", "tackle_for_loss_2_player_id"]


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
        tk = ids_of(r, TACKLE_COLS)
        tfl = ids_of(r, TFL_COLS)
        if is_db:
            c["db"] += 1
            for pid in ids_of(r, ["pass_defense_1_player_id", "pass_defense_2_player_id"]):
                ev[key + (pid,)]["pd"] += 1
        else:
            c["run"] += 1
            yds = to_float(r.get("yards_gained")) or 0.0
            for pid in tfl:
                ev[key + (pid,)]["tfl"] += 1
            for pid in set(tk) | set(tfl):
                ev[key + (pid,)]["ryds"] += yds
                ev[key + (pid,)]["rtk"] += 1
            if yds <= 1:
                for pid in set(tfl) | set(tk):
                    ev[key + (pid,)]["stop"] += 1
        for pid in set(tk) | set(tfl):
            ev[key + (pid,)]["tkl"] += 1
        for pid in ids_of(r, ["forced_fumble_player_1_player_id", "forced_fumble_player_2_player_id"]):
            ev[key + (pid,)]["ff"] += 1


# ------------------------------------------------------------------ snap counts and PFR
def load_snaps(years, ids):
    """Linebackers by game: {(season, week, gsis): {team, pos, snaps, name}}, plus a count of every position seen."""
    out, seen = {}, Counter()
    for y in years:
        try:
            rows = list(csv.DictReader(io.StringIO(download([SNAP_URL], y))))
        except Exception as e:
            print("  %d: snap counts not available (%s)" % (y, e))
            continue
        n = lb = noid = 0
        ex = []
        yseen = Counter()
        for r in rows:
            if r.get("game_type") not in (None, "", "REG"):
                continue
            pos = (r.get("position") or "").strip().upper()
            seen[pos] += 1
            yseen[pos] += 1
            if pos not in LB_POS:
                continue
            sn = to_float(r.get("defense_snaps"))
            if not sn:
                continue
            lb += 1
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
        print("  %d: linebacker snap counts loaded (%d player-games from %d linebacker rows in the file)" % (y, n, lb))
        print("  %d: every position label in the file: %s" % (y, ", ".join("%s %d" % kv for kv in yseen.most_common(40))))
        if noid:
            print("  %d: %d of %d linebacker rows skipped because the player has no id match (for example %s)" % (y, noid, lb, ", ".join(ex)))
    return out, seen


def load_pfr_def(years, ids):
    """{(season, week, gsis): {...}} from the Pro Football Reference defense file (None for a column that is missing)."""
    out = {}
    cols = {"prs": ["def_pressures", "pressures"], "mt": ["def_missed_tackles", "missed_tackles"], "blz": ["def_times_blitzed", "times_blitzed", "blitzes"],
            "tgt": ["def_targets", "targets"], "cmp": ["def_completions_allowed", "completions_allowed"], "cyd": ["def_yards_allowed", "yards_allowed"],
            "yac": ["def_yards_after_catch", "yards_after_catch"], "ints": ["def_ints", "def_interceptions", "interceptions"]}
    for y in years:
        try:
            text = download(PFRDEF_URLS, y)
        except Exception as e:
            print("  %d: PFR defense file not available (%s); coverage and missed tackles skipped for this season" % (y, e))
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
            out[(y, int(wk), gid)] = {k: pick(row, v) for k, v in cols.items()}
            n += 1
        got = sum(1 for k, v in out.items() if k[0] == y and v["tgt"] is not None)
        print("  %d: PFR defense loaded (%d player-games, %d with targets)" % (y, n, got))
    return out


# ------------------------------------------------------------------ rows
def new_counter():
    return Counter({k: 0.0 for k in COUNTERS})


def add(c, g):
    for k in COUNTERS:
        c[k] += g.get(k, 0) or 0


def metrics(c, share=None):
    m = {}
    have = c["cov_n"] > 0
    m["run_stop"] = c["stop"] / c["run_snaps"] if c["run_snaps"] else None
    m["cov_ys"] = c["cyd"] / c["cov_snaps"] if have and c["cov_snaps"] else None
    m["cov_ypt"] = c["cyd"] / c["tgt"] if have and c["tgt"] else None
    m["ball"] = (c["ints"] + c["pd"]) / c["cov_snaps"] if have and c["cov_snaps"] else None
    m["tackle_q"] = 1.0 - c["mt"] / c["tk_att"] if c["tk_att"] and c["prs_n"] else None
    m["rush"] = c["prs"] / c["pr_p"] if c["prs_n"] and c["pr_p"] else None
    m["tgt_rate"] = c["tgt"] / c["cov_snaps"] if have and c["cov_snaps"] else None
    m["comp_pct"] = c["cmp"] / c["tgt"] if have and c["tgt"] else None
    m["run_yds"] = c["ryds"] / c["rtk"] if c["rtk"] else None
    m["snap_share"] = share
    return m


def grade_rows(rows, level):
    by_season = defaultdict(list)
    for r in rows:
        by_season[r["season"]].append(r)
    need = MIN_SEASON if level == "season" else MIN_GAME
    for season, rs in by_season.items():
        stats = {}
        for k, g, vol, low in METRICS:
            vals = [r[k] for r in rs if r[k] is not None and r[vol] >= REF_MIN[level][k]]
            stats[k] = spread(vals) if len(vals) >= 8 else None

        def zof(r, k, low):
            z = max(-3, min(3, (r[k] - stats[k][0]) / stats[k][1]))
            return -z if low else z

        def comp(r):
            num = den = 0.0
            for k, g, vol, low in METRICS:
                if stats[k] is not None and r[k] is not None:
                    num += WEIGHTS[k] * zof(r, k, low)
                    den += WEIGHTS[k]
            return num / den if den else None

        ref = [v for v in (comp(r) for r in rs if r["def_snaps"] >= need) if v is not None]
        ms = spread(ref) if len(ref) >= 8 else (0.0, 1.0)
        for r in rs:
            for k, g, vol, low in METRICS:
                r[g] = to_grade(zof(r, k, low)) if stats[k] is not None and r[k] is not None else None
            c = comp(r)
            r["grade"] = to_grade(max(-3, min(3, (c - ms[0]) / ms[1]))) if c is not None else 60
            r["sample"] = "full" if r["def_snaps"] >= need else "small"


# ------------------------------------------------------------------ main
def main():
    this = current_season()
    years = list(range(max(2018, this - YEARS_BACK), this + 1))
    ids = load_pfr_ids()
    if not ids:
        print("No player id list; leaving existing files untouched.")
        sys.exit(1)
    snaps, seen = load_snaps(years, ids)
    if not snaps:
        print("No linebacker snap counts loaded (positions seen: %s); leaving existing files untouched." % ", ".join("%s %d" % kv for kv in seen.most_common(14)))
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

    game = {}
    for (y, wk, gid), s in snaps.items():
        cx = ctx.get((y, wk, s["team"]))
        if not cx or not (cx["db"] + cx["run"]):
            continue
        plays = float(cx["db"] + cx["run"])
        e, p = ev.get((y, wk, gid), {}), pfr.get((y, wk, gid)) or {}
        g = {"season": y, "week": wk, "game_id": cx["gid"], "gsis_id": gid, "name": s["name"], "team": s["team"], "opp": cx["opp"], "pos": s["pos"]}
        g["def_snaps"] = s["snaps"]
        g["pr_snaps"] = s["snaps"] * cx["db"] / plays
        g["run_snaps"] = s["snaps"] - g["pr_snaps"]
        for k in ("stop", "tfl", "tkl", "ff", "pd", "ryds", "rtk"):
            g[k] = float(e.get(k, 0))
        prs, mt, tgt = p.get("prs"), p.get("mt"), p.get("tgt")
        blz = p.get("blz") or 0.0
        g["prs_n"] = 1.0 if prs is not None else 0.0
        g["prs"], g["mt"] = prs or 0.0, mt or 0.0
        g["blz"] = blz
        g["tk_att"] = (g["tkl"] + g["mt"]) if prs is not None else 0.0
        g["pr_p"] = g["pr_snaps"] if prs is not None else 0.0
        has_cov = tgt is not None and p.get("cyd") is not None
        g["cov_n"] = 1.0 if has_cov else 0.0
        g["cov_snaps"] = max(0.0, g["pr_snaps"] - blz) if has_cov else 0.0
        g["tgt"] = tgt or 0.0 if has_cov else 0.0
        g["cmp"] = (p.get("cmp") or 0.0) if has_cov else 0.0
        g["cyd"] = (p.get("cyd") or 0.0) if has_cov else 0.0
        g["yac"] = (p.get("yac") or 0.0) if has_cov else 0.0
        g["ints"] = (p.get("ints") or 0.0) if has_cov else 0.0
        g["pd"] = g["pd"] if has_cov else 0.0
        g["_share"] = s["snaps"] / plays
        game[(y, wk, gid)] = g

    # one position label per player-season; rushing outside linebackers go to the edge grades instead
    tot = defaultdict(lambda: defaultdict(float))
    act = defaultdict(float)
    for (y, wk, gid), g in game.items():
        tot[(y, gid)][g["pos"]] += g["def_snaps"]
        act[(y, gid)] += g["prs"]
    keep, dropped = set(), 0
    for key, d in tot.items():
        pos = max(d.items(), key=lambda kv: kv[1])[0]
        if pos == "OLB" and act[key] >= EDGE_MIN_ACTIONS:
            dropped += 1
        else:
            keep.add(key)
    print("  player-seasons: %d linebackers kept, %d rushing outside linebackers left to the edge grades (pressure count only here; the edge grades also count sacks and hits)" % (len(keep), dropped))

    names = {(y, gid): g["name"] for (y, wk, gid), g in game.items()}
    grows, srows, sc, steam, sgames = [], [], {}, {}, defaultdict(set)
    for (y, wk, gid), g in game.items():
        if (y, gid) not in keep:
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
        r = {"season": y, "gsis_id": gid, "name": names.get((y, gid), gid), "team": steam[(y, gid)].most_common(1)[0][0], "games": len(sgames[(y, gid)])}
        r.update({k: c[k] for k in COUNTERS})
        r.update(metrics(c, None))
        srows.append(r)
    if not grows:
        print("  no rows built; leaving existing files untouched")
        sys.exit(1)
    grade_rows(grows, "game")
    grade_rows(srows, "season")
    by_year = defaultdict(list)
    for r in srows:
        by_year[r["season"]].append(r)
    for y, rs in by_year.items():
        for i, r in enumerate(sorted([r for r in rs if r["sample"] == "full"], key=lambda r: (-r["grade"], -(r["run_stop"] or 0))), 1):
            r["rank"] = i
    for r in srows:
        r.setdefault("rank", "")
    gcols = ["season", "week", "game_id", "gsis_id", "name", "team", "opp"] + COUNTERS + METRIC_COLS + GRADE_COLS
    scols = ["season", "gsis_id", "name", "team", "games"] + COUNTERS + METRIC_COLS + GRADE_COLS + ["rank"]
    grows.sort(key=lambda r: (r["season"], r["week"], r["team"], r["name"]))
    srows.sort(key=lambda r: (r["season"], -r["grade"], r["name"]))
    write_csv(OUT[0], [rounded(r) for r in grows], gcols)
    write_csv(OUT[1], [rounded(r) for r in srows], scols)
    full = sum(1 for r in srows if r["sample"] == "full")
    print("  wrote %d game rows and %d season rows (%d full-sample seasons)" % (len(grows), len(srows), full))


if __name__ == "__main__":
    main()

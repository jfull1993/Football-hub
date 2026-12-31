"""Defensive back grades: cornerbacks and safeties, graded as two separate groups. Rebuilt each run; changes nothing else.

Free sources only:
  nflverse play-by-play        tackles, run stops, passes defended, pass interference and defensive holding penalties (2018 on)
  nflverse snap counts         who played, defensive snaps, position and team in each game
  Pro Football Reference       targets, completions, yards allowed, interceptions, blitzes, pressures, missed tackles ("pfr_advstats", defense)

Writes (same layout as the other grade files):
  data/grades_cb_games.csv     data/grades_cb_seasons.csv     cornerbacks
  data/grades_s_games.csv      data/grades_s_seasons.csv      safeties

Nobody outside PFF knows exactly how many snaps a player covered, so pass snaps are estimated as his defensive snaps in a game times the share of plays
that game that were dropbacks, and coverage snaps are those minus his blitzes. From 2025 the snap counts often label defensive backs just "DB" or "S";
those players are sorted into corner or safety by the label they had in other seasons, then by the nflverse players file. If a source cannot be loaded
the existing files are left untouched."""
import csv
import io
import sys
from collections import Counter, defaultdict

from fetch_context import PBP_URLS, SNAP_URL, download, write_csv
from fetch_dl_grades import ids_of, load_player_info, rounded, spread, to_grade
from fetch_lb_grades import load_pfr_def
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float
from rb_sources import load_pfr_ids

OUT = {"CB": ("data/grades_cb_games.csv", "data/grades_cb_seasons.csv"), "S": ("data/grades_s_games.csv", "data/grades_s_seasons.csv")}
CB_POS = {"CB"}
S_POS = {"S", "FS", "SS", "SAF"}
GENERIC_POS = {"DB"}     # 2025 on, some defensive backs are labeled just "DB"; sorted into corner or safety below
MIN_SEASON = 300         # defensive snaps for a full-sample season
MIN_GAME = 30            # and for a full-sample game
PEN_TYPES = {"defensive pass interference", "defensive holding"}
# metric key, component grade column, volume column, lower is better
METRICS = [("cov_ys", "g_cov", "cov_snaps", True), ("cov_ypt", "g_ypt", "tgt", True), ("catch", "g_catch", "tgt", True),
           ("ball", "g_ball", "tgt", False), ("tackle_q", "g_tkl", "tk_att", False), ("run_stop", "g_stop", "run_snaps", False),
           ("pen", "g_pen", "cov_snaps", True), ("rush", "g_rush", "pr_p", False)]
# weights follow how well each part predicted later results in the prediction check (analyze_db_predict.py)
WEIGHTS = {"CB": {"cov_ys": 30, "cov_ypt": 5, "catch": 15, "ball": 10, "tackle_q": 5, "run_stop": 30, "pen": 5, "rush": 0},
           "S": {"cov_ys": 20, "cov_ypt": 5, "catch": 5, "ball": 15, "tackle_q": 5, "run_stop": 35, "pen": 5, "rush": 10}}
REF_MIN = {"season": {"cov_ys": 100, "cov_ypt": 15, "catch": 15, "ball": 15, "tackle_q": 20, "run_stop": 100, "pen": 100, "rush": 100},
           "game": {"cov_ys": 10, "cov_ypt": 2, "catch": 2, "ball": 2, "tackle_q": 3, "run_stop": 8, "pen": 10, "rush": 8}}
COUNTERS = ["def_snaps", "pr_snaps", "run_snaps", "cov_snaps", "stop", "tfl", "tkl", "mt", "tk_att", "ff", "pd", "ints", "tgt", "cmp", "cyd", "yac",
            "blz", "prs", "pen", "ryds", "rtk", "prs_n", "pr_p", "cov_n"]
METRIC_COLS = ["cov_ys", "cov_ypt", "catch", "ball", "tackle_q", "run_stop", "pen", "rush", "tgt_rate", "yac_rec", "run_yds", "snap_share"]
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
        wk = int(float(r["week"]))
        key = (season, wk)
        # coverage penalties can sit on plays that are not counted as passes, so they are read first
        if r.get("penalty") == "1" and (r.get("penalty_type") or "").strip().lower() in PEN_TYPES and norm_team(r.get("penalty_team") or "") == dfn:
            for pid in ids_of(r, ["penalty_player_id"]):
                ev[key + (pid,)]["pen"] += 1
        kneel = r.get("qb_kneel") == "1" or r.get("qb_spike") == "1"
        two = r.get("two_point_attempt") == "1"
        is_db = r.get("qb_dropback") == "1" and not kneel and not two
        is_run = r.get("play_type") == "run" and r.get("qb_dropback") != "1" and not kneel and not two
        if not (is_db or is_run):
            continue
        c = ctx.setdefault((season, wk, dfn), {"gid": r["game_id"], "opp": off, "db": 0, "run": 0})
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


# ------------------------------------------------------------------ snap counts
def load_snaps(years, ids):
    """Defensive backs by game: {(season, week, gsis): {team, pos, snaps, name}}, plus a count of every position seen."""
    out, seen = {}, Counter()
    for y in years:
        try:
            rows = list(csv.DictReader(io.StringIO(download([SNAP_URL], y))))
        except Exception as e:
            print("  %d: snap counts not available (%s)" % (y, e))
            continue
        n = db = noid = 0
        ex = []
        yseen = Counter()
        for r in rows:
            if r.get("game_type") not in (None, "", "REG"):
                continue
            pos = (r.get("position") or "").strip().upper()
            seen[pos] += 1
            yseen[pos] += 1
            if pos not in CB_POS and pos not in S_POS and pos not in GENERIC_POS:
                continue
            sn = to_float(r.get("defense_snaps"))
            if not sn:
                continue
            db += 1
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
        print("  %d: defensive back snap counts loaded (%d player-games from %d defensive back rows in the file)" % (y, n, db))
        print("  %d: every position label in the file: %s" % (y, ", ".join("%s %d" % kv for kv in yseen.most_common(40))))
        if noid:
            print("  %d: %d of %d defensive back rows skipped because the player has no id match (for example %s)" % (y, noid, db, ", ".join(ex)))
    return out, seen


def resolve_generic(snaps):
    """Turns each generic "DB" row into CB or S. Order: his own CB/S label in another season, then the players file position."""
    own = defaultdict(Counter)
    for (y, wk, gid), s in snaps.items():
        if s["pos"] in CB_POS:
            own[gid]["CB"] += s["snaps"]
        elif s["pos"] in S_POS:
            own[gid]["S"] += s["snaps"]
    info = load_player_info()
    how, unresolved, cache = Counter(), [], {}
    for (y, wk, gid), s in snaps.items():
        if s["pos"] not in GENERIC_POS:
            continue
        if gid not in cache:
            res, src = None, ""
            if own.get(gid):
                res, src = own[gid].most_common(1)[0][0], "his label in another season"
            else:
                pos = info.get(gid, ("", None))[0]
                if pos == "CB":
                    res, src = "CB", "players file position"
                elif pos in S_POS:
                    res, src = "S", "players file position"
            cache[gid] = (res, src)
            if res:
                how[src] += 1
            else:
                unresolved.append(s["name"])
        s["pos"] = cache[gid][0] or "DB"
    print("  generic DB players sorted into corner or safety: " + (", ".join("%d by %s" % (n, k) for k, n in how.most_common()) or "none") +
          ("; %d could not be sorted and are left out (for example %s)" % (len(unresolved), ", ".join(unresolved[:4])) if unresolved else ""))


# ------------------------------------------------------------------ rows
def new_counter():
    return Counter({k: 0.0 for k in COUNTERS})


def add(c, g):
    for k in COUNTERS:
        c[k] += g.get(k, 0) or 0


def metrics(c, share=None):
    m = {}
    have = c["cov_n"] > 0
    m["cov_ys"] = c["cyd"] / c["cov_snaps"] if have and c["cov_snaps"] else None
    m["cov_ypt"] = c["cyd"] / c["tgt"] if have and c["tgt"] else None
    m["catch"] = c["cmp"] / c["tgt"] if have and c["tgt"] else None
    m["ball"] = (c["ints"] + c["pd"]) / c["tgt"] if have and c["tgt"] else None
    m["tackle_q"] = 1.0 - c["mt"] / c["tk_att"] if c["tk_att"] and c["prs_n"] else None
    m["run_stop"] = c["stop"] / c["run_snaps"] if c["run_snaps"] else None
    m["pen"] = c["pen"] / c["cov_snaps"] if have and c["cov_snaps"] else None
    m["rush"] = c["prs"] / c["pr_p"] if c["prs_n"] and c["pr_p"] else None
    m["tgt_rate"] = c["tgt"] / c["cov_snaps"] if have and c["cov_snaps"] else None
    m["yac_rec"] = c["yac"] / c["cmp"] if have and c["cmp"] else None
    m["run_yds"] = c["ryds"] / c["rtk"] if c["rtk"] else None
    m["snap_share"] = share
    return m


def grade_rows(rows, level, group):
    by_season = defaultdict(list)
    for r in rows:
        by_season[r["season"]].append(r)
    need = MIN_SEASON if level == "season" else MIN_GAME
    wt = WEIGHTS[group]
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
                if wt[k] and stats[k] is not None and r[k] is not None:
                    num += wt[k] * zof(r, k, low)
                    den += wt[k]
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
    resolve_generic(snaps)
    snaps = {k: v for k, v in snaps.items() if v["pos"] in CB_POS or v["pos"] in S_POS}
    if not snaps:
        print("No defensive back snap counts loaded (positions seen: %s); leaving existing files untouched." % ", ".join("%s %d" % kv for kv in seen.most_common(14)))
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
        for k in ("stop", "tfl", "tkl", "ff", "pd", "pen", "ryds", "rtk"):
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
        g["tgt"] = (tgt or 0.0) if has_cov else 0.0
        g["cmp"] = (p.get("cmp") or 0.0) if has_cov else 0.0
        g["cyd"] = (p.get("cyd") or 0.0) if has_cov else 0.0
        g["yac"] = (p.get("yac") or 0.0) if has_cov else 0.0
        g["ints"] = (p.get("ints") or 0.0) if has_cov else 0.0
        g["pd"] = g["pd"] if has_cov else 0.0
        g["pen"] = g["pen"] if has_cov else 0.0
        g["_share"] = s["snaps"] / plays
        game[(y, wk, gid)] = g

    # one group per player-season, by where he played most
    tot = defaultdict(lambda: defaultdict(float))
    for (y, wk, gid), g in game.items():
        tot[(y, gid)]["CB" if g["pos"] in CB_POS else "S"] += g["def_snaps"]
    groups = {key: max(d.items(), key=lambda kv: kv[1])[0] for key, d in tot.items()}
    print("  player-seasons: %d corner, %d safety" % (sum(1 for v in groups.values() if v == "CB"), sum(1 for v in groups.values() if v == "S")))

    names = {(y, gid): g["name"] for (y, wk, gid), g in game.items()}
    for grp in ("CB", "S"):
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
            r = {"season": y, "gsis_id": gid, "name": names.get((y, gid), gid), "team": steam[(y, gid)].most_common(1)[0][0], "games": len(sgames[(y, gid)])}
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
            for i, r in enumerate(sorted([r for r in rs if r["sample"] == "full"], key=lambda r: (-r["grade"], r["cov_ys"] if r["cov_ys"] is not None else 99)), 1):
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

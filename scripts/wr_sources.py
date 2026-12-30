"""Data loaders for the receiver grades (wide receivers, and tight ends later). Every source is optional: if a download or a column is missing,
it is skipped and the log says so.

Used by fetch_wr_grades.py. Nothing here writes files."""
import csv
import io
import re

from fetch_context import BASE, download
from fetch_splits import load_stats, to_float
from rb_sources import pick, load_pfr_ids, load_pfr_rec, load_snaps  # noqa: F401  (re-used as they are)

NGSREC_URLS = [BASE + "nextgen_stats/ngs_receiving.csv.gz", BASE + "nextgen_stats/ngs_receiving.csv"]
FTN_URLS = [BASE + "ftn_charting/ftn_charting_{y}.csv", BASE + "ftn_charting/ftn_charting_{y}.csv.gz"]
PART_URLS = [BASE + "pbp_participation/pbp_participation_{y}.csv", BASE + "pbp_participation/pbp_participation_{y}.csv.gz"]
FFO_URLS = ["https://github.com/ffverse/ffopportunity/releases/download/latest-data/ep_weekly_{y}.csv",
            "https://github.com/ffverse/ffopportunity/releases/download/latest-data/ep_weekly_{y}.csv.gz"]

# the route a targeted receiver ran, grouped by how far downfield it goes
ROUTE_GROUP = {"GO": "deep", "POST": "deep", "CORNER": "deep", "WHEEL": "deep",
               "DEEP OUT": "mid", "IN/DIG": "mid", "HITCH/CURL": "mid",
               "QUICK OUT": "quick", "SLANT": "quick", "SHALLOW CROSS/DRAG": "quick", "TEXAS/ANGLE": "quick",
               "SCREEN": "scr", "SWING": "scr"}
PERS = re.compile(r"(\d+)\s*(RB|TE|WR)")


def truthy(v):
    return str(v).strip().lower() in ("1", "1.0", "true", "t")


def personnel(text):
    """'1 RB, 1 TE, 3 WR' -> (1, 1, 3), or None if the text is empty."""
    d = {k: int(n) for n, k in PERS.findall(text or "")}
    return (d.get("RB", 0), d.get("TE", 0), d.get("WR", 0)) if d else None


def load_players(years, positions):
    """Players at these positions and their weekly fantasy points (PPR) from the nflverse weekly player stats.
    Returns (ids {season: set of gsis ids}, fantasy {(season, week, gsis): points})."""
    ids_by_year, fantasy = {}, {}
    for y in years:
        ids = set()
        for r in load_stats(y):
            if (r.get("position") or r.get("position_group") or "") not in positions:
                continue
            if r.get("season_type") not in (None, "", "REG"):
                continue
            pid, wk = r.get("player_id"), to_float(r.get("week"))
            if not pid or wk is None:
                continue
            ids.add(pid)
            pts = to_float(r.get("fantasy_points_ppr"))
            if pts is not None:
                fantasy[(y, int(wk), pid)] = pts
        ids_by_year[y] = ids
        print("  %d: %d players at %s found in the weekly player stats" % (y, len(ids), "/".join(sorted(positions))))
    return ids_by_year, fantasy


def load_ngs_rec():
    """Next Gen Stats receiving by (season, week, gsis): separation, cushion, expected yards after catch and yards after catch above expectation.
    Only players above Next Gen's minimum number of targets are listed."""
    try:
        text = download(NGSREC_URLS)
    except Exception as e:
        print("  Next Gen receiving not available (%s)" % e)
        return {}
    out, first = {}, True
    for row in csv.DictReader(io.StringIO(text)):
        if first:
            first = False
            lack = [c for c in ("avg_separation", "avg_cushion", "avg_expected_yac", "avg_yac_above_expectation") if c not in row]
            if lack:
                print("  Next Gen receiving lacks column(s): %s; columns are: %s" % (", ".join(lack), ", ".join(list(row.keys())[:40])))
        wk = to_float(row.get("week"))
        if row.get("season_type") not in (None, "", "REG") or not wk or wk < 1:
            continue
        gid, t = row.get("player_gsis_id"), to_float(row.get("targets"))
        if not gid or not t:
            continue
        out[(int(float(row["season"])), int(wk), gid)] = {
            "t": t, "r": to_float(row.get("receptions")) or 0.0, "sep": to_float(row.get("avg_separation")), "cush": to_float(row.get("avg_cushion")),
            "xyac": to_float(row.get("avg_expected_yac")), "yoe": to_float(row.get("avg_yac_above_expectation"))}
    print("  Next Gen receiving loaded (%d receiver-games)" % len(out))
    return out


def load_ftn(y):
    """Charting flags keyed by (game_id, play_id): contested, catchable, created reception, drop, play action, screen, motion, number of blitzers."""
    try:
        text = download(FTN_URLS, y)
    except Exception as e:
        print("  %d: FTN charting not available (%s)" % (y, e))
        return {}
    out, cols = {}, None
    for row in csv.DictReader(io.StringIO(text)):
        if cols is None:
            cols = set(row.keys())
            if not {"nflverse_game_id", "nflverse_play_id"} <= cols:
                print("  %d: FTN charting has no nflverse ids; skipped" % y)
                return {}
            want = ["is_contested_ball", "is_catchable_ball", "is_created_reception", "is_drop", "is_play_action", "is_screen_pass", "is_motion", "n_blitzers"]
            lack = [w for w in want if w not in cols]
            if lack:
                print("  %d: FTN charting has no column(s): %s" % (y, ", ".join(lack)))
        pid = to_float(row.get("nflverse_play_id"))
        if pid is None:
            continue
        flag = lambda n: truthy(row.get(n)) if n in row else None
        out[(row["nflverse_game_id"], int(pid))] = {
            "co": flag("is_contested_ball"), "cat": flag("is_catchable_ball"), "cr": flag("is_created_reception"), "dr": flag("is_drop"),
            "pa": flag("is_play_action"), "scr": flag("is_screen_pass"), "mot": flag("is_motion"),
            "nbl": to_float(row.get("n_blitzers")) if "n_blitzers" in row else None}
    print("  %d: FTN charting loaded (%d plays)" % (y, len(out)))
    return out


def load_part(y, wrs):
    """Participation by (game_id, play_id): (receivers on the field, route of the targeted receiver, 'man' or 'zone', coverage 1-4,
    pass rushers, time to throw, was pressured, personnel). {} if the file is missing."""
    try:
        text = download(PART_URLS, y)
    except Exception as e:
        print("  %d: participation file not available (%s)" % (y, e))
        return {}
    out = {}
    seen = rt = mz = cv = ttt = pr = ps = 0
    for row in csv.DictReader(io.StringIO(text)):
        seen += 1
        if seen == 1:
            lack = [c for c in ("route", "defense_man_zone_type", "defense_coverage_type", "number_of_pass_rushers", "time_to_throw", "was_pressure") if c not in row]
            if lack:
                print("  %d: participation file lacks column(s): %s" % (y, ", ".join(lack)))
        gid, pid = row.get("nflverse_game_id") or row.get("old_game_id"), to_float(row.get("play_id"))
        if not gid or pid is None:
            continue
        on = tuple(p for p in (row.get("offense_players") or "").split(";") if p in wrs)
        route = (row.get("route") or "").strip().upper() or None
        m = (row.get("defense_man_zone_type") or "").upper()
        man_zone = "man" if "MAN" in m else "zone" if "ZONE" in m else None
        cm = re.fullmatch(r"COVER[\s_-]?([1-4])", (row.get("defense_coverage_type") or "").strip().upper())
        cover = cm.group(1) if cm else None
        rush, tt = to_float(row.get("number_of_pass_rushers")), to_float(row.get("time_to_throw"))
        press = truthy(row.get("was_pressure")) if (row.get("was_pressure") or "") != "" else None
        rt += route is not None
        mz += man_zone is not None
        cv += cover is not None
        ttt += tt is not None
        pr += press is not None
        out[(gid, int(pid))] = (on, route, man_zone, cover, rush, tt, press, personnel(row.get("offense_personnel")))
        ps += 1
    print("  %d: participation file read (%d plays; route on %d, man/zone on %d, coverage shell on %d, time to throw on %d, pressure on %d)" % (y, ps, rt, mz, cv, ttt, pr))
    return out


def load_ffo(years, positions):
    """Expected fantasy points and expected touchdowns by (season, week, gsis), from the ffverse ffopportunity releases."""
    out = {}
    for y in years:
        try:
            text = download(FFO_URLS, y)
        except Exception as e:
            print("  %d: expected fantasy points not available (%s)" % (y, e))
            continue
        n = 0
        for i, row in enumerate(csv.DictReader(io.StringIO(text))):
            if i == 0 and "total_fantasy_points_exp" not in row:
                print("  %d: expected fantasy file lacks total_fantasy_points_exp; columns are: %s" % (y, ", ".join(list(row.keys())[:30])))
                break
            if row.get("position") not in (None, "") and row.get("position") not in positions:
                continue
            gid, wk = row.get("player_id") or row.get("gsis_id"), pick(row, ["week"])
            fx = pick(row, ["total_fantasy_points_exp"])
            if gid and wk is not None and fx is not None:
                out[(y, int(wk), gid)] = {"fpx": fx, "td_exp": (pick(row, ["rush_touchdown_exp"]) or 0.0) + (pick(row, ["rec_touchdown_exp"]) or 0.0)}
                n += 1
        print("  %d: expected fantasy points loaded (%d player-games)" % (y, n))
    return out

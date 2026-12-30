"""Data loaders for the running back grades. Every source is optional: if a download or a column is missing, it is skipped and the log says so.

Used by fetch_rb_grades.py. Nothing here writes files."""
import csv
import io
from collections import defaultdict

from fetch_context import BASE, PLAYERS_URLS, SNAP_URL, download
from fetch_splits import load_stats, norm_team, to_float

NGSRUSH_URLS = [BASE + "nextgen_stats/ngs_rushing.csv.gz", BASE + "nextgen_stats/ngs_rushing.csv"]
PFRRUSH_URLS = [BASE + "pfr_advstats/advstats_week_rush_{y}.csv", BASE + "pfr_advstats/advstats_week_rush_{y}.csv.gz"]
PFRREC_URLS = [BASE + "pfr_advstats/advstats_week_rec_{y}.csv", BASE + "pfr_advstats/advstats_week_rec_{y}.csv.gz"]
PART_URLS = [BASE + "pbp_participation/pbp_participation_{y}.csv", BASE + "pbp_participation/pbp_participation_{y}.csv.gz"]
FFO_URLS = ["https://github.com/ffverse/ffopportunity/releases/download/latest-data/ep_weekly_{y}.csv",
            "https://github.com/ffverse/ffopportunity/releases/download/latest-data/ep_weekly_{y}.csv.gz"]


def pick(row, names):
    for n in names:
        if n in row and row[n] not in (None, ""):
            return to_float(row[n])
    return None


def load_backs(years):
    """Running backs and their weekly fantasy points (PPR) from the nflverse weekly player stats.
    Returns (backs {season: set of gsis ids}, fantasy {(season, week, gsis): points})."""
    backs, fantasy = {}, {}
    for y in years:
        ids = set()
        for r in load_stats(y):
            if (r.get("position") or r.get("position_group") or "") != "RB":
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
        backs[y] = ids
        print("  %d: %d running backs found in the weekly player stats" % (y, len(ids)))
    return backs, fantasy


def load_pfr_ids():
    """Pro Football Reference id -> nflverse id."""
    out = {}
    try:
        for r in csv.DictReader(io.StringIO(download(PLAYERS_URLS))):
            if r.get("pfr_id") and r.get("gsis_id"):
                out[r["pfr_id"]] = r["gsis_id"]
    except Exception as e:
        print("  player id list not available (%s); Pro Football Reference stats and snap shares skipped" % e)
    return out


def load_ngs_rush():
    """Next Gen Stats rushing by (season, week, gsis): yards over expected per carry, share of carries into 8+ defenders, time to the line."""
    try:
        text = download(NGSRUSH_URLS)
    except Exception as e:
        print("  Next Gen rushing not available (%s)" % e)
        return {}
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        wk = to_float(row.get("week"))
        if row.get("season_type") not in (None, "", "REG") or not wk or wk < 1:
            continue
        gid, att = row.get("player_gsis_id"), to_float(row.get("rush_attempts"))
        if not gid or not att:
            continue
        out[(int(float(row["season"])), int(wk), gid)] = {
            "att": att, "yoe": to_float(row.get("rush_yards_over_expected_per_att")),
            "stack": to_float(row.get("percent_attempts_gte_eight_defenders")), "tlos": to_float(row.get("avg_time_to_los"))}
    print("  Next Gen rushing loaded (%d back-games)" % len(out))
    return out


def load_pfr_rush(years, ids):
    """Pro Football Reference rushing: yards before and after contact, broken tackles."""
    out = {}
    if not ids:
        return out
    for y in years:
        try:
            text = download(PFRRUSH_URLS, y)
        except Exception as e:
            print("  %d: PFR rushing not available (%s)" % (y, e))
            continue
        n = seen = 0
        for row in csv.DictReader(io.StringIO(text)):
            seen += 1
            if row.get("game_type") not in (None, "", "REG"):
                continue
            gid = ids.get(row.get("pfr_player_id") or row.get("pfr_id") or "")
            wk, car = pick(row, ["week"]), pick(row, ["carries", "rushing_att"])
            ybc, yac = pick(row, ["rushing_yards_before_contact"]), pick(row, ["rushing_yards_after_contact"])
            if seen == 1 and (ybc is None or yac is None):
                print("  %d: PFR rushing file lacks contact columns; columns are: %s" % (y, ", ".join(list(row.keys())[:30])))
            if not gid or wk is None or not car:
                continue
            out[(y, int(wk), gid)] = {"car": car, "ybc": ybc, "yac": yac, "bt": pick(row, ["rushing_broken_tackles"])}
            n += 1
        print("  %d: PFR rushing loaded (%d back-games)" % (y, n))
    return out


def load_pfr_rec(years, ids):
    """Pro Football Reference receiving: broken tackles and drops."""
    out = {}
    if not ids:
        return out
    for y in years:
        try:
            text = download(PFRREC_URLS, y)
        except Exception as e:
            print("  %d: PFR receiving not available (%s)" % (y, e))
            continue
        n = seen_r = 0
        for row in csv.DictReader(io.StringIO(text)):
            if row.get("game_type") not in (None, "", "REG"):
                continue
            gid = ids.get(row.get("pfr_player_id") or row.get("pfr_id") or "")
            wk = pick(row, ["week"])
            tgt = pick(row, ["targets", "receiving_tgt", "tgt", "receiving_targets"])
            if tgt is None:
                tgt = pick(row, ["receptions", "receiving_rec", "rec"])
            if seen_r == 0:
                print("  %d: PFR receiving columns: %s" % (y, ", ".join(list(row.keys())[:30])))
            seen_r += 1
            if not gid or wk is None or tgt is None:
                continue
            out[(y, int(wk), gid)] = {"tgt": tgt, "bt": pick(row, ["receiving_broken_tackles"]), "drop": pick(row, ["receiving_drop"])}
            n += 1
        print("  %d: PFR receiving loaded (%d back-games)" % (y, n))
    return out


def load_snaps(years, ids):
    """Share of his team's offensive snaps by (season, week, gsis)."""
    out = {}
    if not ids:
        return out
    for y in years:
        try:
            rows = list(csv.DictReader(io.StringIO(download([SNAP_URL], y))))
        except Exception as e:
            print("  %d: snap counts not available (%s)" % (y, e))
            continue
        n = 0
        for r in rows:
            if r.get("game_type") not in (None, "", "REG"):
                continue
            gid, wk, pct = ids.get(r.get("pfr_player_id") or ""), to_float(r.get("week")), to_float(r.get("offense_pct"))
            if gid and wk is not None and pct is not None:
                out[(y, int(wk), gid)] = pct / 100.0 if pct > 1.5 else pct
                n += 1
        print("  %d: snap counts loaded (%d player-games)" % (y, n))
    return out


def load_ffo(years):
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
            if row.get("position") not in (None, "", "RB", "HB"):
                continue
            gid, wk = row.get("player_id") or row.get("gsis_id"), pick(row, ["week"])
            fx = pick(row, ["total_fantasy_points_exp"])
            if gid and wk is not None and fx is not None:
                out[(y, int(wk), gid)] = {"fpx": fx, "td_exp": (pick(row, ["rush_touchdown_exp"]) or 0.0) + (pick(row, ["rec_touchdown_exp"]) or 0.0)}
                n += 1
        print("  %d: expected fantasy points loaded (%d back-games)" % (y, n))
    return out


def load_part(y, backs):
    """Participation by (game_id, play_id): the running backs on the field and the number of defenders in the box. {} if missing."""
    try:
        text = download(PART_URLS, y)
    except Exception as e:
        print("  %d: participation file not available (%s)" % (y, e))
        return {}
    out = {}
    seen = box = 0
    for row in csv.DictReader(io.StringIO(text)):
        seen += 1
        gid, pid = row.get("nflverse_game_id") or row.get("old_game_id"), to_float(row.get("play_id"))
        if not gid or pid is None:
            continue
        on = [p for p in (row.get("offense_players") or "").split(";") if p in backs]
        b = to_float(row.get("defenders_in_box"))
        box += b is not None
        out[(gid, int(pid))] = (on, b)
    print("  %d: participation file read (%d plays; box count on %d)" % (y, seen, box))
    return out

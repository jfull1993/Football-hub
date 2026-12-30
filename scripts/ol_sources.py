"""Data loaders for the offensive line grades. Every source is optional: if a download or a column is missing, it is skipped and the log says so.

Used by fetch_ol_grades.py. Nothing here writes files."""
import csv
import io
from collections import Counter

from fetch_context import SNAP_URL, download
from fetch_splits import norm_team, to_float
from rb_sources import PART_URLS, load_pfr_ids  # noqa: F401  (re-used as it is)
from wr_sources import load_ftn, truthy  # noqa: F401

OL_POS = {"T", "G", "C", "OT", "OG", "OL", "LT", "LG", "RT", "RG"}
GROUP = {"T": "T", "OT": "T", "LT": "T", "RT": "T", "G": "G", "OG": "G", "LG": "G", "RG": "G", "C": "C", "OL": "OL"}


def load_ol_snaps(years, ids):
    """Offensive linemen by game from the nflverse snap counts.
    Returns (snaps {(season, week, gsis): {team, pos, snaps, pct}}, names {gsis: name}, positions seen)."""
    out, names, seen = {}, {}, Counter()
    if not ids:
        return out, names, seen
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
            pos = (r.get("position") or "").strip().upper()
            seen[pos] += 1
            if pos not in OL_POS:
                continue
            gid, wk = ids.get(r.get("pfr_player_id") or ""), to_float(r.get("week"))
            sn, pct = to_float(r.get("offense_snaps")), to_float(r.get("offense_pct"))
            team = norm_team(r.get("team") or "")
            if not gid or wk is None or not sn or not team:
                continue
            out[(y, int(wk), gid)] = {"team": team, "pos": GROUP.get(pos, "OL"), "snaps": sn, "pct": (pct / 100.0 if pct is not None and pct > 1.5 else pct)}
            names.setdefault(gid, r.get("player") or gid)
            n += 1
        print("  %d: offensive line snap counts loaded (%d player-games)" % (y, n))
    return out, names, seen


def load_part_ol(y, ol_ids):
    """Participation by (game_id, play_id): (offensive linemen on the field, pressured or None, time to throw, defenders in the box).
    {} if the file is missing."""
    try:
        text = download(PART_URLS, y)
    except Exception as e:
        print("  %d: participation file not available (%s)" % (y, e))
        return {}
    out, seen, pr, bx = {}, 0, 0, 0
    for row in csv.DictReader(io.StringIO(text)):
        seen += 1
        if seen == 1:
            lack = [c for c in ("offense_players", "was_pressure", "time_to_throw", "defenders_in_box") if c not in row]
            if lack:
                print("  %d: participation file lacks column(s): %s" % (y, ", ".join(lack)))
        gid, pid = row.get("nflverse_game_id") or row.get("old_game_id"), to_float(row.get("play_id"))
        if not gid or pid is None:
            continue
        on = tuple(p for p in (row.get("offense_players") or "").split(";") if p in ol_ids)
        press = truthy(row.get("was_pressure")) if (row.get("was_pressure") or "") != "" else None
        tt, box = to_float(row.get("time_to_throw")), to_float(row.get("defenders_in_box"))
        pr += press is not None
        bx += box is not None
        out[(gid, int(pid))] = (on, press, tt, box)
    print("  %d: participation file read (%d plays; pressure on %d, defenders in the box on %d)" % (y, seen, pr, bx))
    return out

"""Extra play-by-play and snap-count data for Model F (tracking only). Rebuilt each run from free nflverse data.

Writes:
  data/ctx_extra_team.csv    per team-game: fourth-down decisions, passing when trailing or leading by 7+, red-zone and
                             goal-to-go play calling, shotgun use, passing depth, EPA and success rate (and what the
                             defense allowed), no-huddle use, early-down passing, and the team's red-zone touches
  data/ctx_extra_player.csv  per player-game: targets, air yards, deep targets, catches, yards after the catch,
                             and for quarterbacks attempts, air yards, sacks and scrambles;
                             also EPA, completion rate above expected and yards after the catch beyond expected
  data/ctx_extra_ol.csv      per team-game: every offensive lineman who played and his snap share

If a source cannot be loaded the matching file is simply left out and Model F carries on without it."""
import csv
import io
import os
import sys
from collections import Counter, defaultdict

from fetch_context import PBP_URLS, SNAP_URL, download, flt, read_csv_text, write_csv
from fetch_splits import YEARS_BACK, current_season, norm_team, to_float
from fetch_props import norm_name

OUT_TEAM = "data/ctx_extra_team.csv"
OUT_PLAYER = "data/ctx_extra_player.csv"
OUT_OL = "data/ctx_extra_ol.csv"
OL_POS = {"T", "G", "C", "OT", "OG", "OL", "LT", "RT", "LG", "RG"}
TEAM_COLS = ["team", "season", "week", "plays", "go_opp", "go_n", "trail_n", "trail_pass", "lead_n", "lead_pass",
             "rz_n", "rz_pass", "gtg_n", "gtg_rush", "sg", "att", "air", "rz_tgt", "rz_car", "gl_car",
             "epa_p", "epa_pn", "epa_r", "epa_rn", "succ", "succ_n", "nohud", "ed_n", "ed_pass", "dpass", "pl_n", "out_r", "rl_n",
             "d_epa_p", "d_epa_pn", "d_epa_r", "d_epa_rn"]
PLAYER_COLS = ["gsis_id", "season", "week", "tg", "air", "deep", "rec", "yac", "att", "pair", "pdeep", "sk", "scr",
               "t_epa", "cpoe", "cpoe_n", "xyac", "xyac_n", "car", "r_epa", "pepa"]


def sd_abs_ok(row):
    sd = to_float(row.get("score_differential"))
    q = to_float(row.get("qtr"))
    return sd is not None and abs(sd) <= 7 and q is not None and q <= 3


def process_pbp(text, team_week, player_week):
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("season_type") not in (None, "", "REG") or row.get("play_deleted") == "1":
            continue
        pos = norm_team(row.get("posteam") or "")
        season, week = row.get("season"), row.get("week")
        if not pos or not week or row.get("two_point_attempt") == "1":
            continue
        is_pass, is_rush = row.get("pass") == "1", row.get("rush") == "1"
        down, yl, togo = to_float(row.get("down")), to_float(row.get("yardline_100")), to_float(row.get("ydstogo"))
        ptype = (row.get("play_type") or "").strip().lower()
        t = team_week[(season, week, pos)]
        if down == 4.0 and togo is not None and togo <= 3 and yl is not None and 5 <= yl <= 60 \
                and ptype in ("pass", "run", "punt", "field_goal"):
            t["go_opp"] += 1
            if ptype in ("pass", "run"):
                t["go_n"] += 1
        if not (is_pass or is_rush):
            continue
        t["plays"] += 1
        epa = to_float(row.get("epa"))
        deft = norm_team(row.get("defteam") or "")
        dt = team_week[(season, week, deft)] if deft else Counter()
        if epa is not None:
            if is_pass:
                t["epa_p"] += epa
                t["epa_pn"] += 1
                dt["d_epa_p"] += epa
                dt["d_epa_pn"] += 1
            else:
                t["epa_r"] += epa
                t["epa_rn"] += 1
                dt["d_epa_r"] += epa
                dt["d_epa_rn"] += 1
        su = row.get("success")
        if su in ("0", "1", "0.0", "1.0"):
            t["succ_n"] += 1
            t["succ"] += 1 if su in ("1", "1.0") else 0
        if row.get("no_huddle") == "1":
            t["nohud"] += 1
        if down in (1.0, 2.0) and sd_abs_ok(row):
            t["ed_n"] += 1
            t["ed_pass"] += 1 if is_pass else 0
        if is_pass and row.get("pass_length") in ("short", "deep"):
            t["pl_n"] += 1
            t["dpass"] += 1 if row.get("pass_length") == "deep" else 0
        if is_rush and row.get("run_location") in ("left", "middle", "right"):
            t["rl_n"] += 1
            t["out_r"] += 0 if row.get("run_location") == "middle" else 1
        sd = to_float(row.get("score_differential"))
        if sd is not None:
            if sd <= -7:
                t["trail_n"] += 1
                t["trail_pass"] += 1 if is_pass else 0
            elif sd >= 7:
                t["lead_n"] += 1
                t["lead_pass"] += 1 if is_pass else 0
        if yl is not None and yl <= 20:
            t["rz_n"] += 1
            t["rz_pass"] += 1 if is_pass else 0
        if yl is not None and yl <= 5:
            t["gtg_n"] += 1
            t["gtg_rush"] += 1 if is_rush else 0
        if row.get("shotgun") == "1":
            t["sg"] += 1
        air = to_float(row.get("air_yards"))
        if is_rush:
            rid = row.get("rusher_player_id")
            if rid:
                player_week[(rid, season, week)]["car"] += 1
                if epa is not None:
                    player_week[(rid, season, week)]["r_epa"] += epa
                if yl is not None and yl <= 10:
                    t["rz_car"] += 1
                if yl is not None and yl <= 5:
                    t["gl_car"] += 1
                if row.get("qb_scramble") == "1":
                    player_week[(rid, season, week)]["scr"] += 1
            continue
        passer, recv = row.get("passer_player_id"), row.get("receiver_player_id")
        if row.get("sack") == "1":
            if passer:
                player_week[(passer, season, week)]["sk"] += 1
                if epa is not None:
                    player_week[(passer, season, week)]["pepa"] += epa
            continue
        t["att"] += 1
        cp = to_float(row.get("cpoe"))
        if passer and cp is not None:
            player_week[(passer, season, week)]["cpoe"] += cp
            player_week[(passer, season, week)]["cpoe_n"] += 1
        if air is not None:
            t["air"] += air
        if yl is not None and yl <= 20 and recv:
            t["rz_tgt"] += 1
        if passer:
            p = player_week[(passer, season, week)]
            p["att"] += 1
            if epa is not None:
                p["pepa"] += epa
            if air is not None:
                p["pair"] += air
                p["pdeep"] += 1 if air >= 20 else 0
        if recv:
            r = player_week[(recv, season, week)]
            r["tg"] += 1
            if air is not None:
                r["air"] += air
                r["deep"] += 1 if air >= 20 else 0
            if epa is not None:
                r["t_epa"] += epa
            if row.get("complete_pass") == "1":
                r["rec"] += 1
                r["yac"] += flt(row.get("yards_after_catch"))
                xy = to_float(row.get("xyac_mean_yardage"))
                if xy is not None:
                    r["xyac"] += xy
                    r["xyac_n"] += 1


def main():
    this = current_season()
    seasons = list(range(this - YEARS_BACK, this + 1))
    team_week = defaultdict(Counter)
    player_week = defaultdict(Counter)
    for y in seasons:
        try:
            text = download(PBP_URLS, y)
        except Exception as e:
            print(f"  {y}: play-by-play not available ({e})")
            continue
        process_pbp(text, team_week, player_week)
        print(f"  {y}: play-by-play processed")
    if team_week:
        write_csv(OUT_TEAM, [dict({"team": t, "season": s, "week": w}, **{k: c[k] for k in TEAM_COLS[3:]})
                             for (s, w, t), c in team_week.items()], TEAM_COLS)
    if player_week:
        write_csv(OUT_PLAYER, [dict({"gsis_id": p, "season": s, "week": w}, **{k: c[k] for k in PLAYER_COLS[3:]})
                               for (p, s, w), c in player_week.items()], PLAYER_COLS)
    ol_rows = []
    for y in seasons:
        try:
            snaps = read_csv_text(download([SNAP_URL], y))
        except Exception as e:
            print(f"  {y}: snap counts not available ({e})")
            continue
        for r in snaps:
            if r.get("game_type") not in (None, "", "REG") or (r.get("position") or "") not in OL_POS:
                continue
            pct = to_float(r.get("offense_pct"))
            if pct is None or pct <= 0 or not r.get("week"):
                continue
            if pct > 1.5:
                pct = pct / 100.0
            ol_rows.append({"team": norm_team(r.get("team") or ""), "season": y, "week": int(float(r["week"])),
                            "player": norm_name(r.get("player")), "snap_pct": round(pct, 3)})
    if ol_rows:
        write_csv(OUT_OL, ol_rows, ["team", "season", "week", "player", "snap_pct"])
    if not (team_week or player_week or ol_rows):
        print("No extra data could be built.")


if __name__ == "__main__":
    main()

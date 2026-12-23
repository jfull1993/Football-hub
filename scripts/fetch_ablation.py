"""One-group-at-a-time test for Model F. Not part of the normal weekly run.

Starts from Model B+ and adds a single group of inputs at a time, then scores each version with the same walk-forward
backtest the other models use, so you can see which groups earn their place and which only add noise.

Writes data/ablation_summary.csv (one row per stat and version) and prints a table of
"score minus Model B+ score" (negative = the group helped, positive = it hurt)."""
import csv
import os
import sys
import time

import fetch_model_b as fb

OUT = "data/ablation_summary.csv"
GROUPS = {
    "role (Model E inputs)": None,
    "team tendencies": ["f_go4", "f_trail_pass", "f_lead_pass", "f_state_pass", "f_rz_pass", "f_gtg_rush", "f_sg", "f_t_adot"],
    "player quality": ["f_p_adot", "f_p_deep", "f_p_yac", "f_qb_sack", "f_qb_scr"],
    "red zone share": ["f_rz_share", "f_gl_share"],
    "defense by position": ["f_dp_ypt", "f_dp_vol", "f_dp_ypc"],
    "offensive line": ["f_ol_miss", "f_ol_cont", "f_ol_miss_pass", "f_ol_miss_run"],
    "efficiency and style": ["f_t_epa_p", "f_t_epa_r", "f_t_succ", "f_d_epa_p", "f_d_epa_r", "f_t_nohud", "f_ed_pass",
                             "f_t_deep", "f_t_outrun", "f_p_epa", "f_p_cpoe", "f_p_xyac"],
    "schedule": ["f_prime", "f_thu", "f_mon", "f_sat", "f_div", "f_late"],
}


def version_columns():
    plus = list(range(fb.NPLUS))
    role = list(range(fb.E_START, fb.E_START + fb.rlx.NROLE))
    new = {n: fb.F_START + i for i, n in enumerate(fb.ffx.FNEW)}
    out = {"Model B+ (starting point)": plus}
    for name, feats in GROUPS.items():
        out["B+ plus " + name] = plus + (role if feats is None else [new[f] for f in feats])
    out["Model F (everything)"] = fb.F_COLS
    return out


def main():
    this_season = fb.current_season()
    fb.TEST_START = (this_season - 2, 1)
    games = fb.load_games()
    stats = {}
    for season in range(this_season - fb.YEARS_BACK, this_season + 1):
        r = fb.load_stats(season)
        if r:
            stats[season] = r
    if not stats:
        print("No player stats could be loaded.")
        sys.exit(1)
    stints = fb.load_stints() if os.path.exists("data/coordinators.csv") else []
    logs, info = fb.build_logs(games, stats, stints)
    c = fb.build_context(logs, info, games)
    if not c.ctx_ok or not os.path.exists(fb.ffx.T_FILE):
        print("The context files or data/ctx_extra_team.csv are missing; run the main workflow first.")
        sys.exit(1)
    rows = fb.dataset(c)
    versions = version_columns()
    keys = sorted({r["key"] for s in fb.STATS for r in rows[s]})
    test_keys = [k for k in keys if k >= fb.TEST_START]
    blocks = [test_keys[i:i + fb.BLOCK_WEEKS] for i in range(0, len(test_keys), fb.BLOCK_WEEKS)]
    sq = {(s, v): [0.0, 0] for s in fb.STATS for v in versions}
    t0 = time.time()
    for b, blk in enumerate(blocks):
        first, bset = blk[0], set(blk)
        print(f"  block {b + 1}/{len(blocks)} starting {first[0]} week {first[1]}")
        for stat in fb.STATS:
            train = [r for r in rows[stat] if r["key"] < first]
            test = [r for r in rows[stat] if r["key"] in bset]
            if len(train) < fb.MIN_TRAIN or not test:
                continue
            for name, cols in versions.items():
                m = fb.ModelB(stat, train, cols=cols)
                mus = m.mean([r["x"] for r in test])
                acc = sq[(stat, name)]
                for r, mu in zip(test, mus):
                    if stat == "anytime_td":
                        p, h = float(mu), r["y"]
                    else:
                        nl = fb.naive_line(r["f"])
                        p, h = m.p_over(float(mu), nl), (1.0 if r["y"] > nl else 0.0)
                    acc[0] += (p - h) ** 2
                    acc[1] += 1
    print(f"Test took {round((time.time() - t0) / 60, 1)} minutes.")
    out = []
    for stat in fb.STATS + ["ALL"]:
        base = None
        for name in versions:
            if stat == "ALL":
                tot = sum(sq[(s, name)][0] for s in fb.STATS)
                n = sum(sq[(s, name)][1] for s in fb.STATS)
            else:
                tot, n = sq[(stat, name)]
            if not n:
                continue
            brier = tot / n
            if base is None:
                base = brier
            out.append({"stat": stat, "version": name, "n": n, "brier": round(brier, 4),
                        "vs_bplus": round(brier - base, 4)})
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["stat", "version", "n", "brier", "vs_bplus"])
        w.writeheader()
        w.writerows(out)
    print("\nScore minus Model B+ (negative = helped, positive = hurt):")
    names = list(versions)
    short = ["B+", "role", "team", "player", "redzone", "def_pos", "off_line", "efficiency", "schedule", "F_all"]
    print(f"{'stat':12s} " + " ".join(f"{n:>10s}" for n in short))
    for stat in fb.STATS + ["ALL"]:
        cells = {r["version"]: r for r in out if r["stat"] == stat}
        print(f"{stat:12s} " + " ".join(f"{cells[n]['vs_bplus']:+10.4f}" if n in cells else f"{'':>10s}" for n in names))
    print("\nFull list saved to " + OUT)


if __name__ == "__main__":
    main()

/* Defensive back settings and glossary: cornerbacks and safeties, graded as two groups. Loaded after grades_data_lb.js (it reuses FM, IR and RM from grades_data_rb.js); adds CB and S to POS. */
const DBG = {
  gp: wt => ["Parts of the grade", "Coverage yards per snap (" + wt.cov + "% of the grade), yards allowed per target (" + wt.ypt + "%), catch rate allowed (" + wt.catch + "%), ball skills (" + wt.ball + "%), tackling (" + wt.tkl + "%), run stops (" + wt.stop + "%), coverage penalties (" + wt.pen + "%)" + (wt.rush ? " and pass rush (" + wt.rush + "%)" : "") + ". All use the 0-100 scale. A player is only compared with the other " + wt.who + " in the same season. If a game has no data for one part, that weight is spread over the rest."],
  scale: ["The 0-100 scale", "Each stat is turned into how many standard deviations above or below the average player of the same group it is, within that season. For stats where fewer is better, such as yards allowed, the direction is flipped. The stats are blended with the weights shown, then <b>60 is average, 72 is one standard deviation better (roughly the top 1 in 6), 84 is two (roughly the top 1 in 40)</b>. Grades are kept between 20 and 99."],
  cov: w => ["Yards allowed per coverage snap (" + w + "%)", "Every yard completed against him, divided by his estimated coverage snaps, from Pro Football Reference. It rewards both being avoided and covering well. Fewer is better. It repeated modestly for corners (about +0.20) and weakly for safeties (about +0.15), partly because how often a defender is thrown at depends on who he covers and the scheme, which we cannot see."],
  ypt: w => ["Yards allowed per target (" + w + "%)", "Yards allowed on the throws that came his way. Fewer is better. Targets are few, and in our check this showed almost no link to later results (about +0.06 for corners), so it counts for little."],
  catch: w => ["Catch rate allowed (" + w + "%)", "Completions allowed divided by targets. Lower is better. It repeated a little for corners (about +0.16) and hardly at all for safeties (about +0.09)."],
  ball: w => ["Ball skills (" + w + "%)", "Interceptions plus passes defended, divided by the passes thrown his way. Higher is better. A pass defended counts only where the play-by-play credits him with it. It repeated weakly in our check (about +0.12 for corners, +0.19 for safeties)."],
  tkl: w => ["Tackling (" + w + "%)", "Tackles credited to him divided by tackle chances, where a chance is a tackle plus a missed tackle (missed tackles come from Pro Football Reference). Higher is better. It showed no link to later results in our check, so it carries only a small weight."],
  stop: w => ["Run stops (" + w + "%)", "A run stop is a run play that gained one yard or less where he was credited with the tackle or an assist, including tackles for loss, per estimated run snap. For corners this mostly shows how often he plays near the line. For safeties it is the biggest part of the grade. It was the most repeatable stat for both groups in our check (about +0.37 for corners and +0.39 for safeties). It cannot see run fits or gap responsibility."],
  pen: w => ["Coverage penalties (" + w + "%)", "Defensive pass interference and defensive holding called against him, per estimated coverage snap. Fewer is better. They are rare, so this part is small."],
  rush: w => ["Pass rush (" + w + "%)", "Pressures per estimated pass snap on the field, from Pro Football Reference. Safeties who blitz get credit here. It mostly reflects how often he is sent, which is a role."],
  est: ["Estimated pass and coverage snaps", "Free data does not say how many snaps a player covered. We take his defensive snaps in a game and multiply by the share of that game's plays that were dropbacks to get pass snaps, then subtract his blitzes to get coverage snaps. A full-sample season is about 300 defensive snaps, and a game about 30. This is the main place we differ from PFF, which charts every snap."],
  small: ["Small sample", "A season under about 300 defensive snaps, or a game under about 30, is marked small sample and hidden by default."],
  week: ["Through a week / last four games / one week only", "Through a week combines every game up to that week using the average of the game grades, weighted by defensive snaps. Last four games uses only the four most recent games up to that week, a measure of current form. These views sit a little closer to 60 than full-season grades. One week only is just that game, and single games swing a lot."],
  ctx: ["Context stats (not in the grade)", "Targets per coverage snap (how often quarterbacks throw at him, fewer is better), yards after the catch allowed per catch (lower is better), pressures per pass snap and average yards gained on the runs he tackled (lower is better)."],
  who: ["Who counts as a cornerback or a safety", "Players listed as CB are cornerbacks, including slot corners we cannot tell apart. Players listed as S, FS or SS are safeties. From 2025 the source often lists defensive backs as just DB or S, so those players are sorted by the label they had in other seasons, then by the players file. Hybrids will sometimes be in the wrong group."],
  missing: ["What PFF has that we do not", "PFF grades every snap from -2 to +2 and charts who each defensive back covered, whether it was man or zone, where he lined up (outside, slot or deep), whether the receiver was open but not targeted, and how he fit against the run. We cannot see alignment, assignments or run fits, so our grade is built from results. Coverage is the weakest part for that reason. In our check the overall grade predicted later coverage results only weakly for both groups (about +0.05 to +0.11), and for safeties it mostly acts as a run-support grade."],
  src: ["Where the data comes from", "Tackles, tackles for loss, run plays, passes defended and penalties: nflverse play-by-play. Snaps and positions: nflverse snap counts. Targets, completions, yards allowed, yards after the catch, interceptions, blitzes, pressures and missed tackles: Pro Football Reference through nflverse."]
};

const DB_METRICS = [
  RM("cov_ys", "g_cov", "Yards allowed per coverage snap (fewer is better)", "Yds/cov. snap", "n2", { w: "cov_snaps", gw: "cov_snaps", low: true, sortLabel: "Fewest yards allowed per coverage snap" }),
  RM("cov_ypt", "g_ypt", "Yards allowed per target (fewer is better)", "Yds/target", "n1", { w: "tgt", gw: "tgt", low: true, sortLabel: "Fewest yards allowed per target" }),
  RM("catch", "g_catch", "Catch rate allowed (lower is better)", "Catch rate", "pct", { w: "tgt", gw: "tgt", low: true, sortLabel: "Lowest catch rate allowed" }),
  RM("ball", "g_ball", "Interceptions and passes defended per target", "Ball skills", "pct", { w: "tgt", gw: "tgt" }),
  RM("tackle_q", "g_tkl", "Tackles not missed", "Tackling", "pct", { w: "tk_att", gw: "tk_att" }),
  RM("run_stop", "g_stop", "Run stops per run snap", "Run stops", "pct", { w: "run_snaps", gw: "run_snaps" }),
  RM("pen", "g_pen", "Coverage penalties per coverage snap (fewer is better)", "Penalties", "pct", { w: "cov_snaps", gw: "cov_snaps", low: true, sortLabel: "Fewest coverage penalties" })
];
const DB_RUSH = RM("rush", "g_rush", "Pressures per pass snap", "Pass rush", "pct", { w: "pr_p", gw: "pr_p" });
const DB_INFO = [
  IR("tgt_rate", "Targets per coverage snap (fewer is better)", "Targets/cov. snap", "pct", "cov_snaps", 1, "Fewest targets per coverage snap (context)"),
  IR("yac_rec", "Yards after the catch allowed per catch (lower is better)", "YAC/catch", "n1", "cmp", 1, "Fewest yards after the catch per catch (context)"),
  IR("run_yds", "Average yards gained on runs he tackled (lower is better)", "Yds on his tackles", "n1", "rtk", 1, "Fewest yards on runs he tackled (context)")
];
const DB_RUSH_INFO = IR("rush", "Pressures per pass snap", "Pressures/pass snap", "pct", "pr_p", 0, "Highest pressure rate (context)");
const dbr0 = v => (v === null || v === undefined ? "-" : String(Math.round(v)));
const DB_GAME_COLS = [
  ["Opponent", g => "vs " + esc(g.opp)], ["Snaps", g => dbr0(g.def_snaps)], ["Tackles", g => dbr0(g.tkl)], ["Run stops", g => dbr0(g.stop)],
  ["Missed tackles", g => dbr0(g.mt)], ["Targets", g => dbr0(g.tgt)], ["Catches allowed", g => dbr0(g.cmp)], ["Yards allowed", g => dbr0(g.cyd)],
  ["Ints", g => dbr0(g.ints)], ["Passes defended", g => dbr0(g.pd)], ["Penalties", g => dbr0(g.pen)]
];
const DB_AGG = ["def_snaps", "pr_snaps", "run_snaps", "cov_snaps", "stop", "tfl", "tkl", "mt", "tk_att", "ff", "pd", "ints", "tgt", "cmp", "cyd", "yac", "blz", "prs", "pen", "ryds", "rtk"];
const DB_COMMON = {
  volume: "def_snaps", volumeLabel: "defensive snaps", minGame: 30, minSeason: 300, lastNeed: 120, wdef: "def_snaps", tie: "cov_ys", gradeW: "def_snaps",
  noBlend: true, pron: "his", extra: [], movesWhy: "",
  agg: DB_AGG, gameCols: DB_GAME_COLS, info: DB_INFO,
  how: "Each defensive back is measured on the yards and catches he allows in coverage, how often he gets a hand on the ball, how reliably he tackles, whether he stops runs, and how often he is flagged in coverage, compared with other players of his group that season. These grades describe results. They cannot see assignments, whether a covered receiver was open, alignment or run fits, and pass and coverage snaps are estimated."
};
POS.CB = Object.assign({}, DB_COMMON, {
  label: "CB", noun: "cornerbacks", single: "Cornerback",
  seasons: "data/grades_cb_seasons.csv", games: "data/grades_cb_games.csv",
  predNote: "The check of whether cornerback grades predict later results has not produced a file yet.",
  metrics: DB_METRICS, info: DB_INFO.slice(0, 2).concat([DB_RUSH_INFO], DB_INFO.slice(2)),
  gloss: [DBG.gp({ cov: 30, ypt: 5, catch: 15, ball: 10, tkl: 5, stop: 30, pen: 5, rush: 0, who: "cornerbacks" }), DBG.cov(30), DBG.ypt(5), DBG.catch(15), DBG.ball(10), DBG.tkl(5), DBG.stop(30), DBG.pen(5), DBG.scale, DBG.est, DBG.who, DBG.small, DBG.week, DBG.ctx, DBG.missing, DBG.src]
});
POS.S = Object.assign({}, DB_COMMON, {
  label: "S", noun: "safeties", single: "Safety",
  seasons: "data/grades_s_seasons.csv", games: "data/grades_s_games.csv",
  predNote: "The check of whether safety grades predict later results has not produced a file yet.",
  metrics: DB_METRICS.concat([DB_RUSH]),
  gloss: [DBG.gp({ cov: 20, ypt: 5, catch: 5, ball: 15, tkl: 5, stop: 35, pen: 5, rush: 10, who: "safeties" }), DBG.cov(20), DBG.ypt(5), DBG.catch(5), DBG.ball(15), DBG.tkl(5), DBG.stop(35), DBG.pen(5), DBG.rush(10), DBG.scale, DBG.est, DBG.who, DBG.small, DBG.week, DBG.ctx, DBG.missing, DBG.src]
});

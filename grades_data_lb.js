/* Linebacker settings and glossary: one group, graded on run defense, coverage, ball skills, tackling and pass rush. Loaded after grades_data_dl.js (it reuses FM, IR and RM from grades_data_rb.js); adds LB to POS. */
const LBG = {
  gp: ["Five parts, one grade", "Run stops (40% of the grade), coverage (30%, mostly yards allowed per coverage snap), ball skills (5%), tackling (5%) and pass rush (20%). All use the 0-100 scale. A player is only compared with the other linebackers in the same season. If a game has no data for one part, that weight is spread over the rest."],
  scale: ["The 0-100 scale", "Each stat is turned into how many standard deviations above or below the average linebacker it is, within that season. For stats where fewer is better, such as yards allowed, the direction is flipped. The stats are blended with the weights shown, then <b>60 is average, 72 is one standard deviation better (roughly the top 1 in 6), 84 is two (roughly the top 1 in 40)</b>. Grades are kept between 20 and 99."],
  stop: ["Run stops (40% of the grade)", "A run stop is a run play that gained one yard or less where he was credited with the tackle or an assist, including tackles for loss. The rate is stops per estimated run snap. It cannot see gap discipline or whether he held his spot while a teammate made the play, so treat it as a rough read. It is the most repeatable part of a linebacker grade in our check (about +0.29), so it carries the most weight."],
  cov: ["Coverage (30% of the grade)", "Two parts, from Pro Football Reference. Yards allowed per coverage snap (25%) counts every yard completed against him, divided by his estimated coverage snaps, so it rewards both being avoided and covering well. Yards allowed per target (5%) looks only at the throws that came his way, and in our check it showed no link to later results, so it counts for little. Fewer is better for both. Yards per coverage snap repeats (about +0.34), but mostly because it reflects how often he is thrown at, which depends on who he covers and the call, which we cannot see."],
  ball: ["Ball skills (5%)", "Interceptions plus passes defended per estimated coverage snap. Higher is better. Interceptions are rare and this part repeated weakly in our check (about +0.13), so it counts for little."],
  tkl: ["Tackling (5%)", "Tackles credited to him divided by tackle chances, where a chance is a tackle plus a missed tackle (missed tackles come from Pro Football Reference). Higher is better. It showed no link to later results in our check, so it carries only a small weight."],
  rush: ["Pass rush (20%)", "Pressures (hurries, knockdowns and sacks, from Pro Football Reference) per estimated pass snap on the field. This repeated very well in our check (about +0.72), but mostly because it shows who gets sent on blitzes, which is a role, so treat a high number as a blitzer rather than a better player. Outside linebackers who rush a lot are graded as edge rushers instead."],
  est: ["Estimated pass and coverage snaps", "Free data does not say how many snaps a player covered or rushed. We take his defensive snaps in a game and multiply by the share of that game's plays that were dropbacks to get pass snaps, then subtract his blitzes to get coverage snaps. A full-sample season is about 200 defensive snaps, and a game about 20. This is the main place we differ from PFF, which charts every snap."],
  small: ["Small sample", "A season under about 200 defensive snaps, or a game under about 20, is marked small sample and hidden by default."],
  week: ["Through a week / last four games / one week only", "Through a week combines every game up to that week using the average of the game grades, weighted by defensive snaps. Last four games uses only the four most recent games up to that week, a measure of current form. These views sit a little closer to 60 than full-season grades. One week only is just that game, and single games swing a lot."],
  ctx: ["Context stats (not in the grade)", "Targets per coverage snap (how often quarterbacks throw at him, fewer is better), completion rate allowed (lower is better) and average yards gained on the runs he tackled (lower means he meets the runner sooner, but it also depends on where the run went)."],
  who: ["Who counts as a linebacker", "Players listed as LB, ILB, MLB or OLB in the snap counts. Outside linebackers with 8 or more pressures in a season are graded as edge rushers instead. We do not split inside from outside linebackers. A few hybrids will be in the wrong group."],
  missing: ["What PFF has that we do not", "PFF grades every snap from -2 to +2 and charts who each linebacker covered, whether the coverage was man or zone, whether a covered receiver was open but not targeted, and whether he held his gap against the run. We cannot see alignment, assignments or gap responsibility, so our grade is built from results. Coverage is the weakest part for that reason. In our check the overall linebacker grade predicted later results only weakly (about +0.12 to +0.17), the least of any position, because linebacker results depend a lot on role and scheme."],
  src: ["Where the data comes from", "Tackles, tackles for loss, run plays and passes defended: nflverse play-by-play. Snaps and positions: nflverse snap counts. Targets, yards allowed, interceptions, blitzes, pressures and missed tackles: Pro Football Reference through nflverse."]
};

const LB_METRICS = [
  RM("run_stop", "g_stop", "Run stops per run snap", "Run stops", "pct", { w: "run_snaps", gw: "run_snaps" }),
  RM("cov_ys", "g_cov", "Yards allowed per coverage snap (fewer is better)", "Yds/cov. snap", "n2", { w: "cov_snaps", gw: "cov_snaps", low: true, sortLabel: "Fewest yards allowed per coverage snap" }),
  RM("cov_ypt", "g_ypt", "Yards allowed per target (fewer is better)", "Yds/target", "n1", { w: "tgt", gw: "tgt", low: true, sortLabel: "Fewest yards allowed per target" }),
  RM("ball", "g_ball", "Interceptions and passes defended per coverage snap", "Ball skills", "pct", { w: "cov_snaps", gw: "cov_snaps" }),
  RM("tackle_q", "g_tkl", "Tackles not missed", "Tackling", "pct", { w: "tk_att", gw: "tk_att" }),
  RM("rush", "g_rush", "Pressures per pass snap", "Pass rush", "pct", { w: "pr_p", gw: "pr_p" })
];
const LB_INFO = [
  IR("tgt_rate", "Targets per coverage snap (fewer is better)", "Targets/cov. snap", "pct", "cov_snaps", 1, "Fewest targets per coverage snap (context)"),
  IR("comp_pct", "Completion rate allowed (lower is better)", "Comp. allowed", "pct", "tgt", 1, "Lowest completion rate allowed (context)"),
  IR("run_yds", "Average yards gained on runs he tackled (lower is better)", "Yds on his tackles", "n1", "rtk", 1, "Fewest yards on runs he tackled (context)")
];
const lbr0 = v => (v === null || v === undefined ? "-" : String(Math.round(v)));
const LB_GAME_COLS = [
  ["Opponent", g => "vs " + esc(g.opp)], ["Snaps", g => lbr0(g.def_snaps)], ["Tackles", g => lbr0(g.tkl)], ["Run stops", g => lbr0(g.stop)],
  ["Missed tackles", g => lbr0(g.mt)], ["Targets", g => lbr0(g.tgt)], ["Yards allowed", g => lbr0(g.cyd)], ["Ints", g => lbr0(g.ints)],
  ["Passes defended", g => lbr0(g.pd)], ["Pressures", g => lbr0(g.prs)]
];
const LB_AGG = ["def_snaps", "pr_snaps", "run_snaps", "cov_snaps", "stop", "tfl", "tkl", "mt", "tk_att", "ff", "pd", "ints", "tgt", "cmp", "cyd", "yac", "blz", "prs", "ryds", "rtk"];
POS.LB = {
  label: "LB", noun: "linebackers", single: "Linebacker",
  seasons: "data/grades_lb_seasons.csv", games: "data/grades_lb_games.csv",
  volume: "def_snaps", volumeLabel: "defensive snaps", minGame: 20, minSeason: 200, lastNeed: 80, wdef: "def_snaps", tie: "run_stop", gradeW: "def_snaps",
  noBlend: true, pron: "his", extra: [], movesWhy: "", predNote: "The check of whether linebacker grades predict later results has not produced a file yet.",
  agg: LB_AGG, gameCols: LB_GAME_COLS, metrics: LB_METRICS, info: LB_INFO,
  how: "Each linebacker is measured on how often he stops runs, how many yards he allows in coverage, how often he gets a hand on the ball, how reliably he tackles and how often he pressures the passer, compared with other linebackers that season. These grades describe results. They cannot see assignments, whether a covered receiver was open, gap responsibility or scheme, and pass and coverage snaps are estimated.",
  gloss: [LBG.gp, LBG.stop, LBG.cov, LBG.ball, LBG.tkl, LBG.rush, LBG.scale, LBG.est, LBG.who, LBG.small, LBG.week, LBG.ctx, LBG.missing, LBG.src]
};

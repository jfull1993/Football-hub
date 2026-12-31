/* Defensive line settings and glossary: edge rushers and interior linemen, graded as two groups. Loaded after grades_data_k.js (it reuses FM, IR and RM from grades_data_rb.js); adds EDGE and DI to POS. */
const DLG = {
  gp: wt => ["Five parts, one grade", "Pressure rate (" + wt.press + "% of the grade), sack rate (" + wt.sack + "%), run stops (" + wt.stop + "%), tackling (" + wt.tkl + "%) and quarterback hits (" + wt.hit + "%). All use the 0-100 scale. A player is only compared with the other " + wt.who + " in the same season. If a game has no data for one part, that weight is spread over the rest."],
  scale: ["The 0-100 scale", "Each stat is turned into how many standard deviations above or below the average player of the same group it is, within that season. The stats are blended with the weights shown, then <b>60 is average, 72 is one standard deviation better (roughly the top 1 in 6), 84 is two (roughly the top 1 in 40)</b>. Grades are kept between 20 and 99."],
  press: w => ["Pressure rate (" + w + "% of the grade)", "A pressure is a hurry, a knockdown or a sack, as counted by Pro Football Reference. The rate is his pressures divided by his estimated pass-rush snaps. It is adjusted for how often the offensive lines he faced give up pressure: pressures against a line that rarely allows them count for more, pressures against a leaky line count for less. In our check, pressure rate repeated well for edge rushers (about +0.30) but poorly for interior linemen (about +0.13), so it is weighted less than you might expect, especially inside."],
  sack: w => ["Sack rate (" + w + "%)", "Sacks per estimated pass-rush snap, adjusted for the opposing lines in the same way. A shared sack counts a half. A single sack is partly luck, but over a season sack rate held up as well as pressure rate for edge rushers and better than it for interior linemen in our check, so it carries real weight."],
  stop: w => ["Run stops (" + w + "%)", "A run stop is a run play that gained one yard or less where he was credited with the tackle or an assist, including tackles for loss. The rate is stops per estimated run snap. It cannot see gap discipline or whether he held his spot while a teammate made the play, so treat it as a rough read. It is the most repeatable run-defense stat we have (about +0.22 to +0.28 in our check), but it is a separate skill from pass rush, so the overall grade predicts it only weakly. Interior linemen eat blockers so others can tackle, so their stop numbers understate them."],
  tkl: w => ["Tackling (" + w + "%)", "Tackles credited to him divided by tackle chances, where a chance is a tackle plus a missed tackle (missed tackles come from Pro Football Reference). Higher is better. It showed no link to later results in our check, so it carries only a small weight."],
  hit: w => ["Quarterback hits (" + w + "%)", "Hits on the quarterback that were not sacks, per estimated pass-rush snap, adjusted for the opposing lines."],
  est: ["Estimated pass-rush snaps", "Free data does not say how many snaps a player rushed the passer. We take his defensive snaps in a game and multiply by the share of that game's plays that were dropbacks, so a game with a lot of passing gives him more rush snaps. A full-sample season is about 150 estimated pass-rush snaps, and a game about 15. This is the main place we differ from PFF, which charts every snap."],
  small: ["Small sample", "A season under about 150 estimated pass-rush snaps, or a game under about 15, is marked small sample and hidden by default."],
  week: ["Through a week / last four games / one week only", "Through a week combines every game up to that week using the average of the game grades, weighted by estimated pass-rush snaps. Last four games uses only the four most recent games up to that week, a measure of current form. These views sit a little closer to 60 than full-season grades. One week only is just that game, and single games swing a lot."],
  ctx: ["Context stats (not in the grade)", "The raw pressure rate, sack rate and hit rate before adjusting for the opposing lines."],
  who: ["Who counts as edge and who counts as interior", "Edge rushers are listed as DE or edge, plus outside linebackers who rush (at least 8 sacks, hits and pressures in a season). Interior linemen are DT and NT. In 2025 the source stopped splitting many linemen and lists them as just DL, so those players are sorted by their listing in other seasons, then by the players file, then by weight (290 lb or more counts as interior). A few hybrids will be in the wrong group."],
  missing: ["What PFF has that we do not", "PFF grades every snap from -2 to +2, separates pressures a player earned by beating his blocker from clean-up pressures he got because the quarterback had already been flushed, and judges run defense by whether he held his gap. We cannot see alignment, blocking matchups or gap responsibility, so our grade is built from results. Where we match PFF is the part that matters most for a lineman: pressure rate, adjusted for the lines he faced."],
  src: ["Where the data comes from", "Sacks, hits, tackles and tackles for loss: nflverse play-by-play. Snaps and positions: nflverse snap counts. Pressures, hurries, knockdowns and missed tackles: Pro Football Reference through nflverse. Opposing line strength: our own offensive line grades."]
};

const DL_METRICS = [
  RM("adj_press", "g_press", "Pressure rate, adjusted for the lines faced", "Pressure rate", "pct", { w: "pr_snaps", gw: "pr_snaps" }),
  RM("adj_sack", "g_sack", "Sack rate, adjusted for the lines faced", "Sack rate", "pct", { w: "pr_snaps", gw: "pr_snaps" }),
  RM("run_stop", "g_stop", "Run stops per run snap", "Run stops", "pct", { w: "run_snaps", gw: "run_snaps" }),
  RM("tackle_q", "g_tkl", "Tackles not missed", "Tackling", "pct", { w: "tk_att", gw: "tk_att" }),
  RM("adj_hit", "g_hit", "QB hit rate, adjusted for the lines faced", "QB hits", "pct", { w: "pr_snaps", gw: "pr_snaps" })
];
const DL_INFO = [
  IR("press_rate", "Raw pressure rate", "Raw pressures", "pct", "pr_p", 0, "Highest raw pressure rate (context)"),
  IR("sack_rate", "Raw sack rate", "Raw sacks", "pct", "pr_snaps", 0, "Highest raw sack rate (context)"),
  IR("hit_rate", "Raw QB hit rate", "Raw hits", "pct", "pr_snaps", 0, "Highest raw QB hit rate (context)")
];
const r0 = v => (v === null || v === undefined ? "-" : String(Math.round(v)));
const DL_GAME_COLS = [
  ["Opponent", g => "vs " + esc(g.opp)], ["Snaps", g => r0(g.def_snaps)], ["Sacks", g => (g.sk === null || g.sk === undefined ? "-" : String(Math.round(g.sk * 2) / 2))],
  ["QB hits", g => r0(g.ht)], ["Pressures", g => r0(g.prs)], ["Run stops", g => r0(g.stop)], ["Tackles", g => r0(g.tkl)], ["Missed tackles", g => r0(g.mt)]
];
const DL_AGG = ["def_snaps", "pr_snaps", "run_snaps", "sk", "ht", "prs", "tfl", "stop", "tkl", "mt", "tk_att", "ff", "pd"];
const DL_COMMON = {
  volume: "pr_snaps", volumeLabel: "estimated pass-rush snaps", minGame: 15, minSeason: 150, lastNeed: 60, wdef: "pr_snaps", tie: "adj_press", gradeW: "pr_snaps",
  noBlend: true, pron: "his", extra: [], movesWhy: "", predNote: "The check of whether defensive line grades predict later results has not been run yet.",
  agg: DL_AGG, gameCols: DL_GAME_COLS, metrics: DL_METRICS, info: DL_INFO,
  how: "Each player is measured on how often he pressures and sacks the quarterback, how often he stops runs and how reliably he tackles, compared with other players of his group that season. Pass-rush results are adjusted for how often the offensive lines he faced give up pressure. These grades describe results. They cannot see whether a pressure was earned by beating a blocker, gap responsibility or scheme, and pass-rush snaps are estimated."
};
POS.EDGE = Object.assign({}, DL_COMMON, {
  label: "Edge", noun: "edge rushers", single: "Edge rusher",
  seasons: "data/grades_edge_seasons.csv", games: "data/grades_edge_games.csv",
  gloss: [DLG.gp({ press: 30, sack: 25, stop: 30, tkl: 5, hit: 10, who: "edge rushers" }), DLG.press(30), DLG.sack(25), DLG.stop(30), DLG.tkl(5), DLG.hit(10), DLG.scale, DLG.est, DLG.who, DLG.small, DLG.week, DLG.ctx, DLG.missing, DLG.src]
});
POS.DI = Object.assign({}, DL_COMMON, {
  label: "Interior", noun: "interior linemen", single: "Interior lineman",
  seasons: "data/grades_di_seasons.csv", games: "data/grades_di_games.csv",
  gloss: [DLG.gp({ press: 25, sack: 30, stop: 30, tkl: 5, hit: 10, who: "interior linemen" }), DLG.press(25), DLG.sack(30), DLG.stop(30), DLG.tkl(5), DLG.hit(10), DLG.scale, DLG.est, DLG.who, DLG.small, DLG.week, DLG.ctx, DLG.missing, DLG.src]
});

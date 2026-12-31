/* Kicker settings and glossary. Loaded after grades_data_ol.js (it reuses FM, IR and RM from grades_data_rb.js); adds K to POS. */
const KG = {
  gp: ["Four parts, one grade", "Field goals (60% of the grade) and long field goals (25%) say how often he makes kicks compared with how often an average kicker makes the same kicks. Extra points (5%) and kickoffs (10%) round it out. All use the 0-100 scale. If a game has no kicks of one type, that weight is spread over the rest."],
  scale: ["The 0-100 scale", "Each stat is turned into how many standard deviations above or below the average kicker it is, within that season. The stats are blended with the weights shown, then <b>60 is average, 72 is one standard deviation better (roughly the top 1 in 6), 84 is two (roughly the top 1 in 40)</b>. Grades are kept between 20 and 99."],
  fgoe: w => ["Field goals over expected (" + w + "% of the grade)", "Every field goal gets an expected chance of going in. The chance comes from a curve fitted on every field goal in the data (the last five seasons), using the distance, the wind, how cold it was, whether the game was in a dome, and Denver's altitude. His number is how many percentage points above or below that expectation he finished, per attempt. +5.0 means he made 5 more kicks per 100 than an average kicker would have from the same spots in the same weather. Blocked kicks are left out, because he did not miss them."],
  long: w => ["Long field goals over expected (" + w + "%)", "The same measure on kicks of 45 yards or more only. Long kicks are rare, so this is the noisiest part of the grade. It is the best predictor of a kicker's later field goals in our check, so it carries a quarter of the grade, but treat it as a noisy number on a small sample."],
  xp: w => ["Extra points vs the league (" + w + "%)", "His extra point make rate minus the league rate that season, in percentage points. Almost every kicker makes about 94%, so this barely moves the grade. One miss swings it, which is why it has a small weight."],
  ko: w => ["Kickoff value, EPA per kickoff (" + w + "%)", "EPA is expected points added. Every spot on the field, down and distance has an average number of points the team goes on to score, and a kickoff's EPA is how much it moved that number for his team. A deep kick that is not returned far scores better than a short one returned past midfield. The coverage team and the kickoff rules share the credit, so this is the least pure number here. It is compared only with kickers in the same season, because the rules changed in 2024. Kickers who do not kick off have none, and their weight moves to the field goal stats."],
  blk: ["Blocked kicks", "A blocked field goal is not counted for or against him. Block rate is shown as context only, because blocks are mostly the line's problem."],
  small: ["Small sample", "A season under 15 field goal attempts, or a game under 2, is marked small sample and hidden by default. A kicker makes about 2 kicks a game, so single-game grades swing a lot, and those are not ranked."],
  week: ["Through a week / last four games / one week only", "Through a week combines every game up to that week using the average of the game grades, weighted by field goal attempts. Last four games uses only the four most recent games up to that week, a measure of current form. These views sit a little closer to 60 than full-season grades. One week only is just that game, and single games swing a lot."],
  ctx: ["Context stats (not in the grade)", "Plain field goal rate, average attempt distance, share of attempts indoors, touchback rate and average kickoff distance. A kicker who only attempts short kicks has a high plain rate and an average grade, which is why the grade compares him with the expectation instead."],
  missing: ["What PFF has that we do not", "PFF grades each kick on how it was struck, including kicks that missed by a hair or went in off the post, and how far the ball carried past the crossbar. Free data only has made, missed or blocked, so a kick that barely missed counts the same as one that missed badly. We also have no data on snap and hold quality, and no punters in this version. Where we match PFF is the important part: distance, weather and venue are all accounted for."],
  src: ["Where the data comes from", "Field goals, extra points, kickoffs, EPA, wind, temperature and roof: nflverse play-by-play. Names: nflverse players file. Upcoming games and stadium history: nflverse games file."]
};

const K_METRICS = [
  RM("fg_oe", "g_fgoe", "Field goals over expected (percentage points)", "FG over exp.", "s1", { w: "fg_att", gw: "fg_att", barFmt: r => sgn(r.fg_oe) + " pts" }),
  RM("fg_long", "g_long", "Long field goals (45+) over expected (percentage points)", "Long FG over exp.", "s1", { w: "long_att", gw: "long_att", barFmt: r => sgn(r.fg_long) + " pts" }),
  RM("xp_oe", "g_xp", "Extra points vs the league (percentage points)", "XP vs league", "s1", { w: "xp_att", gw: "xp_att", barFmt: r => sgn(r.xp_oe) + " pts" }),
  RM("ko_epa", "g_ko", "Kickoff EPA per kick", "Kickoff EPA", "s2", { w: "ko_n", gw: "ko_n" })
];
const K_INFO = [
  IR("fg_pct", "Field goal rate (plain)", "FG rate", "pct", "fg_att", 0, "Best field goal rate (context)"),
  IR("avg_dist", "Average attempt distance (yards)", "Avg. distance", "n1", "fg_att", 0, "Longest average attempt (context)"),
  IR("blk_rate", "Blocked field goals, share of attempts", "Blocked", "pct", "fg_att", 1, "Fewest blocked kicks (context)"),
  IR("indoor_share", "Share of attempts indoors", "Indoors", "pct", "fg_att", 0, "Most attempts indoors (context)"),
  IR("tb_rate", "Touchback rate on kickoffs", "Touchbacks", "pct", "ko_n", 0, "Highest touchback rate (context)"),
  IR("ko_dist", "Average kickoff distance (yards)", "Kick distance", "n1", "ko_n", 0, "Longest kickoffs (context)")
];
const K_GAME_COLS = [
  ["Opponent", g => "vs " + esc(g.opp)], ["FG", g => g.fg_made + "/" + g.fg_att], ["Long FG", g => g.long_made + "/" + g.long_att],
  ["XP", g => g.xp_made + "/" + g.xp_att], ["Kickoffs", g => g.ko_n + " (" + g.tb + " TB)"],
  ["FG pts over exp.", g => (g.fgpts === null || g.fgpts === undefined ? "-" : sgn(g.fgpts))]
];
POS.K = {
  label: "K", noun: "kickers", single: "Kicker", volume: "fg_att", volumeLabel: "FG attempts", minGame: 2, minSeason: 15, lastNeed: 6, wdef: "fg_att", tie: "fg_oe", gradeW: "fg_att",
  seasons: "data/grades_k_seasons.csv", games: "data/grades_k_games.csv", noBlend: true, pron: "his", extra: [],
  movesWhy: "", predNote: "The prediction check runs with the grades. It has not produced a file yet.",
  agg: ["fg_att", "fg_made", "long_att", "long_made", "xp_att", "xp_made", "ko_n", "tb", "blk", "fgpts"], gameCols: K_GAME_COLS,
  how: "Each field goal is scored against how often a kicker makes a kick from that distance in that weather, so a kicker is not rewarded for easy kicks or punished for a windy day. Extra points and kickoffs are measured against the rest of the league that season. These grades describe results. They cannot see how cleanly a kick was struck, and punters are not graded here.",
  gloss: [KG.gp, KG.fgoe(60), KG.long(25), KG.xp(5), KG.ko(10), KG.blk, KG.scale, KG.small, KG.week, KG.ctx, KG.missing, KG.src],
  metrics: K_METRICS, info: K_INFO
};

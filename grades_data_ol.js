/* Offensive line settings and glossary. Loaded after grades_data_rb.js (it reuses FM, IR and RM from there); adds OLU (team lines) and OLP (individual linemen) to POS. */
const OLG = {
  gp: ["Pass blocking, Run blocking and Grade", "Pass blocking grade measures how well the line protects the quarterback. Run blocking grade measures how well it opens running lanes. Grade is the average of the two. All three use the 0-100 scale. Free data cannot say which lineman gave up a pressure or opened a lane, so these grades are for the five linemen together."],
  scale: ["The 0-100 scale", "Each stat is turned into how many standard deviations above or below the average line it is. The stats are blended with the weights shown, then <b>60 is average, 72 is one standard deviation better (roughly the top 1 in 6), 84 is two (roughly the top 1 in 40)</b>. Grades are kept between 20 and 99. If a source is missing for a game, its weight is spread over the rest."],
  sack: w => ["Opponent-adjusted sack rate (" + w + "% of the pass grade, fewer is better)", "Sacks per dropback, nudged by how many sacks that defense has produced against every other offense that season. It is partly the line and partly the quarterback holding the ball, and <b>about 7% is average</b>. Garbage time (under a 5% or over a 95% chance to win) is left out first, and defenses with few games are pulled toward average."],
  hit: w => ["Opponent-adjusted QB hit rate (" + w + "%, fewer is better)", "Times the quarterback was hit as he threw, not counting sacks, per dropback, nudged the same way. It shows pressure that got home without ending the play."],
  press: w => ["Opponent-adjusted pressure rate (" + w + "%, fewer is better)", "Share of dropbacks that ended in a sack or a pressure charted by the NFL, nudged for the pass rush faced. It comes from the nflverse participation file, which exists for 2022-2025. In a season without it, this weight is spread over the other pass stats, so a 2026 pass grade is a little less complete than an older one."],
  pepa: w => ["Opponent-adjusted EPA per dropback (" + w + "%)", "Points added per dropback, including the plays lost to sacks, nudged for the pass rush faced. It is the least pure line number here, because the quarterback and receivers move it too, so it carries the smallest weight."],
  repa: w => ["Opponent-adjusted EPA per rush (" + w + "% of the run grade)", "EPA is expected points added. Every spot on the field, down and distance has an average number of points the offense goes on to score, and a rush's EPA is how much it moved that number. Each game is nudged by how tough that run defense has been against every other offense."],
  rsucc: w => ["Rushing success rate (" + w + "%)", "Share of rushes with positive EPA, meaning the play left the offense better off than before the snap. It rewards staying on schedule."],
  rexpl: w => ["Explosive runs (" + w + "%)", "Share of rushes gaining 10 or more yards. A line gets part of the credit for these, and the back gets part."],
  rstuff: w => ["Stuffed runs (" + w + "%, fewer is better)", "Share of rushes gaining zero or negative yards. A line that gets stuffed often is losing the offense downs, whatever its average says."],
  credit: ["Who gets the credit (individual linemen only)", "Nobody outside PFF knows which lineman allowed a given pressure. So each lineman gets the grade of his line in the games he played, weighted by how much of each game he was on the field. Linemen who start together get nearly the same number. The next two stats are the only things that separate them."],
  wo: ["With and without him (individual linemen only)", "How the line's pass and run grades changed in games he played at least half the snaps compared with games he played under a fifth of them, in grade points. A positive number means the line was better with him. It needs 4 games with him and 3 without, so most starters show a dash. The gap is shrunk toward zero because three or four games is a small sample. <b>His grade moves up or down by half of the average gap, at most 6 points either way.</b>"],
  oo: ["On and off the field (individual linemen only, context)", "The same comparison play by play, from the participation file, so it covers 2022-2025 only. Pressure on/off is how many fewer pressures, hits and sacks per 100 dropbacks the line allowed with him on the field than with him off. Run on/off is the line's EPA per rush with him on the field minus with him off. Small numbers, and the other four linemen are on the field with him, so treat it as a hint."],
  small: ["Small sample", "A line season under 300 plays, or a game under 30, is marked small sample and hidden by default. A lineman season under 200 snaps, or a game under 20, is too. A few plays swing every number, so those grades are not trusted and are not ranked."],
  week: ["Through a week / last four games / one week only", "Through a week combines every game up to that week using the average of the game grades, weighted by plays or snaps. Last four games uses only the four most recent games up to that week, a measure of current form. These views sit a little closer to 60 than full-season grades, and short stretches swing more. One week only is just that game, and single games swing a lot."],
  sacks: ["Sack and hit rates, plain (context only)", "Sacks and QB hits per dropback with no adjustment. The graded versions above are what the grade uses. Pressure rate (plain) is the same idea for pressures, 2022-2025 only."],
  ttt: ["Time to throw (context only)", "Average seconds from the snap to the throw, where the participation file has it. A quarterback who holds the ball longer takes more sacks whatever his line does, so this helps explain a sack rate. It is not in the grade."],
  style: ["Play action, blitz and pass-rush style (context only)", "Share of dropbacks that began with a run fake, and share that faced a blitz (one or more extra rushers), from FTN charting. They describe the offense's style and the pressure it faced. They are not in the grade."],
  rush: ["Rushing context", "Plain EPA per rush and yards per rush, EPA per rush to the left, up the middle and to the right from the play-by-play labels, and the conversion rate on third and fourth down with 2 yards or less to go. Direction splits are small samples. Share of rushes into eight or more defenders is from the participation file."],
  pen: ["Penalties and continuity (context only)", "Line penalties are false starts, offensive holding and ineligible receiver downfield per 100 plays, from the play-by-play. Per lineman, they are the ones charged to him per 1,000 snaps. Continuity is how many of the line's five most-used linemen were also in the top five the game before. 5 means the same five, and lower means changes. Neither is in the grade."],
  missing: ["What PFF has that we do not", "PFF assigns every pressure, sack and lane to a specific lineman by watching each snap, and grades each blocker on every play. That cannot be rebuilt from free data. We also do not have left and right tackle or guard labels, blown blocks, double teams, or yards before contact. Treat an individual lineman's number as his line's results plus a hint from the with/without and on/off stats, not as PFF's lineman grade."],
  src: ["Where the data comes from", "Plays, EPA, sacks, QB hits, penalties and win probability: nflverse play-by-play. Who played and how many snaps: nflverse snap counts. Pressure, time to throw, who was on the field and defenders in the box: nflverse participation (2022-2025 only). Play action and blitzers: FTN charting via nflverse."]
};

const OL_PASS = [
  RM("adj_sack", "g_sack", "Opponent-adjusted sack rate (fewer is better)", "Adj. sacks", "pct", { w: "skn", gw: "dropbacks", low: true, sortLabel: "Lowest adjusted sack rate" }),
  RM("adj_hit", "g_hit", "Opponent-adjusted QB hit rate (fewer is better)", "Adj. hits", "pct", { w: "htn", gw: "dropbacks", low: true, sortLabel: "Lowest adjusted QB hit rate" }),
  RM("adj_press", "g_press", "Opponent-adjusted pressure rate (fewer is better)", "Adj. pressure", "pct", { w: "prn", gw: "prn", low: true, sortLabel: "Lowest adjusted pressure rate" }),
  RM("adj_epa_db", "g_pepa", "Opponent-adjusted EPA per dropback", "Adj. EPA/dropback", "s2", { w: "pen", gw: "dropbacks" })
];
const OL_RUN = [
  RM("adj_epa_r", "g_repa", "Opponent-adjusted EPA per rush", "Adj. EPA/rush", "s2", { w: "ren", gw: "rushes" }),
  RM("succ_r", "g_rsucc", "Rushing success rate", "Success", "pct", { w: "rushes", gw: "rushes" }),
  RM("expl_r", "g_rexpl", "Explosive runs (10+ yards)", "Explosive", "pct", { w: "rushes", gw: "rushes" }),
  RM("stuff_r", "g_rstuff", "Stuffed runs (fewer is better)", "Stuffed", "pct", { w: "rushes", gw: "rushes", low: true, sortLabel: "Fewest stuffed runs" })
];
/* Same metrics for the individual-lineman page, weighted by the dropbacks and rushes he was on the field for. */
const olOn = (arr, wp, wr) => arr.map(m => Object.assign({}, m, { w: (arr === OL_PASS ? wp : wr), gw: (arr === OL_PASS ? wp : wr) }));
const OL_CTX = (d, r, p) => [
  IR("sack_rate", "Sack rate (plain)", "Sack rate", "pct", d, 1, "Lowest sack rate (context)"),
  IR("hit_rate", "QB hit rate (plain, not counting sacks)", "Hit rate", "pct", d, 1, "Lowest QB hit rate (context)"),
  IR("press_raw", "Pressure rate (plain, 2022-2025)", "Pressure", "pct", p, 1, "Lowest pressure rate (context)"),
  IR("epa_db", "EPA per dropback (plain)", "EPA/dropback", "s2", d),
  IR("ttt", "Time to throw", "Time to throw", "n2", "tt_n", 0, "Longest time to throw (context)"),
  IR("pa_rate", "Play-action rate", "Play action", "pct", "pa_n", 0, "Most play action (context)"),
  IR("blitz_rate", "Blitz rate faced", "Blitzed", "pct", "nb_n", 0, "Most blitzed (context)"),
  IR("epa_r", "EPA per rush (plain)", "EPA/rush", "s2", r),
  IR("ypc", "Yards per rush", "Yds/rush", "n2", r, 0, "Most yards per rush (context)"),
  IR("epa_left", "EPA per rush to the left", "EPA left", "s2", "rl_n"),
  IR("epa_mid", "EPA per rush up the middle", "EPA middle", "s2", "rm_n"),
  IR("epa_right", "EPA per rush to the right", "EPA right", "s2", "rr_n"),
  IR("power", "Conversion rate on third and fourth and 2 or less (runs)", "Short-yardage", "pct", "pw_n", 0, "Best short-yardage conversion rate (context)"),
  IR("box8_rate", "Share of rushes into 8+ defenders", "Stacked box", "pct", "bx_n", 1, "Fewest rushes into stacked boxes (context)"),
  IR("pen_100", "Line penalties per 100 plays", "Penalties", "n2", "plays", 1, "Fewest line penalties (context)"),
  IR("cont", "Continuity (starters kept from the last game, out of 5)", "Continuity", "n1", "cont_n", 0, "Most continuity (context)")
];
const OL_PLAYER_CTX = [
  { k: "share", w: "snaps", label: "Share of his team's offensive snaps", short: "Snap share", fmt: r => pct(r.share), low: false, sortLabel: "Highest snap share (context)" },
  { k: "starts", w: "snaps", label: "Games with 50%+ of the snaps", short: "Starts", fmt: r => String(Math.round(r.starts)), low: false, sortLabel: "Most starts (context)" },
  { k: "avail", w: "snaps", label: "Share of team games played", short: "Availability", fmt: r => pct(r.avail), low: false, sortLabel: "Most available (context)" },
  { k: "wo_pass", w: "snaps", label: "Pass grade, with him minus without him", short: "With/without pass", fmt: r => sgn(r.wo_pass) + " pts", low: false, sortLabel: "Best with/without gap, pass (context)" },
  { k: "wo_run", w: "snaps", label: "Run grade, with him minus without him", short: "With/without run", fmt: r => sgn(r.wo_run) + " pts", low: false, sortLabel: "Best with/without gap, run (context)" },
  { k: "oo_press", w: "snaps", label: "Fewer pressures per 100 dropbacks with him on the field (2022-2025)", short: "On/off pressure", fmt: r => sgn(r.oo_press), low: false, sortLabel: "Best on/off pressure gap (context)" },
  { k: "oo_run", w: "snaps", label: "EPA per rush, on the field minus off (2022-2025)", short: "On/off run", fmt: r => sgn2(r.oo_run), low: false, sortLabel: "Best on/off run gap (context)" },
  { k: "pen_1k", w: "snaps", label: "Penalties charged to him per 1,000 snaps", short: "Penalties/1k", fmt: r => r.pen_1k.toFixed(1), low: true, sortLabel: "Fewest penalties per snap (context)" }
];
const OLUX = [["Pass blocking", "pass_grade", "dropbacks"], ["Run blocking", "run_grade", "rushes"]];
const OLPX = [["Pass blocking", "pass_grade", "pass_n"], ["Run blocking", "run_grade", "run_n"]];
const OLUG = [["Opponent", g => "vs " + esc(g.opp)], ["Dropbacks", g => g.dropbacks], ["Rushes", g => g.rushes], ["Sacks", g => g.sacks], ["QB hits", g => g.hits], ["Rush yds", g => g.rush_yards], ["Penalties", g => g.pnl]];
const OLPG = [["Opponent", g => "vs " + esc(g.opp)], ["Share of snaps", g => (g.share === null || g.share === undefined ? "-" : pct(g.share, 0))], ["Line sacks", g => g.sacks], ["Line QB hits", g => g.hits], ["Line rush yds", g => g.rush_yards], ["Penalties on him", g => g.pnl_p]];
const OLWHY = "Lines that protect against strong pass rushes or run well against strong run defenses rise; lines whose numbers came against weak defenses fall.";
const OLHOW = "Every dropback and every rush is measured against all lines that season. Pass stats make the Pass blocking grade, run stats make the Run blocking grade, and Grade is the average of the two. Free data cannot say which lineman gave up a pressure, so these grades describe the line as a unit. They cannot separate the line from the quarterback, the backs, the scheme or the pass rush it faced.";
const olGloss = (extra) => [OLG.gp, OLG.sack(30), OLG.hit(25), OLG.press(25), OLG.pepa(20), OLG.repa(40), OLG.rsucc(25), OLG.rexpl(15), OLG.rstuff(20)].concat(extra || []).concat([OLG.scale, OLG.small, OLG.week, OLG.sacks, OLG.ttt, OLG.style, OLG.rush, OLG.pen, OLG.missing, OLG.src]);

POS.OLU = {
  label: "OL units", noun: "offensive lines", single: "Offensive line", volume: "plays", volumeLabel: "Plays", minGame: 30, minSeason: 300, lastNeed: 200, wdef: "plays", tie: "epa_r", gradeW: "plays",
  seasons: "data/grades_olu_seasons.csv", games: "data/grades_olu_games.csv", noBlend: true, movesWhy: OLWHY, pron: "their",
  agg: ["plays", "dropbacks", "rushes", "sacks", "hits", "rush_yards", "pnl"], extra: OLUX, gameCols: OLUG,
  how: OLHOW, gloss: olGloss(), metrics: OL_PASS.concat(OL_RUN), info: OL_CTX("dropbacks", "rushes", "pr_raw_n")
};
POS.OLP = {
  label: "OL players", noun: "offensive linemen", single: "Lineman", volume: "snaps", volumeLabel: "Snaps", minGame: 20, minSeason: 200, lastNeed: 150, wdef: "snaps", tie: "epa_r", gradeW: "snaps",
  seasons: "data/grades_olp_seasons.csv", games: "data/grades_olp_games.csv", noBlend: true, movesWhy: OLWHY, pron: "his",
  predNote: "The prediction check for offensive line is on the OL units tab. It tests which line stats predict the next weeks' sack rate and run game.",
  agg: ["snaps", "pass_n", "run_n", "pnl_p"], extra: OLPX, gameCols: OLPG,
  how: OLHOW + " A lineman's grade is his line's grade in the games he played, adjusted by half of how the line did with and without him, so linemen who start together grade nearly the same.",
  gloss: olGloss([OLG.credit, OLG.wo, OLG.oo]),
  metrics: olOn(OL_PASS, "pass_n", "run_n").concat(olOn(OL_RUN, "pass_n", "run_n")),
  info: OL_PLAYER_CTX.concat(OL_CTX("pass_n", "run_n", "pr_raw_n"))
};

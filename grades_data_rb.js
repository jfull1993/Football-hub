/* Running back settings and glossary. Loaded after grades_data.js; adds the RB and RBP blocks to POS. */
const GR = {
  gp: ["Four scores per back", "Rushing grade (how well he runs the ball), Receiving grade (how well he catches it) and Overall grade (the two blended by how many carries and targets he had) are skill scores. Opportunity is how much of the offense runs through him. It is not skill, but it is what wins lineups, so it sits beside the grades instead of inside them. All four use the 0-100 scale. Grade is the standard version and Grade+ is the Plus version, which adds opponent adjustment, Next Gen yards over expected and contact stats."],
  touch: ["Touch", "A carry or a target. Most totals here count touches so a back who catches a lot is not hidden. Overall grade weights his rushing and receiving by how many carries and targets he had."],
  epac: w => ["EPA per carry (" + w + "% of the rushing grade)", "EPA is expected points added. Every spot on the field, down and distance has an average number of points the offense goes on to score, and a play's EPA is how much it moved that number. Rushing is worth less than passing, so most backs sit slightly below zero. A back who is clearly above zero is helping his offense more than a typical run does."],
  aepac: w => ["Opponent-adjusted EPA per carry (" + w + "%)", "The same EPA per carry, but each game is nudged by how tough that defense has been against every other back that season. Garbage time (under a 5% or over a 95% chance to win) is left out first. Defenses with few games are pulled toward average so early weeks are not over-trusted."],
  succ: w => ["Success rate (" + w + "%)", "The share of carries with positive EPA, meaning the play left the offense better off than before the snap. It rewards staying on schedule and is not thrown off by one long run."],
  expl: w => ["Explosive runs (" + w + "%)", "Share of carries gaining 10 or more yards. It shows who creates big plays, and it is noisy because long runs are rare."],
  stuff: w => ["Stuff rate (" + w + "%, fewer is better)", "Share of carries gaining zero or negative yards. A back who is stuffed often is losing the offense downs, whatever his average says."],
  fum: w => ["Fumbles per touch (" + w + "%, fewer is better)", "Every fumble he made, whether or not the defense recovered it, per carry and catch. Who recovers a fumble is mostly luck, so counting all of them is steadier than only the lost ones."],
  yoe: w => ["Rush yards over expected per carry (" + w + "%)", "From Next Gen Stats: how many yards each carry gained compared with what the tracking data says an average back would get given the blockers, defenders and space. It is the best free read on what the back added beyond his line and the box count."],
  yaco: w => ["Yards after contact per carry (" + w + "%)", "From Pro Football Reference: yards gained after the first defender touched him. It separates the back from the blocking, since yards before contact are mostly the line."],
  bt: w => ["Broken tackles per carry (" + w + "%)", "From Pro Football Reference: carries on which he broke a tackle attempt. It is a hand-charted read on elusiveness and power."],
  repa: w => ["EPA per target (" + w + "% of the receiving grade)", "The same expected points idea, on every pass thrown his way whether or not he caught it. Backs are mostly checkdown targets, so numbers here run lower than for wide receivers."],
  raepa: w => ["Opponent-adjusted EPA per target (" + w + "%)", "EPA per target, nudged by how tough that defense has been against passes to other backs that season. Garbage time is left out first."],
  rsucc: w => ["Receiving success rate (" + w + "%)", "Share of his targets with positive EPA."],
  rcpoe: w => ["Catch rate over expected (" + w + "%)", "The nflverse completion model gives each throw a chance of being caught. This is his actual catch rate minus that expected rate, in percentage points. It gives credit for difficult catches and takes it away for dropping easy ones."],
  ryac: w => ["Yards after catch over expected (" + w + "%)", "Yards he gained after the catch minus what the nflverse model expects for that catch, per catch. A positive number means he makes more of a short throw than the situation usually gives."],
  rexpl: w => ["Explosive catches (" + w + "%)", "Share of his targets that gained 15 or more yards."],
  rdrop: w => ["Drop rate (" + w + "%, fewer is better)", "From Pro Football Reference: share of his targets that were charted as drops."],
  rbt: w => ["Broken tackles per reception (" + w + "%)", "From Pro Football Reference: catches on which he broke a tackle attempt."],
  scale: ["The 0-100 scale", "Each stat is turned into how many standard deviations above or below the average back it is. The stats are blended with the weights shown, then <b>60 is average, 72 is one standard deviation better (roughly the top 1 in 6), 84 is two (roughly the top 1 in 40)</b>. Grades are kept between 20 and 99. If a source is missing for a back, its weight is spread over the rest."],
  small: ["Small sample", "A season under 100 touches, or a game under 8, is marked small sample and hidden by default. Rushing and receiving grades also need a minimum of carries or targets before they show. A few plays swing every number, so those grades are not trusted and are not ranked."],
  week: ["Through a week / last four games / one week only", "Through a week combines every game up to that week using the average of his game grades, weighted by touches. Last four games uses only his four most recent games up to that week, a measure of current form and role. These views sit a little closer to 60 than full-season grades, and short stretches swing more. One week only is just that game's grade."],
  opp: ["Opportunity score (separate from the grades)", "Blends his share of the team's touches (35%), share of offensive snaps (25%), share of red-zone touches (20%), target share (10%) and goal-line carry share (10%). It answers how much work he gets, not how well he does it. A back with a high Rushing grade and a low Opportunity score is efficient but underused; the reverse is a volume back."],
  share: ["Carry, target, touch and snap share (context only)", "His carries, targets and touches as a share of his team's, counted only in games he played, and his share of offensive snaps. Red-zone share counts carries and targets inside the 20, and goal-line share counts carries inside the 5."],
  role: ["Pass-snap and third-down role (context only)", "Share of his team's dropbacks he was on the field for, and share of its third and fourth down plays. Only available for seasons where the nflverse participation file lists who was on the field. Targets per pass snap and EPA per pass snap use the same snaps. Pass snaps include plays where he stayed in to block, so these are close to, but not the same as, routes run."],
  bk: ["Breakaway rate and share (context only)", "Breakaway runs are carries of 15 or more yards. Breakaway rate is the share of carries that were. Breakaway share is how much of his total rushing yardage came from them. A high share means his average leans on a few long runs."],
  elusive: ["Elusiveness (context only)", "Broken tackles per 100 touches (carries and catches), from Pro Football Reference. This is our own version of the idea behind PFF's elusive rating, not their formula, which is proprietary."],
  contact: ["Yards before contact (context only)", "Yards gained before the first defender touched him. It is mostly the line and the blocking scheme, so a high number says the line is doing the work."],
  box: ["Box counts (context only)", "From Next Gen Stats: share of his carries run into eight or more defenders in the box. From the nflverse participation file, where available: his EPA per carry against light boxes (six or fewer) and stacked boxes (eight or more). Backs who keep their efficiency against stacked boxes are doing more than the front gives them."],
  dir: ["Run direction and gap (context only)", "EPA per carry on inside runs (through the guards and middle) and outside runs (tackle and end), and to the left and right, from the play-by-play labels. Each split is a smaller sample than the full season."],
  sit: ["Situations (context only)", "EPA per carry on third and fourth down and inside the opponent's 20-yard line, conversion rate on third or fourth and 3 or less, and touchdown rate on carries inside the 5. Small samples, so look at full seasons."],
  scr: ["Game script (context only)", "Share of his carries taken while his team was leading. Backs on winning teams get more carries and face stacked boxes late. The garbage-time share is how many of his touches came when a team had under a 5% or over a 95% chance to win."],
  wx: ["Dome, outdoor and rough-weather EPA (context only)", "His EPA per carry indoors, outdoors, and outdoors in rough weather (wind of 15 mph or more, or 32 degrees or colder). Rough-weather games are few, so those numbers swing."],
  ff: ["Fantasy points and expected fantasy points (context only)", "Fantasy points per game (PPR), what his touches and field position should have produced (ffverse expected fantasy points), and the gap. Touchdowns over expected is how many more or fewer touchdowns he scored per game than his carries and targets usually give. These gaps tend to shrink over time, which makes them useful for spotting lineup regression."],
  depth: ["Average depth of target and penalties (context only)", "Average distance downfield of the passes thrown to him (low means a checkdown back). Penalties per 100 touches counts the ones charged to him."],
  swing: ["Game-to-game swing (context only)", "The spread of his game grades across the season. A low number means steady. A high number means boom or bust. Season views only."],
  avail: ["Availability (context only)", "Share of his team's games that he played in. Season views only."],
  src: ["Where the data comes from", "Plays, EPA, win probability, weather and expected yards after catch: nflverse play-by-play. Rush yards over expected: NFL Next Gen Stats via nflverse. Yards before and after contact, broken tackles and drops: Pro Football Reference via nflverse. Snap shares: nflverse snap counts. Box counts and who was on the field: nflverse participation. Expected fantasy points: ffverse ffopportunity. Fantasy points: nflverse weekly player stats."]
};

const FM = {
  pct: k => r => pct(r[k]),
  s2: k => r => sgn2(r[k]),
  s1: k => r => sgn(r[k]),
  n1: k => r => r[k].toFixed(1),
  n2: k => r => r[k].toFixed(2),
  yd: k => r => sgn2(r[k]) + " yd",
  n1p: k => r => r[k].toFixed(1) + "%"
};
/* [key, label, short, format, weight column, fewer-is-better, sort label] */
const IR = (k, label, short, f, w, low, sort) => ({ k, w, label, short, fmt: FM[f](k), low: !!low, sortLabel: sort || ("Best " + label.toLowerCase() + " (context)") });
const ctxRows = [
  IR("touch_share", "Share of team touches", "Touch share", "pct", "touches", 0, "Highest share of team touches (context)"),
  IR("car_share", "Share of team carries", "Carry share", "pct", "carries", 0, "Highest share of team carries (context)"),
  IR("tgt_share", "Share of team targets", "Target share", "pct", "targets", 0, "Highest share of team targets (context)"),
  IR("snap_share", "Share of offensive snaps", "Snap share", "pct", "touches", 0, "Highest snap share (context)"),
  IR("rz_share", "Share of red-zone touches", "Red-zone share", "pct", "touches", 0, "Highest red-zone share (context)"),
  IR("gl_share", "Share of goal-line carries", "Goal-line share", "pct", "carries", 0, "Highest goal-line share (context)"),
  IR("ps_rate", "Share of team dropbacks on the field", "Pass-snap rate", "pct", "touches", 0, "Most pass snaps (context)"),
  IR("s3_rate", "Share of third and fourth down plays on the field", "3rd-down rate", "pct", "touches", 0, "Most third-down snaps (context)"),
  IR("tgt_ps", "Targets per pass snap on the field", "Targets/pass snap", "pct", "touches", 0, "Most targets per pass snap (context)"),
  IR("epa_ps", "Receiving EPA per pass snap on the field", "EPA/pass snap", "s2", "touches"),
  IR("ypc", "Yards per carry", "Yds/carry", "n1", "carries", 0, "Most yards per carry (context)"),
  IR("bk_rate", "Breakaway rate (carries of 15+ yards)", "Breakaway", "pct", "carries", 0, "Highest breakaway rate (context)"),
  IR("bk_share", "Share of rushing yards from breakaway runs", "Breakaway yards", "pct", "rush_yards", 0, "Highest share of yards from breakaways (context)"),
  IR("elusive_100", "Broken tackles per 100 touches", "Broken tkl/100", "n1", "touches", 0, "Most broken tackles (context)"),
  IR("ybc_car", "Yards before contact per carry", "Yds before contact", "n2", "carries", 0, "Most yards before contact (context)"),
  IR("stack_rate", "Carries into 8+ defenders", "Stacked box", "n1p", "carries", 0, "Most carries into stacked boxes (context)"),
  IR("tlos", "Time to the line", "Time to line", "n2", "carries", 0, "Longest time to the line (context)"),
  IR("epa_lt", "EPA against light boxes (6 or fewer)", "EPA light box", "s2", "lt_n"),
  IR("epa_st", "EPA against stacked boxes (8+)", "EPA stacked box", "s2", "st_n"),
  IR("epa_in", "EPA on inside runs", "EPA inside", "s2", "in_n"),
  IR("epa_ous", "EPA on outside runs", "EPA outside", "s2", "ous_n"),
  IR("inside_rate", "Share of runs inside", "Inside runs", "pct", "carries", 0, "Most inside runs (context)"),
  IR("epa_left", "EPA running left", "EPA left", "s2", "lf_n"),
  IR("epa_right", "EPA running right", "EPA right", "s2", "rt_n"),
  IR("d3_epa", "EPA per carry on third and fourth down", "3rd/4th EPA", "s2", "d3_n"),
  IR("sy_rate", "Conversion rate on third or fourth and 3 or less", "Short-yardage", "pct", "sy_n", 0, "Best short-yardage conversion rate (context)"),
  IR("gl_conv", "Touchdown rate on carries inside the 5", "Goal-line TD rate", "pct", "gl_n", 0, "Best goal-line touchdown rate (context)"),
  IR("rz_epa_c", "Red-zone EPA per carry", "Red-zone EPA", "s2", "rzc_n"),
  IR("lead_rate", "Share of carries while leading", "Leading", "pct", "carries", 0, "Most carries while leading (context)"),
  IR("epa_dome", "EPA per carry indoors", "EPA indoors", "s2", "dome_n"),
  IR("epa_outd", "EPA per carry outdoors", "EPA outdoors", "s2", "outd_n"),
  IR("epa_wx", "EPA per carry in rough weather", "EPA rough wx", "s2", "wx_n"),
  IR("gt_rate", "Garbage-time share of touches", "Garbage time", "pct", "touches", 1, "Least garbage time (context)"),
  IR("adot", "Average depth of target", "Target depth", "n1", "targets", 0, "Deepest targets (context)"),
  IR("fp_g", "Fantasy points per game (PPR)", "Fantasy pts/g", "n1", "touches", 0, "Most fantasy points per game (context)"),
  IR("fpx_g", "Expected fantasy points per game", "Expected pts/g", "n1", "touches", 0, "Most expected fantasy points (context)"),
  IR("fpoe", "Fantasy points over expected, per game", "Pts over exp.", "s1", "touches", 0, "Most fantasy points over expected (context)"),
  IR("td_oe", "Touchdowns over expected, per game", "TDs over exp.", "s2", "touches", 0, "Most touchdowns over expected (context)"),
  IR("pen_100", "Penalties per 100 touches", "Penalties", "n2", "touches", 1, "Fewest penalties (context)"),
  IR("grade_sd", "Game-to-game swing (grade spread)", "Swing", "n1", "touches", 1, "Steadiest game to game (context)"),
  IR("avail", "Share of team games played", "Availability", "pct", "touches", 0, "Most available (context)")
];

const RBX = [["Rushing", "rush_grade", "carries"], ["Receiving", "rec_grade", "targets"], ["Opportunity", "opp_grade", "touches"]];
const RBG = [
  ["Opponent", g => "vs " + esc(g.opp)], ["Carries", g => g.carries], ["Rush yds", g => g.rush_yards],
  ["Catches/targets", g => g.receptions + "/" + g.targets], ["Rec yds", g => g.rec_yards],
  ["TD", g => g.rush_tds + g.rec_tds], ["PPR pts", g => (g.fp === null || g.fp === undefined ? "-" : g.fp.toFixed(1))]
];
const RBCOMMON = {
  noun: "running backs", single: "Back", volume: "touches", volumeLabel: "Touches", minGame: 8, minSeason: 100, lastNeed: 25, wdef: "touches", tie: "epa_c", gradeW: "touches",
  agg: ["touches", "carries", "rush_yards", "rush_tds", "targets", "receptions", "rec_yards", "rec_tds", "fumbles", "fp"], extra: RBX, noBlend: true, gameCols: RBG,
  movesWhy: "Backs who break tackles, gain yards over expected or face tougher run and pass defenses can rise; those whose numbers came against weak defenses or behind a great line can fall."
};
const RM = (k, g, label, short, f, o) => Object.assign({ k, g, label, short, fmt: FM[f](k), low: false }, o || {});
POS.RB = Object.assign({}, RBCOMMON, {
  label: "RB", plus: "RBP", seasons: "data/grades_rb_seasons.csv", games: "data/grades_rb_games.csv",
  how: "Every carry and every target is measured against all running backs that season. Rushing stats make the Rushing grade, receiving stats make the Receiving grade, and the Overall grade blends the two by how many carries and targets he had. These grades describe results. They cannot separate the back from his line, quarterback and the box counts he faced. Opportunity is scored separately.",
  gloss: [GR.gp, GR.touch, GR.epac(45), GR.succ(25), GR.expl(15), GR.stuff(10), GR.fum(5), GR.repa(40), GR.rsucc(20), GR.rcpoe(15), GR.ryac(15), GR.rexpl(10), GR.opp, GR.scale, GR.small, GR.week, GR.src],
  metrics: [
    RM("epa_c", "g_epa", "EPA per carry", "EPA/carry", "s2", { w: "carries", gw: "carries" }),
    RM("succ_c", "g_succ", "Rushing success rate", "Success", "pct", { w: "carries", gw: "carries" }),
    RM("expl_c", "g_expl", "Explosive runs (10+ yards)", "Explosive", "pct", { w: "carries", gw: "carries" }),
    RM("stuff_c", "g_stuff", "Stuff rate (fewer is better)", "Stuffed", "pct", { w: "carries", gw: "carries", low: true, sortLabel: "Fewest stuffed runs" }),
    RM("fum_t", "g_fum", "Fumbles per touch (fewer is better)", "Fumbles", "pct", { w: "touches", gw: "touches", low: true, sortLabel: "Fewest fumbles" }),
    RM("epa_t", "g_repa", "EPA per target", "EPA/target", "s2", { w: "targets", gw: "targets" }),
    RM("succ_t", "g_rsucc", "Receiving success rate", "Rec. success", "pct", { w: "targets", gw: "targets" }),
    RM("cpoe_r", "g_rcpoe", "Catch rate over expected", "Catch over exp.", "s1", { w: "targets", gw: "targets", barFmt: r => sgn(r.cpoe_r) + " pts" }),
    RM("yacoe", "g_ryac", "Yards after catch over expected", "YAC over exp.", "yd", { w: "receptions", gw: "receptions" }),
    RM("expl_t", "g_rexpl", "Explosive catches (15+ yards)", "Explosive catches", "pct", { w: "targets", gw: "targets" })],
  info: []
});
POS.RBP = Object.assign({}, RBCOMMON, {
  family: "RB", label: "RB", seasons: "data/grades_rbp_seasons.csv", games: "data/grades_rbp_games.csv",
  how: "The Plus grade starts from the standard grade and adds opponent adjustment, Next Gen rush yards over expected, yards after contact, broken tackles and drops. Everything else is shown as context only. The quarterback study found extra stats did not predict better than plain EPA, so Plus stays lean. These grades still describe results, not the back in isolation.",
  gloss: [GR.gp, GR.touch, GR.aepac(25), GR.succ(15), GR.yoe(20), GR.yaco(10), GR.bt(5), GR.expl(10), GR.stuff(10), GR.fum(5), GR.raepa(35), GR.rsucc(15), GR.rcpoe(15), GR.ryac(15), GR.rdrop(5), GR.rexpl(10), GR.rbt(5),
    GR.opp, GR.scale, GR.small, GR.week, GR.share, GR.role, GR.bk, GR.elusive, GR.contact, GR.box, GR.dir, GR.sit, GR.scr, GR.wx, GR.ff, GR.depth, GR.swing, GR.avail, GR.src],
  metrics: [
    RM("adj_epa_c", "g_aepa", "Opponent-adjusted EPA per carry", "Adj. EPA/carry", "s2", { w: "carries", gw: "carries" }),
    RM("succ_c", "g_succ", "Rushing success rate", "Success", "pct", { w: "carries", gw: "carries" }),
    RM("yoe", "g_yoe", "Rush yards over expected per carry", "Yds over exp.", "yd", { w: "carries", gw: "carries" }),
    RM("yac_car", "g_yaco", "Yards after contact per carry", "Yds after contact", "n2", { w: "carries", gw: "carries" }),
    RM("bt_rate", "g_bt", "Broken tackles per carry", "Broken tackles", "pct", { w: "carries", gw: "carries" }),
    RM("expl_c", "g_expl", "Explosive runs (10+ yards)", "Explosive", "pct", { w: "carries", gw: "carries" }),
    RM("stuff_c", "g_stuff", "Stuff rate (fewer is better)", "Stuffed", "pct", { w: "carries", gw: "carries", low: true, sortLabel: "Fewest stuffed runs" }),
    RM("fum_t", "g_fum", "Fumbles per touch (fewer is better)", "Fumbles", "pct", { w: "touches", gw: "touches", low: true, sortLabel: "Fewest fumbles" }),
    RM("adj_epa_t", "g_raepa", "Opponent-adjusted EPA per target", "Adj. EPA/target", "s2", { w: "targets", gw: "targets" }),
    RM("succ_t", "g_rsucc", "Receiving success rate", "Rec. success", "pct", { w: "targets", gw: "targets" }),
    RM("cpoe_r", "g_rcpoe", "Catch rate over expected", "Catch over exp.", "s1", { w: "targets", gw: "targets", barFmt: r => sgn(r.cpoe_r) + " pts" }),
    RM("yacoe", "g_ryac", "Yards after catch over expected", "YAC over exp.", "yd", { w: "receptions", gw: "receptions" }),
    RM("drop_rate", "g_rdrop", "Drop rate (fewer is better)", "Drops", "pct", { w: "targets", gw: "targets", low: true, sortLabel: "Fewest drops" }),
    RM("expl_t", "g_rexpl", "Explosive catches (15+ yards)", "Explosive catches", "pct", { w: "targets", gw: "targets" }),
    RM("rbt_rate", "g_rbt", "Broken tackles per reception", "Rec. broken tkl", "pct", { w: "receptions", gw: "receptions" })],
  info: ctxRows
});

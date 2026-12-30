/* Tight end settings and glossary. Loaded after grades_data_wr.js (it builds the TE and TEP blocks from the WR ones); adds TE and TEP to POS. */
const teTxt = s => String(s).replace(/wide receivers/g, "tight ends").replace(/Receivers/g, "Tight ends").replace(/receivers/g, "tight ends").replace(/Receiver/g, "Tight end").replace(/receiver/g, "tight end");
const TE_OPP = ["Opportunity score (separate from the grade)", "Blends his share of the team's targets (30%), share of red-zone targets (20%), share of offensive snaps (15%), share of third and fourth down targets (15%), share of its air yards (10%) and share of end-zone targets (10%). Tight ends score more of their fantasy points close to the goal line, so the red-zone and end-zone shares count for more than they do for wide receivers and air yards count for less. It answers how much of the passing game he gets, not how well he uses it."];
const TE_SMALL = ["Small sample", "A season under 40 targets, or a game under 3, is marked small sample and hidden by default. Tight ends get fewer targets than wide receivers, so the bar is lower, but a few plays still swing every number and those grades are not ranked."];
const TE_ROUTES = ["Estimated routes and per-route stats (context only)", "Free data does not say how many routes a player ran, so we estimate it as his snap share times his team's dropbacks in that game. For tight ends this runs high, because a tight end stays in to block on many pass plays and still gets counted as running a route. That makes his per-route numbers (targets, yards, first downs and EPA per route) look lower than PFF's, which use charted routes. Compare tight ends with each other on these, not with wide receivers."];
const TE_NOTES = [
  ["Blocking is not graded", "PFF grades run blocking and pass blocking, and a tight end's blocking is a large part of his value to a real team. Free data has no blocking grades or charted blocks, so these grades cover receiving only. A tight end who blocks well and catches little will grade poorly here."],
  ["Inline, slot and wide alignment (not available)", "PFF splits a tight end's snaps into inline, slot and wide. Free data does not give alignment. The closest stand-in is the share of his targets thrown over the middle of the field, shown in the context stats, which leans toward the seam and slot."]
];
const teGloss = arr => {
  const out = [];
  arr.forEach(g => {
    if (g[0].indexOf("Opportunity score") === 0) out.push(TE_OPP);
    else if (g[0] === "Small sample") out.push(TE_SMALL);
    else if (g[0].indexOf("Estimated routes") === 0) out.push(TE_ROUTES);
    else out.push([teTxt(g[0]), teTxt(g[1])]);
  });
  return out.concat(TE_NOTES);
};
const TECOMMON = { noun: "tight ends", single: "Tight end", minGame: 3, minSeason: 40, lastNeed: 12, movesWhy: teTxt(POS.WR.movesWhy) };
POS.TE = Object.assign({}, POS.WR, TECOMMON, {
  label: "TE", plus: "TEP", seasons: "data/grades_te_seasons.csv", games: "data/grades_te_games.csv",
  how: teTxt(POS.WR.how) + " Blocking is not graded.", gloss: teGloss(POS.WR.gloss)
});
POS.TEP = Object.assign({}, POS.WRP, TECOMMON, {
  family: "TE", label: "TE", seasons: "data/grades_tep_seasons.csv", games: "data/grades_tep_games.csv",
  how: teTxt(POS.WRP.how) + " Blocking is not graded.", gloss: teGloss(POS.WRP.gloss)
});

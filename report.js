/* Weekly report card, part 2: the sections. Loaded after report_core.js. Page address options: report.html (full recap), report.html?ed=preview (shorter game-week preview). */
const ED = new URLSearchParams(location.search).get("ed") === "preview" ? "preview" : "recap";
const TOP_N = 10, BOTTOM_N = 5;
let S = null;       // schedule info
let TEAMS = {};     // team defense rows by file and team
let HIST = [];      // weekly history snapshots (optional)
let POSDATA = {};   // position key -> {P, key, seasons, games, rows}
const note = t => '<div class="note">' + t + "</div>";
const sec = (id, kicker, title, lead, body, cls) => '<section class="page ' + (cls || "") + '" id="' + id + '"><header class="ph"><div class="kick">' + esc(kicker) + "</div><h2>" + title + "</h2>" +
  (lead ? '<p class="lead">' + lead + "</p>" : "") + "</header>" + body + "</section>";
const fv = (m, r) => {
  const v = r[m.k];
  if (v === null || v === undefined || isNaN(v)) return "-";
  try { return m.fmt(r); } catch (e) { return "-"; }
};
const mean = a => { a = a.filter(x => x !== null && x !== undefined && !isNaN(x)); return a.length ? a.reduce((s, x) => s + x, 0) / a.length : null; };

/* ---------- weather (forecast files the Home page uses; read as plain text so Y/N and words stay words) ---------- */
let WXD = {};
const ALIAS = { WAS: "WSH", JAC: "JAX", LA: "LAR", OAK: "LV", SD: "LAC", STL: "LAR" };
const ab = t => ALIAS[t] || t;
async function rawCSV(path) {
  try {
    const res = await fetch(path + "?t=" + Date.now(), { cache: "no-store" });
    if (!res.ok) throw new Error(String(res.status));
    return parseCSV(await res.text());
  } catch (e) { MISSING.push(path); return []; }
}
async function loadWeather() {
  const [ctx, up] = await Promise.all([rawCSV("data/game_context.csv"), rawCSV("data/games_upcoming.csv")]);
  const out = {};
  up.forEach(r => {
    const k = ab(r.away_team) + "|" + ab(r.home_team);
    out[k] = { indoor: (r.weather_note || "").indexOf("indoors") >= 0, temp: num(r.temp_f), wind: num(r.wind_mph), gust: null, precip: num(r.precip_pct), cond: "", note: r.weather_note || "" };
  });
  ctx.forEach(r => {
    const k = ab(r.away) + "|" + ab(r.home);
    const o = out[k] || (out[k] = { indoor: false, temp: null, wind: null, gust: null, precip: null, cond: "", note: "" });
    if (r.indoor === "Y") o.indoor = true;
    ["temp_f", "wind_mph", "gust_mph", "precip_prob"].forEach(c => { const v = num(r[c]); if (v !== null) o[{ temp_f: "temp", wind_mph: "wind", gust_mph: "gust", precip_prob: "precip" }[c]] = v; });
    if (r.conditions) o.cond = r.conditions;
  });
  return out;
}
function weatherText(g) {
  if (g.roof === "dome" || g.roof === "closed") return "Indoors";
  const w = WXD[ab(g.away) + "|" + ab(g.home)];
  if (w && w.indoor) return "Indoors";
  const temp = w && w.temp !== null ? w.temp : (g.temp !== null && g.temp !== undefined ? g.temp : null);
  const wind = w && w.wind !== null ? w.wind : (g.wind !== null && g.wind !== undefined ? g.wind : null);
  const bits = [];
  if (temp !== null) bits.push(Math.round(temp) + " F");
  if (wind !== null) bits.push(Math.round(wind) + " mph wind" + (w && w.gust !== null && w.gust > wind + 4 ? " (gusts " + Math.round(w.gust) + ")" : ""));
  if (w && w.precip !== null && w.precip >= 30) bits.push(Math.round(w.precip) + "% precip");
  if (w && w.cond) bits.push(w.cond);
  if (bits.length) return bits.join(", ");
  return (w && w.note) || (g.roof === "outdoors" ? "Outdoors, forecast not posted yet" : "Forecast not posted yet");
}

/* ---------- team defense ---------- */
function buildTeams(data) {
  const out = {};
  Object.keys(TEAM_FILES).forEach(k => {
    const f = TEAM_FILES[k];
    (data[k] || []).filter(r => r.season === S.season).forEach(r => { (out[r.team] = out[r.team] || {})[k] = r; });
  });
  Object.keys(out).forEach(t => {
    const o = out[t];
    const g = ["pass", "rush", "run"].map(k => (o[k] ? o[k][TEAM_FILES[k].grade] : null));
    o.index = g.every(x => x !== null && x !== undefined) ? mean(g) : null;
    const l = ["pass", "rush", "run"].map(k => (o[k] ? o[k][TEAM_FILES[k].l4] : null));
    o.index_l4 = l.every(x => x !== null && x !== undefined) ? mean(l) : null;
  });
  const ranked = Object.keys(out).filter(t => out[t].index !== null).sort((a, b) => out[b].index - out[a].index);
  ranked.forEach((t, i) => { out[t].rankIdx = i + 1; });
  return out;
}
function histChange(team, unit, grade) {
  const prior = HIST.filter(h => h.season === S.season && h.week < S.week && h.team === team && h.unit === unit);
  if (!prior.length || grade === null || grade === undefined) return null;
  const last = prior.sort((a, b) => b.week - a.week)[0];
  return last.grade === null ? null : grade - last.grade;
}
function teamScorecard() {
  const ts = Object.keys(TEAMS).filter(t => TEAMS[t].index !== null).sort((a, b) => TEAMS[a].rankIdx - TEAMS[b].rankIdx);
  if (!ts.length) return sec("teamdef", "Team defense", "Defense scorecard", "", note("Team defense files are not available yet."));
  const g = (t, k) => (TEAMS[t][k] ? TEAMS[t][k][TEAM_FILES[k].grade] : null);
  const rows = ts.map(t => {
    const o = TEAMS[t];
    return "<tr>" + cell(o.rankIdx, true) + cell("<b>" + esc(t) + "</b>") + cell(pill(o.index), true) + cell(delta(histChange(t, "index", o.index)), true) + cell(delta(o.index_l4 === null ? null : o.index_l4 - o.index), true) +
      cell(pill(g(t, "pass")), true) + cell(pill(g(t, "rush")), true) + cell(pill(g(t, "run")), true) + cell(pill(o.run ? o.run.rec_grade : null), true) +
      cell(pill(g(t, "wr")), true) + cell(pill(g(t, "te")), true) + "</tr>";
  });
  const best = ts[0], worst = ts[ts.length - 1];
  const lead = "<b>" + esc(best) + "</b> has the best overall defense (index " + Math.round(TEAMS[best].index) + "), <b>" + esc(worst) + "</b> the weakest (" + Math.round(TEAMS[worst].index) + "). " +
    "The index is the average of the pass defense, pass rush and run defense grades; 60 is average. The form column compares the last four games with the full season.";
  return sec("teamdef", "Team defense", "Defense scorecard, all 32 teams", lead,
    table(["#", "Team", "Index", "Wk chg", "Form", "Pass D", "Rush", "Run D", "Vs RB catch", "Vs WR", "Vs TE"], rows, [0, 2, 3, 4, 5, 6, 7, 8, 9, 10]) +
    note("Higher is better for every column. Vs RB catch is the backs-in-the-passing-game grade. Wk chg compares with the last saved weekly snapshot and fills in after the first snapshot week."));
}
function unitGradesPage() {
  const units = DEFENSE.map(([pk, key, name]) => ({ key: pk, name, map: POSDATA[pk] && POSDATA[pk].seasons.length ? unitByTeam(POSDATA[pk].seasons.filter(r => r.season === S.season), POSDATA[pk].P) : null }));
  const have = units.filter(u => u.map);
  if (!have.length) return "";
  const ts = Object.keys(TEAMS).sort((a, b) => (TEAMS[a].rankIdx || 99) - (TEAMS[b].rankIdx || 99));
  const teams = ts.length ? ts : Array.from(new Set([].concat.apply([], have.map(u => Object.keys(u.map))))).sort();
  const rows = teams.map(t => {
    const gs = have.map(u => u.map[t]);
    return "<tr>" + cell("<b>" + esc(t) + "</b>") + have.map((u, i) => cell(pill(gs[i]), true)).join("") + cell(pill(mean(gs)), true) + "</tr>";
  });
  return sec("units", "Team defense", "Defensive units by team", "Each team's players at a position, combined into one grade weighted by snaps. This shows where a defense is strong or thin, which the team grades alone cannot.",
    table(["Team"].concat(have.map(u => esc(u.name)), ["Average"]), rows, have.map((u, i) => i + 1).concat([have.length + 1])) +
    note("Built from our player grades (edge, interior, linebacker, cornerback and safety). Teams are listed in defense-index order."));
}
function teamAppendix() {
  const pages = [];
  Object.keys(TEAM_FILES).forEach(k => {
    const f = TEAM_FILES[k];
    const rows = (TEAMS && Object.keys(TEAMS).filter(t => TEAMS[t][k]).sort((a, b) => (TEAMS[b][k][f.grade] || 0) - (TEAMS[a][k][f.grade] || 0)));
    if (!rows.length) return;
    const head = ["Team", "Grade", "Rank", "Last 4"].concat([f.vol[1]], f.cols.map(c => c[1]));
    const body = rows.map(t => {
      const r = TEAMS[t][k];
      return "<tr>" + cell("<b>" + esc(t) + "</b>") + cell(pill(r[f.grade]), true) + cell(fmtv("int", r[f.rank]), true) + cell(pill(r[f.l4]), true) + cell(fmtv("int", r[f.vol[0]]), true) +
        f.cols.map(c => cell(fmtv(c[2], r[c[0]]), true)).join("") + "</tr>";
    });
    pages.push(sec("tapp_" + k, "Appendix: team data", esc(f.title) + ", every stat we hold", "", table(head, body, head.map((h, i) => i).filter(i => i > 0), "dense"), "wide"));
  });
  return pages.join("");
}

/* ---------- players ---------- */
function posColumns(d, all) {
  const P = d.P, rows = d.rows;
  const subs = SUBGRADES.filter(([k]) => rows.some(r => r[k] !== null && r[k] !== undefined && !isNaN(r[k])));
  const mets = all ? P.metrics.concat(P.info || []) : P.metrics;
  const isUnit = P.label === "OL" && !rows.some(r => r.gsis_id);
  return { subs, mets, isUnit };
}
function posTable(d, list, all) {
  const P = d.P, { subs, mets } = posColumns(d, all);
  const head = ["#", "Name", "Team", "Grade", "Wk chg", "Last 4", esc(P.volumeLabel)].concat(subs.map(s => s[1]), mets.map(m => esc(m.short)));
  const body = list.map(r => "<tr>" + cell(r.sample === "full" && r.rank ? r.rank : "-", true) + cell("<b>" + esc(r.name || r.team) + "</b>" + (r.sample === "full" ? "" : ' <span class="muted">small sample</span>')) +
    cell(esc(r.team)) + cell(pill(r.grade), true) + cell(delta(r._chg), true) + cell(pill(r._l4), true) + cell(fmtv("int", r[P.volume]), true) +
    subs.map(s => cell(pill(r[s[0]]), true)).join("") + mets.map(m => cell(esc(fv(m, r)), true)).join("") + "</tr>");
  return table(head, body, head.map((h, i) => i).filter(i => i > 2), all ? "dense" : "");
}
function positionPages(defs, kicker) {
  const out = [];
  defs.forEach(([pk, key, name]) => {
    const d = POSDATA[pk];
    if (!d || !d.seasons.length || !d.rows.length) { out.push(sec("p_" + pk, kicker, esc(name), "", note("No " + esc(name.toLowerCase()) + " grades are available yet."))); return; }
    const full = d.rows.filter(r => r.sample === "full");
    const top = full.slice(0, TOP_N), bottom = full.length > TOP_N + BOTTOM_N ? full.slice(-BOTTOM_N) : [];
    const movers = full.filter(r => r._chg !== null && Math.abs(r._chg) >= 0.5).sort((a, b) => b._chg - a._chg);
    const up = movers.slice(0, 3), dn = movers.slice(-3).reverse().filter(r => r._chg < 0);
    const lead = full.length ? "<b>" + esc(top[0].name || top[0].team) + "</b> leads with a " + Math.round(top[0].grade) + ". " + full.length + " " + esc(name.toLowerCase()) + " have enough " + esc(d.P.volumeLabel.toLowerCase()) + " to be ranked." +
      (up.length ? " Biggest risers this week: " + up.map(r => esc(r.name || r.team) + " (" + sgn(r._chg) + ")").join(", ") + "." : "") +
      (dn.length ? " Biggest fallers: " + dn.map(r => esc(r.name || r.team) + " (" + sgn(r._chg) + ")").join(", ") + "." : "") : "No ranked players yet.";
    let body = "<h3>Top " + top.length + "</h3>" + posTable(d, top, false);
    if (bottom.length) body += "<h3>Bottom " + bottom.length + "</h3>" + posTable(d, bottom, false);
    out.push(sec("p_" + pk, kicker, esc(name), lead, body));
  });
  return out.join("");
}
function positionAppendix(defs) {
  if (ED === "preview") return "";
  return defs.map(([pk, key, name]) => {
    const d = POSDATA[pk];
    if (!d || !d.rows.length) return "";
    const list = d.rows;
    return sec("pa_" + pk, "Appendix: every player", esc(name) + ", all stats", list.length + " rows. Players under the sample minimum are marked and sorted last. Higher is better unless the column says fewer is better.", posTable(d, list, true), "wide");
  }).join("");
}

/* ---------- games ---------- */
function recapPage() {
  if (!S.played.length) return "";
  const gl = S.played.map(g => ({ g, l: gameLine(g) }));
  const avg = mean(gl.map(x => x.l.total)), overs = gl.filter(x => x.l.over === "over").length, unders = gl.filter(x => x.l.over === "under").length;
  const hc = gl.filter(x => x.l.cover === "home").length, ac = gl.filter(x => x.l.cover === "away").length;
  const tiles = [["Games", gl.length], ["Avg total points", avg.toFixed(1)], ["Over / under", overs + " / " + unders], ["Home / away cover", hc + " / " + ac],
    ["Avg margin", mean(gl.map(x => Math.abs(x.l.res))).toFixed(1)]].map(t => '<div class="tile"><div class="v">' + t[1] + '</div><div class="l">' + t[0] + "</div></div>").join("");
  const rows = gl.map(({ g, l }) => "<tr>" + cell(esc(g.away) + " @ <b>" + esc(g.home) + "</b>") + cell(g.away_score + " - " + g.home_score, true) +
    cell(g.spread_line === null ? "-" : esc(g.home) + " " + (g.spread_line > 0 ? "-" : "+") + Math.abs(g.spread_line), true) + cell(g.total_line === null ? "-" : g.total_line, true) +
    cell(l.cover === "home" ? esc(g.home) + " covered" : l.cover === "away" ? esc(g.away) + " covered" : l.cover ? "Push" : "-") + cell(l.over ? l.over[0].toUpperCase() + l.over.slice(1) + " (" + l.total + ")" : "-") + cell(esc(g.referee || "-")) + "</tr>");
  return sec("recap", "Week " + S.week + " recap", "Results against the market", S.weekDone ? "Every game of the week is final." : "Games played so far this week. The rest are in the outlook.",
    '<div class="tiles">' + tiles + "</div>" + table(["Game", "Score", "Closing spread", "Total", "Against the spread", "Over / under", "Referee"], rows, [1, 2, 3]) +
    note("Spread is shown from the home team's side. A game that lands exactly on the number is a push."));
}
function qbOf(team) {
  const d = POSDATA.QBP;
  if (!d || !d.rows.length) return null;
  const c = d.rows.filter(r => r.team === team && r.grade !== null).sort((a, b) => (b[d.P.volume] || 0) - (a[d.P.volume] || 0));
  return c[0] || null;
}
function rbOf(team) {
  const d = POSDATA.RBP;
  if (!d || !d.rows.length) return null;
  const c = d.rows.filter(r => r.team === team && r.grade !== null).sort((a, b) => (b[d.P.volume] || 0) - (a[d.P.volume] || 0));
  return c[0] || null;
}
function outlookPage() {
  if (!S.next.length) return sec("outlook", "Outlook", "Next games", "", note("No upcoming games are on the schedule."));
  const when = g => (g.gameday ? new Date(g.gameday + "T12:00:00").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" }) : "") + (g.gametime ? " " + esc(g.gametime) : "");
  const wx = g => weatherText(g);
  const side = (team, opp) => {
    const q = qbOf(team), r = rbOf(team), o = TEAMS[opp];
    const pe = q && o && o.pass ? q.grade - o.pass[TEAM_FILES.pass.grade] : null;
    const re = r && o && o.run ? r.grade - o.run[TEAM_FILES.run.grade] : null;
    return { q, r, pe, re };
  };
  const rows = S.next.sort((a, b) => (a.gameday || "").localeCompare(b.gameday || "") || (a.gametime || "").localeCompare(b.gametime || "")).map(g => {
    const a = side(g.away, g.home), h = side(g.home, g.away);
    const edgeCell = (x, team) => x.q ? '<div><b>' + esc(team) + "</b> QB " + esc(x.q.name || "") + " " + pill(x.q.grade) + (x.pe === null ? "" : " pass edge " + delta(x.pe)) + "</div>" +
      (x.r ? "<div>RB " + esc(x.r.name || "") + " " + pill(x.r.grade) + (x.re === null ? "" : " run edge " + delta(x.re)) + "</div>" : "") : "<div><b>" + esc(team) + "</b> -</div>";
    return "<tr>" + cell(when(g)) + cell(esc(g.away) + " @ <b>" + esc(g.home) + "</b>") + cell(g.spread_line === null ? "-" : esc(g.home) + " " + (g.spread_line > 0 ? "-" : "+") + Math.abs(g.spread_line), true) +
      cell(g.total_line === null ? "-" : g.total_line, true) + cell(esc(wx(g))) + cell(esc(g.referee || "not assigned yet")) + cell(edgeCell(a, g.away) + edgeCell(h, g.home)) + "</tr>";
  });
  const lead = (S.nextWeek === S.week ? "Games still to play in week " + S.week + ". " : "") + "Edge is the offensive player's grade minus the opposing defense's grade: a positive number means the offense is rated above the defense it faces.";
  return sec("outlook", "Outlook", "Week " + S.nextWeek + " game board", lead,
    table(["When", "Game", "Spread", "Total", "Weather", "Referee", "Offense against this defense"], rows, [2, 3]) +
    note("QB and RB are the players with the most dropbacks or touches for the team this season, so an injured starter can make a line misleading. Referee crews fill in once the NFL assigns them. Weather is the forecast and can change before kickoff."));
}

/* ---------- cover ---------- */
function coverPage() {
  const nowStr = new Date().toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric", timeZone: "America/New_York" });
  const tiles = [];
  const ts = Object.keys(TEAMS).filter(t => TEAMS[t].index !== null).sort((a, b) => TEAMS[a].rankIdx - TEAMS[b].rankIdx);
  if (ts.length) { tiles.push([ts[0] + " " + Math.round(TEAMS[ts[0]].index), "Top defense index"]); tiles.push([ts[ts.length - 1] + " " + Math.round(TEAMS[ts[ts.length - 1]].index), "Lowest defense index"]); }
  [["QBP", "Top quarterback"], ["RBP", "Top running back"], ["WRP", "Top receiver"], ["TEP", "Top tight end"]].forEach(([k, l]) => {
    const d = POSDATA[k], r = d && d.rows.find(x => x.sample === "full");
    if (r) tiles.push([esc(r.name) + " " + Math.round(r.grade), l]);
  });
  const movers = [];
  ["QBP", "RBP", "WRP", "TEP"].forEach(k => { const d = POSDATA[k]; if (d) d.rows.filter(r => r.sample === "full" && r._chg !== null).forEach(r => movers.push({ r, pos: d.P.label })); });
  movers.sort((a, b) => b.r._chg - a.r._chg);
  const mrow = x => "<tr>" + cell("<b>" + esc(x.r.name) + "</b>") + cell(esc(x.pos)) + cell(esc(x.r.team)) + cell(pill(x.r.grade), true) + cell(delta(x.r._chg, 1), true) + "</tr>";
  const risers = movers.slice(0, 5), fallers = movers.slice(-5).reverse().filter(x => x.r._chg < 0);
  const mhead = ["Player", "Pos", "Team", "Grade", "Wk chg"];
  const body = '<div class="tiles">' + tiles.map(t => '<div class="tile"><div class="v">' + t[0] + '</div><div class="l">' + t[1] + "</div></div>").join("") + "</div>" +
    (movers.length ? '<div class="two"><div><h3>Biggest risers</h3>' + table(mhead, risers.map(mrow), [3, 4]) + "</div><div><h3>Biggest fallers</h3>" + (fallers.length ? table(mhead, fallers.map(mrow), [3, 4]) : note("No fallers this week.")) + "</div></div>" : "") +
    '<h3>What is inside</h3><ol class="toc">' + [["Week recap and results against the market", ED === "recap"], ["Game board for the next slate: lines, weather, referee and matchup edges", true],
      ["Defense scorecard for all 32 teams, with defensive units by team", true], ["Defensive players: edge, interior, linebackers, cornerbacks, safeties", ED === "recap"],
      ["Offensive players: quarterbacks, running backs, receivers, tight ends, offensive line, kickers", true], ["Appendix: every stat we hold for every team and player, and how well the grades predict", ED === "recap"]]
      .filter(x => x[1]).map(x => "<li>" + x[0] + "</li>").join("") + "</ol>" + note("Grades use a 0-100 scale: 60 is average, 72 is one standard deviation better and 84 is two. All numbers come from free public data (nflverse play-by-play, snap counts and Pro Football Reference through nflverse) and are results-based: they describe what happened, not what a coach saw.");
  const title = ED === "preview" ? "Game week preview" : "Weekly report card";
  return '<section class="page cover" id="cover"><div class="brand">Football Data Hub</div><h1>' + title + '</h1><div class="sub">' + (S.week ? "Season " + S.season + " &middot; data through week " + S.week : "Season " + S.season) +
    '</div><div class="date">' + esc(nowStr) + "</div>" + body + "</section>";
}

/* ---------- appendix: accuracy and data notes ---------- */
async function accuracyPage() {
  if (ED === "preview") return "";
  const files = [["QB", "qb"], ["RB", "rb"], ["WR", "wr"], ["TE", "te"], ["OL units", "olu"], ["Kickers", "k"], ["Edge", "edge"], ["Interior", "di"], ["Linebackers", "lb"], ["Cornerbacks", "cb"], ["Safeties", "s"]];
  const rows = [];
  for (const [label, key] of files) {
    const d = await tryCSV("data/" + key + "_predict.csv");
    d.filter(r => r.stat === "grade" && r.group === "all" && r.corr !== null).forEach(r => rows.push("<tr>" + cell(esc(label)) + cell(esc(r.target || "Rest of season")) + cell(String(r.n), true) + cell((r.corr >= 0 ? "+" : "") + r.corr.toFixed(2), true) + "</tr>"));
  }
  const acc = await tryCSV("data/matchup_accuracy.csv");
  const arows = acc.map(r => "<tr>" + cell(esc(r.position)) + cell(esc(r.metric)) + cell(esc(r.bucket)) + cell(String(r.n), true) + cell(r.avg_diff === null ? "-" : sgn(r.avg_diff), true) + cell(r.pct_above === null ? "-" : pct(r.pct_above, 0), true) + "</tr>");
  const miss = MISSING.length ? note("Files not found when this report was built: " + MISSING.map(esc).join(", ") + ".") : note("Every data file this report reads was found.");
  return sec("accuracy", "Appendix: reliability", "How much to trust the grades",
    "Each row is the correlation between a player's overall grade early in the season and how he did in the weeks after. About +0.30 is a useful signal, +0.50 is strong, and near zero means the grade says little about the future.",
    (rows.length ? table(["Position", "What it predicts", "Samples", "Correlation"], rows, [2, 3]) : note("The prediction files are not available yet.")) +
    (arows.length ? "<h3>Matchup model accuracy</h3>" + table(["Position", "Measure", "Bucket", "Games", "Avg difference", "Share above"], arows, [3, 4, 5]) : "") + miss);
}

/* ---------- main ---------- */
async function main() {
  const root = $("report");
  try {
    const [games, history] = await Promise.all([tryCSV("data/dash_games.csv"), tryCSV("data/report_history.csv")]);
    HIST = history;
    WXD = await loadWeather();
    if (!games.length) { root.innerHTML = note("The games file (data/dash_games.csv) is not available yet, so the report cannot be built."); return; }
    S = scheduleInfo(games);
    const td = {};
    await Promise.all(Object.keys(TEAM_FILES).map(async k => { td[k] = await tryCSV(TEAM_FILES[k].path); }));
    TEAMS = buildTeams(td);
    const all = OFFENSE.concat(DEFENSE, SPECIAL);
    for (const [pk, key] of all) {
      const std = { QBP: "QB", RBP: "RB", WRP: "WR", TEP: "TE" }[pk] || pk;
      const d = await loadPos(pk, std);
      d.rows = d.seasons.length ? positionRows(d, S.season, S.week) : [];
      POSDATA[pk] = d;
    }
    const parts = [coverPage()];
    if (ED === "recap") parts.push(recapPage());
    parts.push(outlookPage(), teamScorecard(), unitGradesPage());
    if (ED === "recap") parts.push(positionPages(DEFENSE, "Defense players"));
    parts.push(positionPages(OFFENSE, "Offense players"), positionPages(SPECIAL, "Special teams"));
    if (ED === "recap") parts.push(teamAppendix(), positionAppendix(DEFENSE), positionAppendix(OFFENSE), positionAppendix(SPECIAL));
    parts.push(await accuracyPage());
    root.innerHTML = parts.join("");
    document.body.setAttribute("data-ready", "1");
  } catch (e) {
    root.innerHTML = note("The report could not be built: " + esc(String(e && e.message || e)));
    document.body.setAttribute("data-ready", "1");
    console.error(e);
  }
}
main();

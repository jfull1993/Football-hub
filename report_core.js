/* Weekly report card, part 1: helpers, data loading and the numbers every section uses. Loaded after the grades_data_*.js files (it reuses their POS settings).
   Nothing here draws the page; report.js does that. */
const $ = id => document.getElementById(id);
const esc = s => String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = v => (v === "" || v === undefined || v === null ? null : (isNaN(Number(v)) ? null : Number(v)));
function parseCSV(text) {
  const rows = [];
  let row = [], f = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else { q = false; } } else { f += c; }
    } else if (c === '"') { q = true; }
    else if (c === ",") { row.push(f); f = ""; }
    else if (c === "\n") { row.push(f); rows.push(row); row = []; f = ""; }
    else if (c !== "\r") { f += c; }
  }
  if (f !== "" || row.length) { row.push(f); rows.push(row); }
  const head = rows.shift() || [];
  return rows.filter(r => r.length > 1 || r[0]).map(r => Object.fromEntries(head.map((h, i) => [h, r[i] === undefined ? "" : r[i]])));
}
const pct = (v, d) => (v * 100).toFixed(d === undefined ? 1 : d) + "%";
const sgn = v => (v >= 0 ? "+" : "") + v.toFixed(1);
const sgn2 = v => (v >= 0 ? "+" : "") + v.toFixed(2);
const TEXTF = ["gsis_id", "name", "team", "opp", "game_id", "sample", "away", "home", "referee", "gameday", "gametime", "roof", "surface", "stadium", "away_qb", "home_qb",
  "away_coach", "home_coach", "game_type", "pid", "pos", "snapshot", "unit"];
function conv(r) { Object.keys(r).forEach(k => { if (TEXTF.indexOf(k) < 0) r[k] = num(r[k]); }); return r; }

const MISSING = [];
async function tryCSV(path) {
  try {
    const res = await fetch(path + "?t=" + Date.now(), { cache: "no-store" });
    if (!res.ok) throw new Error(String(res.status));
    return parseCSV(await res.text()).map(conv);
  } catch (e) { MISSING.push(path); return []; }
}

/* ---------- display helpers ---------- */
function pill(g) {
  if (g === null || g === undefined || isNaN(g)) return '<span class="muted">-</span>';
  g = Math.round(g);
  const c = g >= 80 ? "g5" : g >= 66 ? "g4" : g >= 54 ? "g3" : g >= 44 ? "g2" : "g1";
  return '<span class="g ' + c + '">' + g + "</span>";
}
function delta(v, digits) {
  if (v === null || v === undefined || isNaN(v)) return '<span class="muted">-</span>';
  const d = digits || 0, r = Number(v.toFixed(d));
  if (r === 0) return '<span class="muted">0</span>';
  return '<span class="' + (r > 0 ? "up" : "dn") + '">' + (r > 0 ? "&#9650; " : "&#9660; ") + Math.abs(r).toFixed(d) + "</span>";
}
const cell = (v, n) => "<td" + (n ? ' class="n"' : "") + ">" + v + "</td>";
function table(head, rows, nums, cls) {
  nums = nums || [];
  return "<table" + (cls ? ' class="' + cls + '"' : "") + "><thead><tr>" + head.map((h, i) => "<th" + (nums.indexOf(i) >= 0 ? ' class="n"' : "") + ">" + h + "</th>").join("") +
    "</tr></thead><tbody>" + rows.join("") + "</tbody></table>";
}
const FMT = {
  pct: v => pct(v), s2: v => sgn2(v), s1: v => sgn(v), n1: v => v.toFixed(1), n2: v => v.toFixed(2), n3: v => v.toFixed(3), int: v => String(Math.round(v)),
  grade: v => String(Math.round(v))
};
const fmtv = (f, v) => (v === null || v === undefined || isNaN(v) ? "-" : FMT[f](v));

/* ---------- team defense columns: [key, label, format]. Every column the four team files hold. ---------- */
const TEAM_FILES = {
  pass: { path: "data/grades_def_seasons.csv", title: "Pass defense", grade: "grade", l4: "grade_l4", rank: "rank", vol: ["dropbacks", "Dropbacks"],
    cols: [["adj_epa_allowed", "Adj. EPA allowed per dropback", "s2"], ["success_allowed", "Success rate allowed", "pct"], ["sack_rate", "Sack rate", "pct"], ["hit_rate", "QB hit rate", "pct"],
      ["cpoe_allowed", "Completion over expected allowed", "s1"], ["expl_allowed", "Explosive pass rate allowed", "pct"], ["int_rate", "Interception rate", "pct"],
      ["epa_allowed", "Raw EPA allowed per dropback", "s2"], ["blitz_rate", "Blitz rate", "pct"], ["prs_rate", "Pressure rate", "pct"], ["man_rate", "Man coverage rate", "pct"],
      ["epa_man", "EPA allowed vs man", "s2"], ["epa_zone", "EPA allowed vs zone", "s2"]] },
  rush: { path: "data/grades_rush_seasons.csv", title: "Pass rush", grade: "rush_grade", l4: "rush_grade_l4", rank: "rank", vol: ["dropbacks", "Dropbacks"],
    cols: [["sacks", "Sacks", "int"], ["hits", "QB hits", "int"], ["adj_sack", "Adj. sack rate", "pct"], ["adj_hit", "Adj. QB hit rate", "pct"], ["adj_press", "Adj. pressure rate", "pct"],
      ["adj_pe", "EPA taken away per dropback", "s2"], ["sack_rate", "Raw sack rate", "pct"], ["hit_rate", "Raw QB hit rate", "pct"], ["press_rate", "Raw pressure rate", "pct"],
      ["blitz_rate", "Blitz rate", "pct"], ["ttt", "Time to throw (sec)", "n2"], ["epa_allowed", "EPA allowed per dropback", "s2"]] },
  run: { path: "data/grades_rundef_seasons.csv", title: "Run defense", grade: "run_grade", l4: "run_grade_l4", rank: "run_rank", vol: ["carries", "Carries"],
    cols: [["adj_epa_c", "Adj. EPA allowed per carry", "s2"], ["succ_c", "Success rate allowed", "pct"], ["stuff_c", "Stuff rate", "pct"], ["expl_c", "Explosive runs allowed", "pct"],
      ["ypc", "Yards per carry allowed", "n2"], ["epa_c", "Raw EPA allowed per carry", "s2"], ["epa_in", "EPA allowed, inside runs", "s2"], ["epa_ous", "EPA allowed, outside runs", "s2"],
      ["epa_lt", "EPA allowed, light boxes", "s2"], ["epa_st", "EPA allowed, stacked boxes", "s2"], ["d3_epa", "EPA allowed, 3rd and 4th down", "s2"],
      ["sy_rate", "Short-yardage conversion allowed", "pct"], ["gl_td_rate", "Goal-line TD rate allowed", "pct"], ["rz_epa_c", "Red zone EPA allowed per carry", "s2"],
      ["rec_grade", "Backs in the passing game grade", "grade"], ["adj_epa_t", "Adj. EPA allowed per RB target", "s2"], ["succ_t", "RB target success allowed", "pct"],
      ["expl_t", "RB explosive catches allowed", "pct"], ["cpoe_t", "RB completion over expected", "n2"], ["yacoe_t", "RB yards after catch over expected", "n2"],
      ["fp_g", "Fantasy points allowed to RBs per game", "n1"], ["rb_tgt_share", "Share of passes to RBs", "pct"], ["rb_grade", "Running back matchup grade", "grade"]] },
  wr: { path: "data/grades_wrdef_seasons.csv", title: "Defense vs wide receivers", grade: "wr_grade", l4: "wr_grade_l4", rank: "rank", vol: ["wr_targets", "WR targets"],
    cols: [["adj_epa_t", "Adj. EPA allowed per target", "s2"], ["succ_t", "Success rate allowed", "pct"], ["expl_t", "Explosive catches allowed", "pct"], ["cpoe_t", "Completion over expected", "n2"],
      ["yacoe_t", "Yards after catch over expected", "n2"], ["epa_t", "Raw EPA allowed per target", "s2"], ["td_rate", "Touchdown rate allowed", "pct"], ["rating", "Passer rating allowed", "n1"],
      ["fp_g", "Fantasy points allowed per game", "n1"], ["wr_tgt_share", "Share of passes to WRs", "pct"], ["deep_rate", "Deep target share", "pct"], ["epa_deep", "EPA allowed, deep", "s2"],
      ["epa_short", "EPA allowed, short", "s2"], ["epa_mid", "EPA allowed, middle", "s2"], ["epa_out", "EPA allowed, outside", "s2"], ["co_rate", "Contested target rate", "pct"],
      ["epa_pa", "EPA allowed, play-action", "s2"], ["man_rate", "Man coverage rate", "pct"], ["epa_man", "EPA allowed vs man", "s2"], ["epa_zone", "EPA allowed vs zone", "s2"],
      ["c1_rate", "Cover 1 rate", "pct"], ["c2_rate", "Cover 2 rate", "pct"], ["c3_rate", "Cover 3 rate", "pct"], ["c4_rate", "Cover 4 rate", "pct"],
      ["epa_c1", "EPA allowed, Cover 1", "s2"], ["epa_c2", "EPA allowed, Cover 2", "s2"], ["epa_c3", "EPA allowed, Cover 3", "s2"], ["epa_c4", "EPA allowed, Cover 4", "s2"],
      ["epa_rt_deep", "EPA allowed, deep routes", "s2"], ["epa_rt_mid", "EPA allowed, middle routes", "s2"], ["epa_rt_quick", "EPA allowed, quick routes", "s2"],
      ["d3_epa", "EPA allowed, 3rd and 4th down", "s2"], ["rz_epa", "Red zone EPA allowed", "s2"], ["press_rate", "Pressure rate", "pct"], ["blz_rate", "Blitz rate", "pct"]] },
  te: { path: "data/grades_tedef_seasons.csv", title: "Defense vs tight ends", grade: "wr_grade", l4: "wr_grade_l4", rank: "rank", vol: ["wr_targets", "TE targets"], cols: null }
};
TEAM_FILES.te.cols = TEAM_FILES.wr.cols;

/* ---------- player positions ---------- */
const OFFENSE = [["QBP", "QB", "Quarterbacks"], ["RBP", "RB", "Running backs"], ["WRP", "WR", "Wide receivers"], ["TEP", "TE", "Tight ends"],
  ["OLU", "OLU", "Offensive line units"], ["OLP", "OLP", "Offensive linemen"]];
const DEFENSE = [["EDGE", "EDGE", "Edge rushers"], ["DI", "DI", "Interior linemen"], ["LB", "LB", "Linebackers"], ["CB", "CB", "Cornerbacks"], ["S", "S", "Safeties"]];
const SPECIAL = [["K", "K", "Kickers"]];
const SUBGRADES = [["rush_grade", "Rushing"], ["rec_grade", "Receiving"], ["opp_grade", "Opportunity"]];
const idOf = r => r.gsis_id || r.team;

async function loadPos(plusKey, stdKey) {
  /* Plus version first when its file has rows, then the standard version. Returns {P, seasons, games, key}. */
  for (const key of [plusKey, stdKey]) {
    const P = POS[key];
    if (!P) continue;
    const seasons = await tryCSV(P.seasons);
    if (seasons.length) {
      const games = await tryCSV(P.games);
      return { P, key, seasons, games };
    }
  }
  return { P: POS[stdKey] || POS[plusKey], key: stdKey, seasons: [], games: [] };
}

/* Weighted mean of a player's game grades through a week, the same way the grades page does it. */
function thruGrades(games, P, season, week, from) {
  const w = P.gradeW || P.volume, out = {};
  games.forEach(g => {
    if (g.season !== season || g.week > week || (from && g.week < from) || g.grade === null || g.grade === undefined) return;
    const x = g[w] || 0;
    if (!x) return;
    const k = idOf(g), o = out[k] || (out[k] = { n: 0, d: 0 });
    o.n += g.grade * x;
    o.d += x;
  });
  const res = {};
  Object.keys(out).forEach(k => { if (out[k].d) res[k] = out[k].n / out[k].d; });
  return res;
}

/* One position's rows for the report season: rank, change since last week, last-four-games grade. */
function positionRows(bundle, season, week) {
  const { P, seasons, games } = bundle;
  const rows = seasons.filter(r => r.season === season);
  const now = thruGrades(games, P, season, week), prev = thruGrades(games, P, season, week - 1), l4 = thruGrades(games, P, season, week, week - 3);
  rows.forEach(r => {
    const k = idOf(r);
    r._chg = now[k] !== undefined && prev[k] !== undefined ? now[k] - prev[k] : null;
    r._l4 = l4[k] !== undefined ? l4[k] : null;
  });
  const vol = P.volume;
  rows.sort((a, b) => (b.sample === "full") - (a.sample === "full") || (a.rank || 9999) - (b.rank || 9999) || (b.grade - a.grade) || ((b[vol] || 0) - (a[vol] || 0)));
  return rows;
}

/* Snap-weighted grade of a defensive unit by team (edge, interior, linebackers, corners, safeties). */
function unitByTeam(rows, P) {
  const o = {};
  rows.forEach(r => {
    const x = r[P.volume] || 0;
    if (!r.team || !x || r.grade === null || r.grade === undefined) return;
    const t = o[r.team] || (o[r.team] = { n: 0, d: 0 });
    t.n += r.grade * x;
    t.d += x;
  });
  const res = {};
  Object.keys(o).forEach(t => { if (o[t].d) res[t] = o[t].n / o[t].d; });
  return res;
}

/* Games, the report week and the next slate. */
function scheduleInfo(games) {
  const reg = games.filter(g => g.game_type === "REG" || !g.game_type);
  const season = Math.max.apply(null, reg.map(g => g.season || 0));
  const cur = reg.filter(g => g.season === season);
  const played = cur.filter(g => g.home_score !== null && g.away_score !== null);
  const upcoming = cur.filter(g => g.home_score === null || g.away_score === null);
  const week = played.length ? Math.max.apply(null, played.map(g => g.week)) : 0;
  const nextWeek = upcoming.length ? Math.min.apply(null, upcoming.map(g => g.week)) : null;
  return { season, week, nextWeek, played: played.filter(g => g.week === week), next: upcoming.filter(g => g.week === nextWeek), all: cur,
    weekDone: !upcoming.some(g => g.week === week) };
}
function gameLine(g) {
  const res = g.home_score - g.away_score;
  const cover = g.spread_line === null ? "" : (res > g.spread_line ? "home" : res < g.spread_line ? "away" : "push");
  const total = g.home_score + g.away_score;
  const over = g.total_line === null ? "" : (total > g.total_line ? "over" : total < g.total_line ? "under" : "push");
  return { res, cover, total, over };
}

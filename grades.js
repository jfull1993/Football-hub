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
async function loadCSV(path) {
  const res = await fetch(path + "?t=" + Date.now(), { cache: "no-store" });
  if (!res.ok) throw new Error(path + " not found (" + res.status + ")");
  return parseCSV(await res.text());
}
function tbl(head, rows, nums, stack) {
  nums = nums || [];
  if (stack) rows = rows.map(r => { let i = 0; return r.replace(/<td(?=[ >])/g, m => '<td data-label="' + esc(head[i++] || "") + '"'); });
  return '<table' + (stack ? ' class="stack"' : "") + '><thead><tr>' + head.map((h, i) => "<th" + (nums.indexOf(i) >= 0 ? ' class="n"' : "") + ">" + esc(h) + "</th>").join("") + "</tr></thead><tbody>" + rows.join("") + "</tbody></table>";
}
const td = (v, n) => "<td" + (n ? ' class="n"' : "") + ">" + v + "</td>";
const pct = (v, d) => (v * 100).toFixed(d === undefined ? 1 : d) + "%";
function pill(g) {
  const c = g >= 80 ? "g5" : g >= 66 ? "g4" : g >= 54 ? "g3" : g >= 44 ? "g2" : "g1";
  return '<span class="g ' + c + '">' + g + "</span>";
}
const TEXTF = ["gsis_id", "name", "team", "opp", "game_id", "sample"];
function conv(r) { Object.keys(r).forEach(k => { if (TEXTF.indexOf(k) < 0) r[k] = num(r[k]); }); return r; }
const sgn = v => (v >= 0 ? "+" : "") + v.toFixed(1);
const sgn2 = v => (v >= 0 ? "+" : "") + v.toFixed(2);

const PAL = ["#2a7fbf", "#d9822b", "#8e5bb5", "#c2433d", "#1f9e89", "#b8a100", "#5a6b7a", "#d0579b"];
let CUR = "QB", DATA = {}, SEL = "", TREND = [], COLORS = {}, LABELS = {};
const fam = k => POS[k].family || k;
const noBlend = () => !!POS[fam(CUR)].noBlend;
const wdef = P => P.wdef || "dropbacks";
const AGG = ["dropbacks", "attempts", "completions", "yards", "tds", "ints", "sacks", "rushes"];
let PREDS = {};
const plusReady = f => !!(POS[f].plus && POS[POS[f].plus].ready);
const allM = P => P.metrics.concat(P.info || []);
const fv = (m, r) => (r[m.k] === null || r[m.k] === undefined || isNaN(r[m.k]) ? "-" : m.fmt(r));

function wavgN(rows, key, w) {
  let n = 0, d = 0;
  rows.forEach(r => { const v = r[key], x = r[w]; if (v !== null && v !== undefined && !isNaN(v) && x) { n += v * x; d += x; } });
  return d ? n / d : null;
}
const TIE = () => POS[CUR].tie || "epa_db";
function ranked(rows) {
  rows.filter(r => r.sample === "full").sort((a, b) => (b.grade - a.grade) || ((b[TIE()] || 0) - (a[TIE()] || 0))).forEach((r, i) => { r.rank = i + 1; });
  return rows;
}
/* The list for one season under the current View/Week settings. */
function viewRows(season, key) {
  const K = key || CUR, P = POS[K], D = DATA[K], mode = $("mode").value, wk = +$("week").value;
  if (mode === "full" || !wk) { const rows = D.seas.filter(r => r.season === season).map(r => Object.assign({}, r)); return rows.some(r => r.rank) ? rows : ranked(rows); }
  const gs = D.games.filter(g => g.season === season && (mode === "one" ? g.week === wk : g.week <= wk));
  if (mode === "one") return ranked(gs.map(g => Object.assign({}, g, { games: 1, rank: null })));
  const by = {};
  gs.forEach(g => { (by[g.gsis_id] = by[g.gsis_id] || []).push(g); });
  const need = mode === "last" ? (P.lastNeed || 60) : Math.max(P.minGame, Math.round(P.minSeason * Math.min(wk, 18) / 18));
  const rows = Object.keys(by).map(id => {
    let L = by[id].sort((a, b) => a.week - b.week);
    if (mode === "last") L = L.slice(-4);
    const last = L[L.length - 1];
    const sum = k => L.reduce((t, g) => t + (g[k] || 0), 0);
    const r = { season, gsis_id: id, name: last.name, team: last.team, games: L.length, rank: null };
    (P.agg || AGG).forEach(k => { r[k] = sum(k); });
    const tie = P.tie || "epa_db", wd = wdef(P);
    r[tie] = wavgN(L, tie, wd) || 0;
    allM(P).forEach(m => { r[m.k] = wavgN(L, m.k, m.w || wd); });
    P.metrics.forEach(m => { const v = wavgN(L, m.g, m.gw || wd); r[m.g] = v === null ? null : Math.round(v); });
    (P.extra || []).forEach(e => { const v = wavgN(L, e[1], e[2]); r[e[1]] = v === null ? null : Math.round(v); });
    r.grade = Math.round(wavgN(L, "grade", P.gradeW || wd) || 0);
    r.sample = r[P.volume] >= need ? "full" : "small";
    return r;
  });
  return ranked(rows);
}
function viewLabel() {
  const mode = $("mode").value, wk = $("week").value;
  return mode === "thru" && wk ? "through week " + wk : mode === "last" && wk ? "last four games through week " + wk : mode === "one" && wk ? "week " + wk + " only" : "full season";
}
function fillWeeks() {
  const season = +$("season").value, keep = $("week").value;
  const weeks = Array.from(new Set(DATA[CUR].games.filter(g => g.season === season).map(g => g.week))).sort((a, b) => a - b);
  $("week").innerHTML = weeks.map(w => "<option>" + w + "</option>").join("");
  if (weeks.indexOf(+keep) >= 0) $("week").value = keep; else if (weeks.length) $("week").value = weeks[weeks.length - 1];
  $("week").disabled = $("mode").value === "full" || !weeks.length;
}
function weekNote() {
  const mode = $("mode").value, P = POS[CUR], wk = +$("week").value, vl = P.volumeLabel.toLowerCase();
  $("wknote").textContent = mode === "thru" ? "Showing every game up to week " + wk + ". Grades are the " + vl + "-weighted average of " + (P.pron || "his") + " game grades, so they sit a little closer to 60 than full-season grades. A full sample here is about " + Math.max(P.minGame, Math.round(P.minSeason * Math.min(wk, 18) / 18)) + "+ " + vl + "."
    : mode === "last" ? "Showing each player's four most recent games up to week " + wk + ", a read on current form. Grades here are the " + vl + "-weighted average of those game grades. A full sample is " + (P.lastNeed || 60) + "+ " + vl + "."
    : mode === "one" ? "Showing only week " + wk + " games. Single-game grades swing a lot; games under " + P.minGame + " " + vl + " are small samples." : "";
}
function syncVer() {
  const f = fam(CUR), ok = plusReady(f);
  $("ver").value = POS[CUR].family ? "plus" : "std";
  $("ver").querySelector('option[value="plus"]').disabled = !ok;
  $("ver").disabled = !ok;
  $("ctxl").style.display = (POS[CUR].info || []).length ? "" : "none";
}
function setupPos(keep) {
  const P = POS[CUR];
  const prevSeason = $("season").value, prevSort = $("sort").value;
  $("sort").innerHTML = '<option value="grade">Overall grade</option>' + P.metrics.map(m => '<option value="' + m.k + '">' + (m.sortLabel || m.label) + "</option>").join("") + (P.info || []).map(m => '<option value="' + m.k + '">' + m.sortLabel + "</option>").join("") + (P.extra || []).map(e => '<option value="' + e[1] + '">' + e[0] + " grade</option>").join("") + (plusReady(fam(CUR)) && !noBlend() ? '<option value="blend">Career-blended Grade+</option>' : "") + '<option value="name">Name</option>';
  if (keep && Array.prototype.some.call($("sort").options, o => o.value === prevSort)) $("sort").value = prevSort;
  $("how").innerHTML = '<p class="muted">' + esc(P.how) + '</p><dl class="gl">' + P.gloss.map(g => "<div><dt>" + esc(g[0]) + "</dt><dd>" + g[1] + "</dd></div>").join("") + "</dl>";
  const seasons = Array.from(new Set(DATA[CUR].seas.map(r => r.season))).sort((a, b) => b - a);
  $("season").innerHTML = seasons.map(s => "<option>" + s + "</option>").join("");
  if (keep && seasons.indexOf(+prevSeason) >= 0) $("season").value = prevSeason;
  if (!keep) { $("mode").value = "full"; SEL = ""; $("detail").innerHTML = ""; }
  fillWeeks(); weekNote();
  LABELS = {};
  const latest = {};
  DATA[CUR].seas.forEach(r => { if (!latest[r.gsis_id] || r.season > latest[r.gsis_id].season) latest[r.gsis_id] = r; });
  Object.keys(latest).forEach(id => { LABELS[latest[id].name + " (" + latest[id].team + ")"] = id; });
  $("plist").innerHTML = Object.keys(LABELS).sort().map(l => '<option value="' + esc(l) + '"></option>').join("");
  if (!keep) topFive();
  syncVer();
}
function topFive() {
  const season = +$("season").value;
  TREND = viewRows(season).filter(r => r.sample === "full").sort((a, b) => (a.rank || 99) - (b.rank || 99)).slice(0, 5).map(r => r.gsis_id);
  COLORS = {};
}
function colorOf(id) {
  if (!COLORS[id]) { const used = TREND.map(t => COLORS[t]); COLORS[id] = PAL.find(c => used.indexOf(c) < 0) || PAL[0]; }
  return COLORS[id];
}
function nameOf(id) {
  const rows = DATA[CUR].seas.filter(r => r.gsis_id === id).sort((a, b) => b.season - a.season);
  return rows.length ? rows[0].name : id;
}
function toggleTrend(id) {
  const i = TREND.indexOf(id);
  if (i >= 0) { TREND.splice(i, 1); delete COLORS[id]; }
  else { if (TREND.length >= 8) { delete COLORS[TREND[0]]; TREND.shift(); } TREND.push(id); colorOf(id); }
  drawChart(); drawDetail();
}
function drawChips() {
  $("chips").innerHTML = Object.keys(POS).filter(k => !POS[k].family).map(k => '<button type="button" data-pos="' + k + '" aria-pressed="' + (k === fam(CUR)) + '"' + (POS[k].ready ? "" : ' disabled title="Coming soon"') + ">" + POS[k].label + "</button>").join("");
}
function draw() {
  const P = POS[CUR];
  const season = +$("season").value, sort = $("sort").value, q = $("q").value.trim().toLowerCase(), small = $("small").checked;
  const all = viewRows(season);
  let list = all.filter(r => (small || r.sample === "full") && (!q || r.name.toLowerCase().indexOf(q) >= 0));
  const cols = P.metrics.concat($("ctx").checked ? (P.info || []) : []);
  const f = fam(CUR), both = plusReady(f);
  const gS = both ? gradeMap(f, season) : null, gP = both ? gradeMap(POS[f].plus, season) : null;
  const blendRow = r => (both && !noBlend() && gP[r.gsis_id] ? blendOf(gP[r.gsis_id]) : null);
  if (sort === "blend") list.sort((a, b) => (blendRow(b) === null ? -1 : blendRow(b)) - (blendRow(a) === null ? -1 : blendRow(a)));
  else if (sort === "name") list.sort((a, b) => a.name.localeCompare(b.name));
  else if ((P.extra || []).some(e => e[1] === sort)) { const v = r => (r[sort] === null || r[sort] === undefined ? -1 : r[sort]); list.sort((a, b) => v(b) - v(a)); }
  else if (sort === "grade") list.sort((a, b) => (a.sample === b.sample ? 0 : a.sample === "full" ? -1 : 1) || b.grade - a.grade);
  else {
    const m = allM(P).find(x => x.k === sort), dir = m && m.low ? 1 : -1, miss = dir === 1 ? Infinity : -Infinity;
    const val = r => (r[sort] === null || r[sort] === undefined || isNaN(r[sort]) ? miss : r[sort]);
    list.sort((a, b) => { const x = val(a), y = val(b); return x === y ? 0 : dir * (x - y); });
  }
  $("note").textContent = all.filter(r => r.sample === "full").length + " " + P.noun + " graded for " + season + " (" + viewLabel() + ", " + (POS[CUR].family ? "Plus" : "Standard") + " grade). Small samples are hidden until you tick the box.";
  const gp = (map, r) => (map[r.gsis_id] ? pill(map[r.gsis_id].grade) : '<span class="muted">-</span>');
  const head = [P.label, "Rank" + (both ? (POS[CUR].family ? " (Plus)" : " (Standard)") : ""), "Team", "Games", P.volumeLabel, "Grade"].concat(both ? (noBlend() ? ["Grade+"] : ["Grade+", "Blend"]) : []).concat((P.extra || []).map(e => e[0])).concat(cols.map(m => m.short));
  const rows = list.map(r => '<tr class="pick' + (r.gsis_id === SEL ? " sel" : "") + '" data-id="' + esc(r.gsis_id) + '">' +
    td(esc(r.name) + (r.sample === "small" ? ' <span class="muted">small sample</span>' : "")) + td(r.rank || "", 1) + td(esc(r.team)) + td(r.games, 1) + td(r[P.volume], 1) +
    td(both ? gp(gS, r) : pill(r.grade), 1) + (both ? td(gp(gP, r), 1) + (noBlend() ? "" : td(blendRow(r) === null ? '<span class="muted">-</span>' : pill(blendRow(r)), 1)) : "") +
    (P.extra || []).map(e => td(r[e[1]] === null || r[e[1]] === undefined ? '<span class="muted">-</span>' : pill(r[e[1]]), 1)).join("") +
    cols.map(m => td(fv(m, r), 1)).join("") + "</tr>");
  $("list").innerHTML = rows.length ? tbl(head, rows, head.map((h, i) => i).filter(i => i >= 1 && i !== 2), true) : '<div class="muted">No players match.</div>';
}
const BLEND_K = 300, PRIOR_PAD = 150, PRIOR_DECAY = 0.6;
function priorGrade(id, season) {
  const pk = POS[fam(CUR)].plus;
  let n = 0, d = 0;
  if (pk && POS[pk].ready) [[1, 1], [2, PRIOR_DECAY]].forEach(x => {
    const r = DATA[pk].seas.find(q => q.gsis_id === id && q.season === season - x[0] && q.dropbacks >= 100);
    if (r) { n += r.grade * r.dropbacks * x[1]; d += r.dropbacks * x[1]; }
  });
  return (n + PRIOR_PAD * 60) / (d + PRIOR_PAD);
}
function blendOf(r) {
  if (!r || $("mode").value === "one" || !r.dropbacks) return null;
  return Math.round((r.grade * r.dropbacks + BLEND_K * priorGrade(r.gsis_id, r.season)) / (r.dropbacks + BLEND_K));
}
function gradeMap(key, season) {
  const m = {};
  viewRows(season, key).forEach(r => { m[r.gsis_id] = r; });
  return m;
}
function otherLine(r) {
  if ($("mode").value !== "full") return "";
  const f = fam(CUR), ok = POS[f].plus && POS[POS[f].plus].ready;
  if (!ok) return "";
  const ok2 = POS[CUR].family ? f : POS[f].plus;
  const o = DATA[ok2].seas.find(x => x.gsis_id === r.gsis_id && x.season === r.season);
  if (!o) return "";
  return '<div class="muted">' + (POS[CUR].family ? "Standard" : "Plus") + " version: grade " + o.grade + (o.sample !== "full" ? ", small sample" : o.rank ? ", rank " + o.rank : "") + "</div>";
}
function drawDetail() {
  const P = POS[CUR], mode = $("mode").value, wk = +$("week").value;
  const season = +$("season").value;
  const r = viewRows(season).find(x => x.gsis_id === SEL);
  if (!r) { $("detail").innerHTML = ""; return; }
  const bars = P.metrics.filter(m => r[m.g] !== null && r[m.g] !== undefined).map(m => '<div class="bar"><div class="t"><span>' + m.label + '</span><span>' + pill(r[m.g]) + " &nbsp;" + (m.barFmt || m.fmt)(r) + '</span></div><div class="tr"><div class="f" style="width:' + Math.max(0, Math.min(100, r[m.g])) + '%"></div></div></div>').join("");
  const tiles = (P.info || []).filter(m => r[m.k] !== null && r[m.k] !== undefined && !isNaN(r[m.k])).map(m => '<div class="tile"><b>' + m.fmt(r) + "</b><span>" + m.label + "</span></div>").join("");
  let gs = DATA[CUR].games.filter(g => g.gsis_id === SEL && g.season === r.season && (mode === "full" || !wk || (mode === "one" ? g.week === wk : g.week <= wk))).sort((a, b) => a.week - b.week);
  if (mode === "last") gs = gs.slice(-4);
  const strip = gs.map(g => '<div class="' + (g.sample === "small" ? "sm" : "") + '" style="height:' + Math.max(6, g.grade * 0.7) + 'px" title="Week ' + g.week + ': ' + g.grade + '"></div>').join("");
  const head = ["Week", "Grade", P.volumeLabel].concat(P.gameCols.map(c => c[0]));
  const rows = gs.map(g => "<tr>" + td(g.week) + td(pill(g.grade) + (g.sample === "small" ? ' <span class="muted">small</span>' : ""), 1) + td(g[P.volume], 1) + P.gameCols.map(c => td(c[1](g), 1)).join("") + "</tr>");
  const on = TREND.indexOf(SEL) >= 0;
  const f = fam(CUR), both = plusReady(f);
  let gtxt = "grade " + r.grade;
  if (both) {
    const a = gradeMap(f, season)[SEL], b = gradeMap(POS[f].plus, season)[SEL];
    const bl = noBlend() ? null : blendOf(b);
    gtxt = "Grade " + (a ? a.grade : "-") + " &middot; Grade+ " + (b ? b.grade : "-") + (bl === null ? "" : " &middot; Blend " + bl);
    const ex = (P.extra || []).filter(e => r[e[1]] !== null && r[e[1]] !== undefined).map(e => e[0] + " " + r[e[1]]);
    if (ex.length) gtxt += " &middot; " + ex.join(" &middot; ");
  }
  else {
    const ex = (P.extra || []).filter(e => r[e[1]] !== null && r[e[1]] !== undefined).map(e => e[0] + " " + r[e[1]]);
    if (ex.length) gtxt += " &middot; " + ex.join(" &middot; ");
  }
  $("detail").innerHTML = '<div class="card"><h3>' + esc(r.name) + ' <span class="muted">' + esc(r.team) + " &middot; " + r.season + " (" + viewLabel() + ") &middot; " + gtxt + (r.rank ? " &middot; rank " + r.rank + (both ? (POS[CUR].family ? " (Plus)" : " (Standard)") : "") : "") + " &middot; " + r[P.volume] + " " + P.volumeLabel.toLowerCase() + "</span></h3>" + otherLine(r) +
    '<div><button type="button" class="sm" data-chart="' + esc(SEL) + '">' + (on ? "Remove from year-over-year chart" : "Add to year-over-year chart") + "</button></div>" +
    '<div class="bars">' + bars + "</div>" + (tiles ? '<div class="muted">Context stats (not part of the grade)</div><div class="tiles">' + tiles + "</div>" : "") +
    (gs.length ? '<div class="muted">Grade by week (faded bars are games under ' + P.minGame + ' ' + P.volumeLabel.toLowerCase() + ')</div><div class="strip">' + strip + '</div><div class="tw">' + tbl(head, rows, head.map((h, i) => i).filter(i => i >= 1), true) + "</div>" : "") + "</div>";
}
function drawMoves() {
  const el = $("moves"), f = fam(CUR), pk = POS[f].plus;
  if (!pk) { el.innerHTML = '<div class="muted">This position has a single version of the grade, so there is nothing to compare.</div>'; return; }
  if (!POS[pk].ready) { el.innerHTML = '<div class="muted">The Plus grades have not been built yet. Run the Build grades workflow for this position in GitHub Actions.</div>'; return; }
  const season = +$("season").value;
  const get = key => {
    const rows = DATA[key].seas.filter(r => r.season === season && r.sample === "full").map(r => Object.assign({}, r));
    if (!rows.some(r => r.rank)) rows.sort((x, y) => y.grade - x.grade).forEach((r, i) => { r.rank = i + 1; });
    const m = {}; rows.filter(r => r.rank).forEach(r => { m[r.gsis_id] = r; }); return m;
  };
  const a = get(f), b = get(pk);
  const both = Object.keys(a).filter(id => b[id]).map(id => ({ name: a[id].name, s: a[id], p: b[id], d: a[id].rank - b[id].rank }));
  if (!both.length) { el.innerHTML = '<div class="muted">Nothing to compare for ' + season + '.</div>'; return; }
  const avg = both.reduce((t, x) => t + Math.abs(x.d), 0) / both.length;
  const row = x => "<tr>" + td(esc(x.name)) + td("#" + x.s.rank + " &rarr; #" + x.p.rank, 1) + td(x.s.grade + " &rarr; " + x.p.grade, 1) + "</tr>";
  const up = both.filter(x => x.d > 0).sort((x, y) => y.d - x.d).slice(0, 6), down = both.filter(x => x.d < 0).sort((x, y) => x.d - y.d).slice(0, 6);
  const h = [POS[f].single || "Quarterback", "Rank", "Grade"];
  const single = (POS[f].single || "Quarterback"), why = POS[f].movesWhy || "Quarterbacks who run a lot, or who faced tougher defenses, can rise; those whose numbers came against weak defenses can fall.";
  el.innerHTML = '<p class="muted">Full-season ' + season + ' grades, standard against Plus. On average a ' + single.toLowerCase() + ' moves ' + avg.toFixed(1) + ' places. ' + why + '</p>' +
    '<div class="two"><div><h3>Rise most with Plus</h3><div class="tw">' + (up.length ? tbl(h, up.map(row), [1, 2], false) : '<div class="muted">None.</div>') + '</div></div><div><h3>Fall most with Plus</h3><div class="tw">' + (down.length ? tbl(h, down.map(row), [1, 2], false) : '<div class="muted">None.</div>') + "</div></div></div>";
}
function drawPred() {
  const el = $("pred"), PRED = PREDS[fam(CUR)] || [];
  if (!PRED.length && POS[fam(CUR)].predNote) { el.innerHTML = '<div class="muted">' + esc(POS[fam(CUR)].predNote) + "</div>"; return; }
  if (!PRED.length) { el.innerHTML = '<div class="muted">The prediction check has not been run for this position yet. Run the prediction workflow in GitHub Actions, after the grades are built.</div>'; return; }
  if (fam(CUR) !== "QB") { drawPredGeneric(el, PRED); return; }
  const all = PRED.filter(r => r.group === "all" && r.corr !== null).sort((a, b) => b.corr - a.corr);
  const by = {}; PRED.forEach(r => { (by[r.stat] = by[r.stat] || {})[r.group] = r; });
  const get = k => (by[k] && by[k].all && by[k].all.corr !== null ? by[k].all.corr : null);
  const e = get("epa_db"), s = get("grade_std"), p = get("grade_plus"), a = get("adj_epa_db");
  const f = v => (v === null ? "-" : (v >= 0 ? "+" : "") + v.toFixed(2));
  let verdict = "";
  if (e !== null && p !== null) {
    const d = p - e;
    verdict = "Through the checkpoints, plain EPA per dropback correlates " + f(e) + " with what a quarterback does over the rest of the season, the standard grade " + f(s) + ", the opponent-adjusted EPA " + f(a) + " and Grade+ " + f(p) + ". " +
      (d > 0.03 ? "Grade+ points the right way a little more than plain EPA." : d < -0.03 ? "Grade+ points the right way a little less than plain EPA, so the extra stats are describing what happened more than predicting what comes next." : "Grade+ and plain EPA are about equal, so the extra stats are not adding much predictive power yet.");
  }
  const bl = [get("blend_150"), get("blend_300"), get("blend_600")];
  if (bl[0] !== null && bl[1] !== null && bl[2] !== null) {
    const best = bl.indexOf(Math.max.apply(null, bl));
    verdict += " The career-blended versions score " + f(bl[0]) + " (light), " + f(bl[1]) + " (medium) and " + f(bl[2]) + " (heavy)" + (get("grade_l4") !== null ? ", and Grade+ over the last four games scores " + f(get("grade_l4")) : "") + ". The Blend column on this page uses the medium setting; the " + ["light", "medium", "heavy"][best] + " one tested best" + (best === 1 ? "." : ", so that setting may be worth switching to.");
  }
  const kindName = { summary: "Overall", graded: "In Grade+", context: "Context only" };
  const rows = all.map(r => {
    const c = x => (by[r.stat][x] && by[r.stat][x].corr !== null ? f(by[r.stat][x].corr) : "-");
    const w = Math.max(0, Math.min(100, Math.abs(r.corr) * 160));
    const bar = '<div style="height:8px;min-width:80px;border-radius:6px;background:var(--gr-bg);overflow:hidden"><div style="height:100%;width:' + w + '%;background:' + (r.corr < 0 ? "#c2433d" : "var(--accent)") + '"></div></div>';
    return "<tr>" + td(esc(r.label)) + td(kindName[r.kind] || "") + td(f(r.corr), 1) + td(bar) + td(c("week 6"), 1) + td(c("week 9"), 1) + td(c("week 12"), 1) + td(r.n, 1) + "</tr>";
  });
  el.innerHTML = '<p class="muted">For every quarterback with enough games, each stat from the start of the season to week 6, 9 and 12 is compared with his EPA per dropback in the weeks that followed. A correlation near 0 means the stat says nothing about the future, about +0.30 is a useful signal and +0.50 is strong. Stats where fewer is better are flipped so a positive number always means the stat points the right way. The same quarterbacks appear several times, so use this to see which stats carry signal, not as exact measurements.</p>' +
    (verdict ? "<p>" + verdict + "</p>" : "") + '<div class="tw">' + tbl(["Stat", "Where it is used", "All", "", "By wk 6", "By wk 9", "By wk 12", "Players"], rows, [2, 4, 5, 6, 7], false) + "</div>";
}
function drawPredGeneric(el, PRED) {
  const all = PRED.filter(r => r.group === "all" && r.corr !== null);
  const targets = Array.from(new Set(all.map(r => r.target))).filter(Boolean);
  const f = v => (v === null || v === undefined ? "-" : (v >= 0 ? "+" : "") + v.toFixed(2));
  const kindName = { summary: "Overall", graded: "In Grade+", context: "Context only" };
  const by = {}; PRED.forEach(r => { (by[r.target + "|" + r.stat] = by[r.target + "|" + r.stat] || {})[r.group] = r; });
  const PP = POS[fam(CUR)];
  let html = '<p class="muted">For every ' + PP.single.toLowerCase() + ' with enough ' + PP.volumeLabel.toLowerCase() + ', each stat from the start of the season to week 6, 9 and 12 is compared with what ' + (PP.pron === "their" ? "it" : "he") + ' did in the weeks that followed. A correlation near 0 means the stat says nothing about the future, about +0.30 is a useful signal and +0.50 is strong. Stats where fewer is better are flipped so a positive number always means the stat points the right way. The same ' + PP.noun + ' appear several times, so use this to see which stats carry signal, not as exact measurements.</p>';
  targets.forEach(t => {
    const rows = all.filter(r => r.target === t).sort((a, b) => b.corr - a.corr).map(r => {
      const c = x => (by[t + "|" + r.stat][x] && by[t + "|" + r.stat][x].corr !== null ? f(by[t + "|" + r.stat][x].corr) : "-");
      const w = Math.max(0, Math.min(100, Math.abs(r.corr) * 160));
      const bar = '<div style="height:8px;min-width:80px;border-radius:6px;background:var(--gr-bg);overflow:hidden"><div style="height:100%;width:' + w + '%;background:' + (r.corr < 0 ? "#c2433d" : "var(--accent)") + '"></div></div>';
      return "<tr>" + td(esc(r.label)) + td(kindName[r.kind] || "") + td(f(r.corr), 1) + td(bar) + td(c("week 6"), 1) + td(c("week 9"), 1) + td(c("week 12"), 1) + td(r.n, 1) + "</tr>";
    });
    html += "<h3>" + esc(t) + '</h3><div class="tw">' + tbl(["Stat", "Where it is used", "All", "", "By wk 6", "By wk 9", "By wk 12", "Players"], rows, [2, 4, 5, 6, 7], false) + "</div>";
  });
  el.innerHTML = html;
}
function drawChart() {
  const el = $("cv"), D = DATA[CUR], metric = $("cmetric").value;
  const seasons = Array.from(new Set(D.seas.map(r => r.season))).sort((a, b) => a - b);
  const per = {}; let maxRank = 2;
  seasons.forEach(s => { const m = {}; viewRows(s).forEach(r => { if (r.sample === "full" && r.rank) { m[r.gsis_id] = r; if (r.rank > maxRank) maxRank = r.rank; } }); per[s] = m; });
  const lab = viewLabel();
  $("cnote").textContent = (metric === "rank" ? "Where each player ranks among " + POS[CUR].noun + " in every season, " : "Each player's grade in every season, ") + "measured " + lab + " (" + (POS[CUR].family ? "Plus" : "Standard") + " grade). Change View and Week above to compare any point in the year. A gap in a line means a small sample or no games that season.";
  $("tags").innerHTML = TREND.map(id => '<span class="tag"><i style="background:' + colorOf(id) + '"></i>' + esc(nameOf(id)) + '<button type="button" data-rm="' + esc(id) + '" aria-label="Remove">&times;</button></span>').join("");
  if (!TREND.length) { el.innerHTML = '<div class="muted">No players on the chart. Add one above, or tap a player below and use the add button.</div>'; return; }
  const W = Math.max(280, el.clientWidth || 600), H = 300, L = 34, R = 16, T = 14, B = 28;
  const pw = W - L - R, ph = H - T - B;
  const vals = [];
  TREND.forEach(id => seasons.forEach(s => { const r = per[s][id]; if (r) vals.push(r.grade); }));
  let lo = 30, hi = 100;
  if (vals.length) { lo = Math.max(20, Math.floor((Math.min.apply(null, vals) - 4) / 10) * 10); hi = Math.min(100, Math.ceil((Math.max.apply(null, vals) + 4) / 10) * 10); if (hi <= lo) hi = lo + 10; }
  const xs = i => seasons.length === 1 ? L + pw / 2 : L + pw * i / (seasons.length - 1);
  const ys = r => metric === "rank" ? T + ph * (r.rank - 1) / (maxRank - 1) : T + ph * (1 - (r.grade - lo) / (hi - lo));
  let g = "";
  const ticks = [];
  if (metric === "rank") { ticks.push(1); for (let k = 5; k <= maxRank; k += 5) ticks.push(k); }
  else { for (let k = lo; k <= hi; k += 10) ticks.push(k); }
  ticks.forEach(k => { const y = metric === "rank" ? T + ph * (k - 1) / (maxRank - 1) : T + ph * (1 - (k - lo) / (hi - lo)); g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y + '" y2="' + y + '" style="stroke:var(--line)" stroke-width="1"/><text x="' + (L - 6) + '" y="' + (y + 4) + '" text-anchor="end">' + k + "</text>"; });
  seasons.forEach((s, i) => { g += '<text x="' + xs(i) + '" y="' + (H - 8) + '" text-anchor="middle">' + s + "</text>"; });
  TREND.forEach(id => {
    const c = colorOf(id); let d = "", pen = false, pts = "";
    seasons.forEach((s, i) => {
      const r = per[s][id];
      if (!r) { pen = false; return; }
      const x = xs(i), y = ys(r);
      d += (pen ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1) + " "; pen = true;
      pts += '<circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="4.5" fill="' + c + '" style="stroke:var(--card)" stroke-width="1.5"><title>' + esc(nameOf(id)) + " " + s + ": rank " + r.rank + ", grade " + r.grade + "</title></circle>";
    });
    g += '<path d="' + d + '" fill="none" stroke="' + c + '" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>' + pts;
  });
  const head = ["Player"].concat(seasons.map(String));
  const rows = TREND.map(id => "<tr>" + td('<i style="display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px;background:' + colorOf(id) + '"></i>' + esc(nameOf(id))) + seasons.map(s => { const r = per[s][id]; return td(r ? (metric === "rank" ? "#" + r.rank + ' <span class="muted">(' + r.grade + ")</span>" : r.grade + ' <span class="muted">(#' + r.rank + ")</span>") : '<span class="muted">-</span>', 1); }).join("") + "</tr>");
  el.innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="Year over year ' + metric + ' chart">' + g + "</svg>" +
    '<div class="muted">' + (metric === "rank" ? "Higher on the chart is a better rank. Numbers in the table are rank, with grade in brackets." : "Numbers in the table are grade, with rank in brackets.") + '</div><div class="tw">' + tbl(head, rows, head.map((h, i) => i).filter(i => i > 0), false) + "</div>";
}
function addByLabel() {
  const v = $("addp").value.trim(), id = LABELS[v];
  if (!id) return;
  if (TREND.indexOf(id) < 0) toggleTrend(id);
  $("addp").value = "";
}
function redrawAll() { weekNote(); draw(); drawDetail(); drawChart(); drawMoves(); drawPred(); }
async function init() {
  for (const k of Object.keys(POS)) {
    const P = POS[k];
    if (!P.seasons) continue;
    try {
      const seas = (await loadCSV(P.seasons)).map(conv);
      let games = [];
      try { games = (await loadCSV(P.games)).map(conv); } catch (e) {}
      DATA[k] = { seas, games };
      P.ready = seas.length > 0;
    } catch (e) { P.ready = false; }
  }
  if (!DATA[CUR]) {
    const first = Object.keys(POS).find(k => POS[k].ready && !POS[k].family);
    if (!first) { drawChips(); $("note").textContent = "No grades yet. Run the Build QB grades workflow in GitHub Actions, then refresh."; return; }
    CUR = first;
  }
  for (const [pos, file] of Object.keys(POS).filter(k => !POS[k].family).map(k => [k, "data/" + k.toLowerCase() + "_predict.csv"])) {
    try { PREDS[pos] = (await loadCSV(file)).map(r => Object.assign(r, { corr: num(r.corr), n: num(r.n) })); } catch (e) { PREDS[pos] = []; }
  }
  drawChips(); setupPos(false);
  $("chips").addEventListener("click", ev => {
    const b = ev.target instanceof HTMLElement ? ev.target.closest("button[data-pos]") : null;
    if (!b || b.disabled || b.dataset.pos === fam(CUR)) return;
    const k = b.dataset.pos;
    CUR = ($("ver").value === "plus" && plusReady(k)) ? POS[k].plus : k;
    drawChips(); setupPos(false); redrawAll();
  });
  $("ver").addEventListener("change", () => {
    const f = fam(CUR);
    CUR = ($("ver").value === "plus" && plusReady(f)) ? POS[f].plus : f;
    setupPos(true); redrawAll();
  });
  $("season").addEventListener("change", () => { fillWeeks(); redrawAll(); });
  $("mode").addEventListener("change", () => { fillWeeks(); redrawAll(); });
  $("week").addEventListener("change", redrawAll);
  ["sort", "small", "ctx"].forEach(id => $(id).addEventListener("change", () => { drawDetail(); draw(); }));
  $("cmetric").addEventListener("change", drawChart);
  $("q").addEventListener("input", draw);
  $("addp").addEventListener("input", addByLabel);
  $("addp").addEventListener("change", addByLabel);
  $("top5").addEventListener("click", () => { topFive(); drawChart(); drawDetail(); });
  $("clr").addEventListener("click", () => { TREND = []; COLORS = {}; drawChart(); drawDetail(); });
  let rt = 0;
  window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(drawChart, 150); });
  document.body.addEventListener("click", ev => {
    const t = ev.target instanceof HTMLElement ? ev.target : null;
    if (!t) return;
    const add = t.closest("button[data-chart]");
    if (add) { toggleTrend(add.dataset.chart); return; }
    const rm = t.closest("button[data-rm]");
    if (rm) { toggleTrend(rm.dataset.rm); return; }
    const row = t.closest("tr[data-id]");
    if (!row) return;
    SEL = row.dataset.id;
    drawDetail(); draw();
    $("detail").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  draw(); drawChart(); drawMoves(); drawPred();
}
init();

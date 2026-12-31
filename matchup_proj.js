/* Projected stat lines and the accuracy panel for the matchup pages.
   Projections: reads data/props.csv and data/props_b.csv (the weekly projection model); nothing breaks if those files are missing,
   the Projected column just shows a dash.
   Accuracy panel: reads data/matchup_accuracy.csv (workflow "Check matchup edges") and adds a card under the first card on the page. */
window.MXP = (function () {
  var M = {}, done = null;
  var LAB = { pass_yds: "pass yds", pass_tds: "pass TD", rush_yds: "rush yds", rec_yds: "rec yds", receptions: "rec", carries: "car", completions: "comp" };
  function n(v) { return v === "" || v === undefined || v === null || isNaN(Number(v)) ? null : Number(v); }
  function f1(v) { return String(Math.round(v * 10) / 10); }
  function load() {
    if (done) return done;
    done = Promise.all([
      window.loadCSV("data/props.csv").catch(function () { return []; }),
      window.loadCSV("data/props_b.csv").catch(function () { return []; })
    ]).then(function (r) {
      var b = {};
      r[1].forEach(function (x) { b[x.gsis_id + "|" + x.stat] = x; });
      r[0].forEach(function (x) {
        var y = b[x.gsis_id + "|" + x.stat], mean = y && n(y.b_mean) !== null ? n(y.b_mean) : n(x.mean);
        if (mean === null) return;
        M[x.gsis_id + "|" + x.stat] = { mean: mean, lo: y && n(y.b_floor) !== null ? n(y.b_floor) : n(x.floor), hi: y && n(y.b_ceiling) !== null ? n(y.b_ceiling) : n(x.ceiling) };
      });
    });
    return done;
  }
  function txt(id, stats) {
    var bits = [];
    stats.forEach(function (s) {
      var p = M[id + "|" + s];
      if (!p) return;
      bits.push("<b>" + f1(p.mean) + "</b> " + LAB[s] + (p.lo !== null && p.hi !== null && s !== "pass_tds" ? " (" + f1(p.lo) + "-" + f1(p.hi) + ")" : ""));
    });
    return bits.length ? bits.join("<br>") : '<span class="muted">-</span>';
  }
  var PAGES = { "matchups.html": ["QB", "quarterbacks"], "matchups_rb.html": ["RB", "running backs"], "matchups_wr.html": ["WR", "receivers"], "matchups_te.html": ["TE", "tight ends"] };
  function sg(v) { return (v >= 0 ? "+" : "") + (Math.round(v * 10) / 10).toFixed(1); }
  function esc(x) { return String(x).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function verdict(weak, strong) {
    if (!weak || !strong || weak.n < 30 || strong.n < 30 || weak.m === null || strong.m === null) return ["Not enough games", "g3"];
    var se = Math.sqrt(Math.pow(weak.se || 0, 2) + Math.pow(strong.se || 0, 2)), z = se ? (weak.m - strong.m) / se : 0;
    if (z >= 3) return ["Works", "g4"];
    if (z >= 2) return ["Borderline", "g3"];
    if (z >= 1) return ["Weak signal", "g2"];
    if (z <= -2) return ["Backwards", "g1"];
    return ["No signal", "g2"];
  }
  function panel() {
    var key = location.pathname.split("/").pop() || "matchups.html", info = PAGES[key];
    if (!info || !window.loadCSV) return;
    var wrap = document.querySelector(".wrap"), first = wrap && wrap.querySelector(".card");
    if (!first) return;
    var card = document.createElement("div");
    card.className = "card";
    first.parentNode.insertBefore(card, first.nextSibling);
    window.loadCSV("data/matchup_accuracy.csv").then(function (rows) {
      rows = rows.filter(function (r) { return r.position === info[0]; });
      if (!rows.length) { card.innerHTML = "<h3>Do the defense grades work for " + info[1] + "?</h3><div class=\"muted\">No results yet. Run Actions &gt; Check matchup edges &gt; Run workflow, then refresh.</div>"; return; }
      var metrics = [], by = {};
      rows.forEach(function (r) {
        if (metrics.indexOf(r.metric) < 0) metrics.push(r.metric);
        by[r.metric + "|" + r.bucket] = { n: n(r.n) || 0, m: n(r.avg_diff), se: n(r.se) };
      });
      function cell(c) { return c && c.m !== null ? "<b>" + sg(c.m) + "</b> <span class=\"muted\">(" + c.n + " games)</span>" : "-"; }
      var body = metrics.map(function (m) {
        var w = by[m + "|1"], a = by[m + "|0"], s = by[m + "|-1"], v = verdict(w, s);
        return "<tr><td>" + esc(m) + "</td><td class=\"n\">" + cell(w) + "</td><td class=\"n\">" + cell(a) + "</td><td class=\"n\">" + cell(s) + "</td><td><span class=\"g " + v[1] + "\" style=\"min-width:0\">" + v[0] + "</span></td></tr>";
      }).join("");
      card.innerHTML = "<h3>Do the defense grades work for " + info[1] + "?</h3>" +
        "<div class=\"muted\">Every past game since 2022 from week 4 on, using only what was known before kickoff. Each number is how much the player beat (+) or missed (-) his own average so far that season, when the defense had a weak grade (50 or lower), an average one, or a strong one (70 or more). If the grades work, the weak column is higher than the strong column.</div>" +
        "<div class=\"tw\"><table><thead><tr><th>Stat</th><th class=\"n\">Weak defense</th><th class=\"n\">Average</th><th class=\"n\">Strong defense</th><th>Verdict</th></tr></thead><tbody>" + body + "</tbody></table></div>" +
        "<details><summary style=\"cursor:pointer;font-weight:600\">How to read this</summary><p class=\"muted\">The verdict compares the weak and strong columns: Works means the gap is about three times its margin of error or more, Borderline about two, Weak signal about one. The test grades each defense from raw EPA allowed in its earlier games that season (compared with what each player had averaged), which is simpler than the grade on this page, so the page grade could do better or worse. The edge column in the table above also subtracts the player's own grade, and a player with a high grade tends to slip back toward his normal, so the defense grade is the part that has been tested. This measures against a player's own average, not against a betting line; sportsbooks already price in a soft defense. Updated every Tuesday.</p></details>";
    }).catch(function () {
      card.innerHTML = "<h3>Do the defense grades work for " + info[1] + "?</h3><div class=\"muted\">No results yet. Run Actions &gt; Check matchup edges &gt; Run workflow, then refresh.</div>";
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", panel); else panel();
  return { load: load, txt: txt };
})();

/* Adds a "Matchup outlook" card above your starters: best and worst matchups, with the reasons,
   plus bench players whose matchup looks clearly better than a starter at the same position.
   Uses the same data files the lineup page already loads. Works on its own (coord.js is not needed). */
(function () {
  var SKILL = { QB: 1, RB: 1, WR: 1, TE: 1 };

  function shrink(diff, n, k) { return diff * n / (n + k); }

  function scorePlayer(d) {
    if (!SKILL[d.pos]) return null;
    var inj = chipClass(d.status);
    if (inj === "out") return { d: d, label: "Out", cls: "out", score: null, reasons: ["Listed " + d.status] };
    var g = d.game;
    if (!g) return { d: d, label: "Bye / no game", cls: "", score: null, reasons: [] };
    var home = g.home_team === d.team;
    var opp = home ? g.away_team : g.home_team;
    var k = d.pos.toLowerCase();
    var reasons = [], score = 0;

    var dr = DEF[opp], lg = DEF.LEAGUE;
    if (dr && lg && num(dr[k + "_ppg"]) !== null && num(lg[k + "_ppg"]) !== null) {
      var season = num(dr[k + "_ppg"]) - num(lg[k + "_ppg"]);
      var l4 = num(dr[k + "_last4"]), lgl4 = num(lg[k + "_last4"]);
      var recent = (l4 !== null && lgl4 !== null) ? l4 - lgl4 : season;
      var part = 0.6 * season + 0.4 * recent;
      var early = num(dr.games) < 4;
      if (early) part *= 0.5;
      score += part;
      if (Math.abs(part) >= 1) reasons.push(opp + " defense " + (part > 0 ? "allows " : "holds ") + Math.abs(part).toFixed(1) + " " + (part > 0 ? "more" : "fewer") + " PPR pts than average to " + d.pos + "s" + (early ? " (early season, shaky)" : ""));
    }

    var gs = gsisOf(d), sp = gs ? SPL_ID[gs] : null, base = sp ? num(sp.avg_ppr) : null;
    if (gs && base !== null) {
      var o = OPP[gs + "|" + opp];
      if (o && num(o.games) >= 2) {
        var s1 = shrink(num(o.avg_ppr) - base, num(o.games), 3);
        score += 0.5 * s1;
        if (Math.abs(s1) >= 1) reasons.push("has scored " + (s1 > 0 ? "above" : "below") + " his average against " + opp + " (" + fnum(o.avg_ppr) + " in " + gamesWord(num(o.games)) + ")");
      }
      var keys = condKeys(g).concat([home ? "home" : "away"]), diffs = [], worst = null;
      keys.forEach(function (c) {
        var n = num(sp[c + "_games"]), a = num(sp[c + "_avg"]);
        if (!n || n < 3 || a === null) return;
        var df = shrink(a - base, n, 4);
        diffs.push(df);
        if (!worst || Math.abs(df) > Math.abs(worst.df)) worst = { c: c, df: df, a: a, n: n };
      });
      if (diffs.length) {
        score += 0.5 * (diffs.reduce(function (x, y) { return x + y; }, 0) / diffs.length);
        if (worst && Math.abs(worst.df) >= 1) reasons.push("averages " + fnum(worst.a) + " in \"" + (COND_LABELS[worst.c] || worst.c) + "\" conditions (" + gamesWord(worst.n) + ")");
      }
    }

    if (d.pos !== "RB" && (g.weather_note || "").indexOf("indoors") === -1) {
      var w = num(g.wind_mph), pr = num(g.precip_pct), t = num(g.temp_f);
      if (w !== null && w >= 15) { score -= 1; reasons.push("windy (" + Math.round(w) + " mph)"); }
      if (pr !== null && pr >= 50) { score -= 0.5; reasons.push((t !== null && t <= 32 ? "snow" : t !== null && t <= 36 ? "rain or snow" : "rain") + " likely (" + Math.round(pr) + "%)"); }
      if (t !== null && t <= 32) { score -= 0.5; reasons.push("freezing"); }
    }
    if (inj === "q") reasons.push("listed " + d.status);

    var label, cls;
    if (score >= 2) { label = "Great"; cls = "ok"; }
    else if (score >= 0.75) { label = "Good"; cls = "ok"; }
    else if (score > -0.75) { label = "Neutral"; cls = ""; }
    else if (score > -2) { label = "Tough"; cls = "q"; }
    else { label = "Avoid"; cls = "out"; }
    return { d: d, label: label, cls: cls, score: score, reasons: reasons, opp: opp, home: home };
  }

  function box() {
    var el = document.getElementById("outlook");
    if (!el) {
      el = document.createElement("div");
      el.id = "outlook";
      var b = document.getElementById("banner");
      if (b && b.insertAdjacentElement) b.insertAdjacentElement("afterend", el);
    }
    return el;
  }

  function rowsHTML(list) {
    return list.map(function (r) {
      var d = r.d;
      var opp = r.opp ? (r.home ? "vs " : "@ ") + r.opp : "";
      var sc = r.score === null ? "" : (r.score >= 0 ? "+" : "") + r.score.toFixed(1);
      var pj = projOf(d);
      return "<tr><td><strong>" + esc(d.name) + "</strong><div class=\"muted\">" + esc(d.team) + " · " + esc(d.pos) + "</div></td>" +
        "<td>" + esc(opp) + "</td><td><span class=\"chip " + r.cls + "\">" + esc(r.label) + "</span></td>" +
        "<td>" + esc(sc) + "</td><td>" + (pj === null ? "" : pj.toFixed(1)) + "</td><td class=\"muted\">" + esc(r.reasons.join("; ")) + "</td></tr>";
    }).join("");
  }

  function show(starters, bench) {
    var el = box();
    if (!el) return;
    var order = function (a, b) {
      if (a.score === null && b.score === null) return 0;
      if (a.score === null) return 1;
      if (b.score === null) return -1;
      return b.score - a.score;
    };
    var S = starters.map(scorePlayer).filter(Boolean).sort(order);
    var B = bench.map(scorePlayer).filter(Boolean);
    if (!S.length) { el.innerHTML = ""; return; }
    var ups = [];
    B.forEach(function (b) {
      if (b.score === null || b.cls === "out") return;
      var same = S.filter(function (s) { return s.d.pos === b.d.pos && s.score !== null; });
      if (!same.length) return;
      var worst = same.reduce(function (m, s) { return s.score < m.score ? s : m; });
      if (b.score - worst.score >= 2) {
        var bp = projOf(b.d), sp2 = projOf(worst.d);
        ups.push({ b: b, s: worst, gap: b.score - worst.score,
          proj: (bp !== null && sp2 !== null) ? " Projected " + bp.toFixed(1) + " vs " + sp2.toFixed(1) + "." : "" });
      }
    });
    ups.sort(function (x, y) { return y.gap - x.gap; });
    var html = "<div class=\"card\"><h2>Matchup outlook</h2>" +
      "<div class=\"muted\">Scores are rough points above or below a typical matchup, built from the opposing defense, the player's history against it and under today's conditions. They do not include projections or injuries beyond the label.</div>" +
      "<div class=\"tw\"><table><thead><tr><th>Player</th><th>Opponent</th><th>Outlook</th><th>Score</th><th>Proj</th><th>Why</th></tr></thead><tbody>" + rowsHTML(S) + "</tbody></table></div>";
    if (ups.length) {
      html += "<div><strong>Bench players worth a look</strong><ul>" + ups.slice(0, 5).map(function (u) {
        return "<li>" + esc(u.b.d.name) + " (" + esc(u.b.label) + ") has a clearly better matchup than " + esc(u.s.d.name) + " (" + esc(u.s.label) + ")." + esc(u.proj) + "</li>";
      }).join("") + "</ul></div>";
    }
    el.innerHTML = html + "</div>";
  }

  var origRender = render;
  render = function (league, roster) {
    origRender(league, roster);
    try {
      var st = (roster.starters || []).filter(function (id) { return id && id !== "0"; }).map(describe);
      var sset = new Set(roster.starters || []);
      var skip = new Set((roster.reserve || []).concat(roster.taxi || []));
      var bn = (roster.players || []).filter(function (id) { return !sset.has(id) && !skip.has(id); }).map(describe);
      show(st, bn);
    } catch (e) { var el = document.getElementById("outlook"); if (el) el.innerHTML = ""; }
  };

  var origPasted = renderPasted;
  renderPasted = function (src, items, missed) {
    origPasted(src, items, missed);
    try { show(items.filter(function (d) { return d.pos !== "DEF"; }), []); }
    catch (e) { var el = document.getElementById("outlook"); if (el) el.innerHTML = ""; }
  };
})();

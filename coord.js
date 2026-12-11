/* Adds coordinator and play-caller info to each player's "History and splits" box.
   Needs these files in the data folder: coordinators.csv, player_vs_coordinator.csv, coordinator_record.csv */
(function () {
  var STINTS2 = [], VSC2 = {}, CREC2 = {}, LOADED = false;

  function loadAll() {
    var one = function (p) { return loadCSV(p).catch(function () { return []; }); };
    return Promise.all([
      one("data/coordinators.csv"),
      one("data/player_vs_coordinator.csv"),
      one("data/coordinator_record.csv")
    ]).then(function (r) {
      STINTS2 = r[0];
      r[1].forEach(function (x) { VSC2[x.gsis_id + "|" + x.opp_coordinator] = x; });
      r[2].forEach(function (x) { CREC2[x.side + "|" + x.team + "|" + x.name] = x; });
      LOADED = true;
    });
  }
  window.coordReady = loadAll();

  function callerOn(team, side, day) {
    var best = null;
    STINTS2.forEach(function (s) {
      if (s.team !== team || s.side !== side || s.calls_plays !== "Y") return;
      if (day < s.start_date || (s.end_date && day > s.end_date)) return;
      if (!best || s.start_date > best.start_date) best = s;
    });
    return best;
  }
  function vsLg(v) {
    var n = num(v);
    return n === null ? "" : " (" + (n >= 0 ? "+" : "") + n.toFixed(1) + " vs league)";
  }
  function note(s) { return s.note ? " <span class=\"muted\">(" + esc(s.note) + ")</span>" : ""; }

  function coordHTML(d) {
    var g = d.game, home = g.home_team === d.team;
    var opp = home ? g.away_team : g.home_team;
    var gs = gsisOf(d);
    var base = gs && SPL_ID[gs] ? num(SPL_ID[gs].avg_ppr) : null;
    var k = d.pos.toLowerCase();
    var day = g.gameday || "";
    var out = "";
    var dc = callerOn(opp, "DEF", day);
    if (dc) {
      var t = "<strong>Against defensive coordinator " + esc(dc.name) + ":</strong>" + note(dc) + " ";
      var v = gs ? VSC2[gs + "|" + dc.name] : null;
      if (v) { var n = num(v.games); t += fnum(v.avg_ppr) + " avg PPR in " + gamesWord(n) + smallChip(n) + vsBase(num(v.avg_ppr), base); }
      else t += "no games on record against his defenses";
      var r = CREC2["DEF|" + opp + "|" + dc.name];
      var more = "";
      if (r && r[k + "_ppg"] !== undefined && r[k + "_ppg"] !== "") {
        more = esc(dc.name) + "'s " + esc(opp) + " defenses allow " + fnum(r[k + "_ppg"]) + " PPR/game to " + esc(d.pos) + "s" + vsLg(r[k + "_vs_league"]) +
          ", " + fnum(r.points_pg) + " points/game (league " + fnum(r.league_points_pg) + "), " +
          fnum(r.pass_yds_pg, 0) + " pass yds and " + fnum(r.rush_yds_pg, 0) + " rush yds per game (league " +
          fnum(r.league_pass_yds_pg, 0) + " / " + fnum(r.league_rush_yds_pg, 0) + "), " +
          gamesWord(num(r.games)) + " with " + esc(opp) + smallChip(num(r.games));
      }
      var ca = CREC2["DEF|ALL|" + dc.name], career = "";
      if (ca && ca[k + "_ppg"] !== undefined && ca[k + "_ppg"] !== "") {
        career = "Career since 2022 across all his teams: " + fnum(ca[k + "_ppg"]) + " PPR/game to " + esc(d.pos) + "s" + vsLg(ca[k + "_vs_league"]) +
          ", " + fnum(ca.points_pg) + " points/game allowed, " + gamesWord(num(ca.games)) + smallChip(num(ca.games));
      }
      out += "<div class=\"sec\">" + t + (more ? "<div class=\"muted\">" + more + "</div>" : "") + (career ? "<div class=\"muted\">" + career + "</div>" : "") + "</div>";
    }
    var oc = callerOn(d.team, "OFF", day);
    if (oc) {
      var r2 = CREC2["OFF|" + d.team + "|" + oc.name];
      var t2 = "<strong>" + esc(d.team) + " play-caller " + esc(oc.name) + ":</strong> ";
      if (r2) t2 += fnum(r2.points_pg) + " points/game (league " + fnum(r2.league_points_pg) + "), " +
        fnum(r2.pass_yds_pg, 0) + " pass yds and " + fnum(r2.rush_yds_pg, 0) + " rush yds per game (league " +
        fnum(r2.league_pass_yds_pg, 0) + " / " + fnum(r2.league_rush_yds_pg, 0) + "), " + gamesWord(num(r2.games)) + smallChip(num(r2.games));
      else t2 += "no games on record";
      var ca2 = CREC2["OFF|ALL|" + oc.name], career2 = "";
      if (ca2) career2 = "Career since 2022 across all his teams: " + fnum(ca2.points_pg) + " points/game (league " + fnum(ca2.league_points_pg) + "), " + gamesWord(num(ca2.games)) + smallChip(num(ca2.games));
      out += "<div class=\"sec\">" + t2 + note(oc) + (career2 ? "<div class=\"muted\">" + career2 + "</div>" : "") + "</div>";
    }
    return out;
  }

  var original = detailsHTML;
  detailsHTML = function (d) {
    var h = original(d);
    if (!h || !d.game || d.pos === "DEF") return h;
    h = h.replace(/<div class="muted">Head coach only for now[^<]*<\/div>/, "");
    var extra = "";
    try {
      extra = STINTS2.length ? coordHTML(d) : '<div class="sec muted">Coordinator data did not load (check coordinators.csv in the data folder).</div>';
    } catch (e) { extra = ""; }
    var marker = h.indexOf('<div class="sec"><strong>Under this game');
    if (marker === -1) marker = h.lastIndexOf("</details>");
    return h.slice(0, marker) + extra + h.slice(marker);
  };
})();

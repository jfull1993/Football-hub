/* Projected stat lines for the matchup pages. Reads data/props.csv and data/props_b.csv (the weekly projection model).
   Nothing breaks if those files are missing; the Projected column just shows a dash. */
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
  return { load: load, txt: txt };
})();

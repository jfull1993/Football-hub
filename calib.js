/* Honest chances. Loads data/calibration.csv (made by "Recalibrate the models") and gives every page one function to turn a model's raw chance into
   an honest one. The raw models were about 5 times too confident: a "76% Over" really hit about 52% of the time.
     HubCal.anchor(model, stat, modelChance, bookChance)   start from the sportsbook's chance and keep only the part of the model that has earned it
     HubCal.shrink(model, stat, modelChance)               when there is no sportsbook chance, pull the model toward 50% by the amount it was overconfident
     HubCal.ready                                           a promise that resolves once the numbers have loaded
   Chances are numbers between 0 and 1. If the numbers are missing, or the model or stat has none, the raw chance is returned unchanged.
   Switch to the raw numbers any time with localStorage hubRaw = "1". */
(function () {
  var T = {}, loaded = false;
  var EPS = 0.02;
  function lg(p) { p = Math.min(1 - EPS, Math.max(EPS, p)); return Math.log(p / (1 - p)); }
  function sg(z) { return 1 / (1 + Math.exp(-z)); }
  function n(v) { var x = parseFloat(v); return isNaN(x) ? null : x; }
  function useRaw() { try { return localStorage.getItem("hubRaw") === "1"; } catch (e) { return false; } }
  function row(model, stat) { return T[model + "|" + stat] || T[model + "|ALL"] || null; }
  function parse(txt) {
    var lines = txt.split(/\r?\n/).filter(function (l) { return l.trim(); });
    if (lines.length < 2) return;
    var head = lines[0].split(",");
    for (var i = 1; i < lines.length; i++) {
      var c = lines[i].split(","), o = {};
      head.forEach(function (h, k) { o[h] = c[k]; });
      T[o.model + "|" + o.stat] = { alpha: n(o.alpha), beta: n(o.beta), a: n(o.a), b: n(o.b), c: n(o.c) };
    }
    loaded = true;
  }
  var HubCal = {
    ready: fetch("data/calibration.csv?t=" + Date.now(), { cache: "no-store" }).then(function (r) { return r.ok ? r.text() : ""; }).then(parse).catch(function () {}),
    loaded: function () { return loaded; },
    anchor: function (model, stat, p, bookP) {
      var r = row(model, stat);
      if (useRaw() || !r || r.a === null || r.b === null || r.c === null || p === null || p === undefined || bookP === null || bookP === undefined || isNaN(p) || isNaN(bookP)) return p;
      var b = lg(bookP);
      return sg(r.a + r.b * b + r.c * (lg(p) - b));
    },
    shrink: function (model, stat, p) {
      var r = row(model, stat);
      if (useRaw() || !r || r.alpha === null || r.beta === null || p === null || p === undefined || isNaN(p)) return p;
      return sg(r.alpha + r.beta * lg(p));
    }
  };
  window.HubCal = HubCal;
})();

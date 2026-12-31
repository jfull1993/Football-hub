/* Shared by every page: the top menu, phone-friendly layout and the "Details" switch.
   Pages only need <script src="hub.js" defer></script> in their <head>. */
(function () {
  var PAGES = [["index.html", "Home"], ["g:bets", "Bets"], ["g:props", "Props"], ["players", "Players"], ["dashboard.html", "Dashboard"], ["report.html", "Report"]];
  /* menu tabs that hold several pages behind a View switch */
  var GROUPS = {
    bets: [["bets.html", "Bets"], ["weekly.html", "Weekly results"]],
    props: [["player.html", "Props"], ["projections.html", "Projections"], ["parlay.html", "Parlays"]]
  };
  var POS = [["matchups.html", "QB"], ["matchups_rb.html", "RB"], ["matchups_wr.html", "WR"], ["matchups_te.html", "TE"], ["matchups_ol.html", "OL"], ["matchups_k.html", "K"]];
  var POSFILE = { QB: "matchups.html", RB: "matchups_rb.html", WR: "matchups_wr.html", TE: "matchups_te.html", OL: "matchups_ol.html", K: "matchups_k.html" };
  var GRADEKEY = { QB: "QB", RB: "RB", WR: "WR", TE: "TE", OL: "OLU", K: "K" }, GRADEPOS = { QB: "QB", RB: "RB", WR: "WR", TE: "TE", OLU: "OL", OLP: "OL", K: "K" };
  var CSS = [
    ".hubnav{position:sticky;top:0;z-index:50;display:flex;align-items:center;gap:4px;overflow-x:auto;padding:8px 12px;background:var(--card);border-bottom:1px solid var(--line);-webkit-overflow-scrolling:touch}",
    ".hubnav a{flex:0 0 auto;padding:8px 14px;border-radius:999px;text-decoration:none;font-weight:600;font-size:14px;color:var(--muted);white-space:nowrap}",
    ".hubnav a:hover{background:var(--gr-bg)}",
    ".hubnav a.here{background:var(--accent);color:var(--bg)}",
    ".hubnav .hubsp{flex:1 1 auto}",
    ".hubnav button.hubadv{flex:0 0 auto;min-height:34px;padding:4px 12px;font-size:13px;background:var(--card);color:var(--accent);border:1px solid var(--line);border-radius:999px;font-weight:600;cursor:pointer}",
    ".hubnav button.hubadv[hidden]{display:none}",
    "body:not(.show-adv) .adv{display:none !important}",
    ".hubtip{font-size:13px;color:var(--muted)}",
    ".hubnav button.hubref{flex:0 0 auto;min-height:34px;padding:4px 12px;font-size:13px;background:var(--card);color:var(--accent);border:1px solid var(--line);border-radius:999px;font-weight:600;cursor:pointer}",
    ".hubstamp{font-size:12.5px;color:var(--muted)}",
    ".hubstamp.old{color:var(--out)}",
    ".hubwin{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px}",
    ".hubwin .wl{font-size:13px;font-weight:600;color:var(--muted);margin-right:2px}",
    ".hubwin button{min-height:34px;padding:4px 12px;font-size:13px;background:var(--card);color:var(--accent);border:1px solid var(--line);border-radius:999px;font-weight:600;cursor:pointer}",
    ".hubwin button[aria-pressed=true]{background:var(--accent);color:var(--bg);border-color:var(--accent)}",
    ".hubwin .wn{flex-basis:100%;font-size:12.5px;color:var(--muted)}",
    ".hubpos{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px}",
    ".hubpos .wl{font-size:13px;font-weight:600;color:var(--muted);margin-right:2px}",
    ".hubpos a{display:inline-flex;align-items:center;min-height:38px;padding:4px 16px;font-size:14px;background:var(--card);color:var(--accent);border:1px solid var(--line);border-radius:999px;font-weight:600;text-decoration:none}",
    ".hubpos a.here{background:var(--accent);color:var(--bg);border-color:var(--accent)}",
    ".hubnote{padding:12px 14px;border-radius:10px;background:var(--q-bg);color:var(--q);font-size:14px;line-height:1.4}",
    "@media (max-width:640px){",
    "  .wrap{padding:12px 12px 56px !important;gap:14px !important}",
    "  h1{font-size:24px !important}",
    "  button,select,input{min-height:44px}",
    "  button.sm{min-height:36px !important}",
    "  .controls{gap:8px !important}",
    "  .hubnav a{padding:10px 14px}",
    "  .hubnav{flex-wrap:wrap;overflow-x:visible;row-gap:6px}",
    "  .hubnav a{padding:10px 12px}",
    "  .hubnav .hubsp{display:none}",
    "  .hubnav button.hubref{margin-left:auto}",
    "  table.stack,table.stack tbody{display:block}",
    "  table.stack thead{display:none}",
    "  table.stack tr{display:block;border:1px solid var(--line);border-radius:10px;margin:0 0 10px;padding:6px 10px}",
    "  table.stack td{display:flex;justify-content:space-between;align-items:baseline;gap:12px;border:0 !important;padding:4px 0 !important;text-align:right}",
    "  table.stack td::before{content:attr(data-label);flex:0 0 auto;color:var(--muted);font-size:12px;font-weight:600;text-align:left}",
    "  table.stack td:first-child{display:block;text-align:left;font-size:15px;padding-bottom:6px !important}",
    "  table.stack td:first-child::before{content:none}",
    "}"
  ].join("\n");

  function ls(k, v) {
    try { if (v === undefined) return localStorage.getItem(k) || ""; localStorage.setItem(k, v); } catch (e) { return ""; }
  }
  function ready(fn) { if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn); else fn(); }

  ready(function () {
    var st = document.createElement("style");
    st.textContent = CSS;
    document.head.appendChild(st);

    var here = (location.pathname.split("/").pop() || "index.html").toLowerCase();
    var nav = document.createElement("nav");
    nav.className = "hubnav";
    nav.setAttribute("aria-label", "Main menu");
    var onMatch = /^matchups(_[a-z]+)?\.html$/.test(here), onGrades = here === "grades.html", onPlayers = onMatch || onGrades;
    var posNames = {};
    POS.forEach(function (q) { posNames[q[0]] = q[1]; });
    if (onMatch) ls("hubPos", posNames[here]);
    if (onPlayers) ls("hubView", onMatch ? "matchups" : "grades");
    function matchHref() { return POSFILE[ls("hubPos")] || "matchups.html"; }
    var grp = "";
    Object.keys(GROUPS).forEach(function (g) { if (GROUPS[g].some(function (v) { return v[0] === here; })) grp = g; });
    if (grp) ls("hubView_" + grp, here);
    function groupHref(g) {
      var last = ls("hubView_" + g);
      return GROUPS[g].some(function (v) { return v[0] === last; }) ? last : GROUPS[g][0][0];
    }
    nav.innerHTML = PAGES.map(function (p) {
      var isG = p[0].indexOf("g:") === 0, g = isG ? p[0].slice(2) : "";
      var href = p[0] === "players" ? (ls("hubView") === "matchups" ? matchHref() : "grades.html") : isG ? groupHref(g) : p[0];
      var on = p[0] === "players" ? onPlayers : isG ? grp === g : p[0] === here;
      return '<a href="' + href + '"' + (on ? ' class="here" aria-current="page"' : "") + ">" + p[1] + "</a>";
    }).join("") + '<span class="hubsp"></span><button class="hubref" type="button" title="Get the newest data">Refresh</button><button class="hubadv" hidden type="button"></button>';
    document.body.insertBefore(nav, document.body.firstChild);

    /* ---- Players: one tab for Grades and Matchups, with a View switch and one shared position ---- */
    if (onPlayers) {
      var mh = document.querySelector(".wrap");
      if (mh) {
        var vbar = document.createElement("div");
        vbar.className = "hubpos";
        vbar.innerHTML = '<span class="wl">View:</span><a href="grades.html"' + (onGrades ? ' class="here" aria-current="page"' : "") + '>Grades</a><a id="hubvm" href="' + matchHref() + '"' + (onMatch ? ' class="here" aria-current="page"' : "") + ">Matchups</a>";
        var top = mh.firstElementChild;
        if (top) {
          var h = top.querySelector("h1");
          if (h && h.textContent.trim() === "Matchups") h.textContent = "Quarterback matchups";
          var m1 = top.querySelector(".muted");
          Array.prototype.slice.call(m1 ? m1.childNodes : []).forEach(function (n) {
            if (n.nodeType === 1 && n.tagName === "A" && /^(matchups[a-z_]*|grades)\.html/.test(n.getAttribute("href") || "")) n.remove();
            else if (n.nodeType === 3 && /^[\s\u00b7]*$/.test(n.textContent) && n.textContent.indexOf("\u00b7") >= 0) n.remove();
          });
          top.parentNode.insertBefore(vbar, top);
        } else mh.insertBefore(vbar, mh.firstChild);
        if (onMatch) {
          var bar = document.createElement("div");
          bar.className = "hubpos";
          bar.innerHTML = '<span class="wl">Position:</span>' + POS.map(function (q) {
            return '<a href="' + q[0] + '"' + (q[0] === here ? ' class="here" aria-current="page"' : "") + ">" + q[1] + "</a>";
          }).join("");
          vbar.parentNode.insertBefore(bar, vbar.nextSibling);
        }
      }
      /* Grades page: keep the position chips and the Matchups link in step with the shared position */
      var chips = document.getElementById("chips"), applied = false;
      if (onGrades && chips) {
        var syncPos = function () {
          var on = chips.querySelector('button[aria-pressed="true"]'), cur = on ? on.getAttribute("data-pos") : "";
          if (!cur) return;
          var want = GRADEKEY[ls("hubPos")];
          if (!applied) {
            applied = true;
            if (want && want !== cur) {
              var b = chips.querySelector('button[data-pos="' + want + '"]');
              if (b && !b.disabled) { b.click(); return; }
            }
          }
          if (GRADEPOS[cur]) ls("hubPos", GRADEPOS[cur]);
          var vm = document.getElementById("hubvm");
          if (vm) vm.setAttribute("href", matchHref());
        };
        new MutationObserver(syncPos).observe(chips, { childList: true, subtree: true, attributes: true });
        syncPos();
      }
    }

    var btn = nav.querySelector(".hubadv");
    function setAdv(on) {
      document.body.classList.toggle("show-adv", on);
      btn.textContent = on ? "Details: on" : "Details: off";
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    }
    setAdv(ls("hubAdv") === "1");
    btn.addEventListener("click", function () {
      var on = !document.body.classList.contains("show-adv");
      ls("hubAdv", on ? "1" : "0");
      setAdv(on);
    });

    function refresh() {
      btn.hidden = !document.querySelector(".adv");
      var tables = document.querySelectorAll("table.stack");
      for (var t = 0; t < tables.length; t++) {
        var heads = Array.prototype.map.call(tables[t].querySelectorAll("thead th"), function (th) { return th.textContent.trim(); });
        var rows = tables[t].querySelectorAll("tbody tr");
        for (var r = 0; r < rows.length; r++) {
          var cells = rows[r].children;
          for (var c = 0; c < cells.length; c++) if (!cells[c].hasAttribute("data-label") && heads[c]) cells[c].setAttribute("data-label", heads[c]);
        }
      }
    }
    var queued = false;
    new MutationObserver(function () {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; refresh(); });
    }).observe(document.body, { childList: true, subtree: true });
    refresh();

    /* ---- Refresh button: clears saved copies and reloads ---- */
    var rb = nav.querySelector(".hubref");
    rb.addEventListener("click", function () {
      rb.textContent = "Refreshing...";
      rb.disabled = true;
      var done = function () { location.reload(); };
      var p = [];
      try { if (window.caches) p.push(caches.keys().then(function (ks) { return Promise.all(ks.map(function (k) { return caches.delete(k); })); })); } catch (e) {}
      try { if (navigator.serviceWorker) p.push(navigator.serviceWorker.getRegistrations().then(function (rs) { return Promise.all(rs.map(function (r) { return r.update(); })); })); } catch (e) {}
      Promise.all(p).then(done, done);
      setTimeout(done, 2500);
    });

    /* ---- "Data updated" stamp and plain "no data yet" notes ---- */
    var KEY = {
      "bets.html": [["Projections", "props.csv"], ["Sportsbook lines", "book_props.csv"]],
      "parlay.html": [["Projections", "props.csv"], ["Sportsbook lines", "book_props.csv"]],
      "player.html": [["Projections", "props.csv"], ["Sportsbook lines", "book_props.csv"]],
      "lineup.html": [["Injuries", "injuries_latest.csv"], ["Schedule", "games_upcoming.csv"]]
    };
    function ago(d) {
      var m = Math.round((Date.now() - d.getTime()) / 60000);
      if (m < 2) return "just now";
      if (m < 90) return m + " min ago";
      var h = Math.round(m / 60);
      if (h < 48) return h + " hr ago";
      return Math.round(h / 24) + " days ago";
    }
    function csvRows(txt) {
      var rows = [], row = [], cur = "", q = false, i, ch;
      for (i = 0; i < txt.length; i++) {
        ch = txt[i];
        if (q) { if (ch === '"') { if (txt[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += ch; }
        else if (ch === '"') q = true;
        else if (ch === ",") { row.push(cur); cur = ""; }
        else if (ch === "\n") { row.push(cur); rows.push(row); row = []; cur = ""; }
        else if (ch !== "\r") cur += ch;
      }
      if (cur || row.length) { row.push(cur); rows.push(row); }
      return rows.filter(function (r) { return r.length > 1 || (r[0] || "").trim(); });
    }
    function getCsv(f) {
      return fetch("data/" + f + "?t=" + Date.now(), { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("x");
        var lm = r.headers.get("last-modified");
        return r.text().then(function (t) { return { rows: csvRows(t), mod: lm ? new Date(lm) : null }; });
      });
    }
    var host = document.querySelector(".wrap");
    var list = KEY[here];
    if (host && list) {
      var stamp = document.createElement("div");
      stamp.className = "hubstamp";
      host.insertBefore(stamp, host.firstChild);
      var parts = [], old = false, pending = list.length;
      list.forEach(function (it, idx) {
        getCsv(it[1]).then(function (d) {
          if (d.mod && !isNaN(d.mod)) {
            parts[idx] = it[0] + " updated " + ago(d.mod);
            if (Date.now() - d.mod.getTime() > 36 * 3600000 && it[0] === "Sportsbook lines") old = true;
          }
        }, function () {}).then(function () {
          if (--pending === 0) {
            stamp.textContent = parts.filter(Boolean).join(" \u00b7 ");
            if (old) stamp.classList.add("old");
            if (!stamp.textContent) stamp.remove();
          }
        });
      });
    }
    /* ---- Tabs that hold several pages: a View switch at the top ---- */
    if (host && grp) {
      var gbar = document.createElement("div");
      gbar.className = "hubpos";
      gbar.innerHTML = '<span class="wl">View:</span>' + GROUPS[grp].map(function (v) {
        return '<a href="' + v[0] + '"' + (v[0] === here ? ' class="here" aria-current="page"' : "") + ">" + v[1] + "</a>";
      }).join("");
      host.insertBefore(gbar, host.firstChild);
    }
    if (host && (here === "bets.html" || here === "parlay.html" || here === "player.html")) {
      function note(msg) {
        var n = document.createElement("div");
        n.className = "hubnote";
        n.textContent = msg;
        var after = host.querySelector(".hubstamp");
        host.insertBefore(n, after ? after.nextSibling : host.firstChild);
      }
      getCsv("games_upcoming.csv").then(function (g) {
        if (g.rows.length < 2) { note("No upcoming games in the data right now. New games appear here once the schedule updates."); return null; }
        return getCsv("book_props.csv").then(function (b) {
          var hdr = b.rows[0] || [], ci = hdr.indexOf("commence_time"), live = 0, i, t;
          if (b.rows.length < 2) { note("No sportsbook lines yet. Lines come out about 90 minutes before kickoff, so check back then. Projections still work without them."); return; }
          if (ci >= 0) {
            for (i = 1; i < b.rows.length; i++) { t = Date.parse(b.rows[i][ci]); if (isNaN(t) || t > Date.now()) live++; }
            if (!live) note("The games with lines have already started, so their lines are gone. New lines show up about 90 minutes before the next kickoff.");
          }
        });
      }).catch(function () {});
    }

    /* ---- Game window picker: show only games in chosen kickoff slots (Eastern time) ---- */
    var SLOT = {}, SLOTS = [], WSEL = [];
    try { WSEL = JSON.parse(ls("hubWindow") || "[]"); if (!Array.isArray(WSEL)) WSEL = []; } catch (e) { WSEL = []; }
    function winActive() {
      if (!WSEL.length) return false;
      for (var i = 0; i < WSEL.length; i++) if (SLOTS.some(function (s) { return s.key === WSEL[i]; })) return true;
      return false;
    }
    window.hubOK = function (gid) {
      if (!winActive()) return true;
      var k = SLOT[gid];
      return k === undefined ? true : WSEL.indexOf(k) >= 0;
    };
    function slotLabel(key) {
      var p = key.split(" "), t = (p[1] || "").split(":"), h = +t[0], m = t[1] || "00";
      if (isNaN(h)) return key;
      return p[0] + " " + (h % 12 || 12) + ":" + m + " " + (h >= 12 ? "PM" : "AM");
    }
    if (host && (here === "index.html" || here === "bets.html" || here === "parlay.html")) {
      getCsv("games_upcoming.csv").then(function (g) {
        var hdr = g.rows[0] || [], gi = hdr.indexOf("game_id"), di = hdr.indexOf("gameday"), ti = hdr.indexOf("gametime"), seen = {}, i, r, d, key, wd;
        var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
        if (gi < 0 || di < 0 || ti < 0) return;
        for (i = 1; i < g.rows.length; i++) {
          r = g.rows[i]; d = new Date(r[di] + "T12:00:00");
          if (isNaN(d) || !r[ti]) continue;
          wd = DAYS[d.getDay()]; key = wd + " " + r[ti].slice(0, 5);
          SLOT[r[gi]] = key;
          if (!seen[key]) { seen[key] = 1; SLOTS.push({ key: key, sort: r[di] + " " + r[ti] }); }
        }
        SLOTS.sort(function (a, b) { return a.sort < b.sort ? -1 : 1; });
        if (SLOTS.length < 2) return;
        var box = document.createElement("div");
        box.className = "hubwin";
        var h1 = host.querySelector("h1"), anchor = h1 ? (h1.nextElementSibling || h1) : host.firstChild;
        anchor.parentNode.insertBefore(box, anchor.nextSibling);
        function draw() {
          var act = winActive(), html = '<span class="wl">Game window (ET):</span><button type="button" data-all aria-pressed="' + (!act) + '">All games</button>';
          SLOTS.forEach(function (s) {
            html += '<button type="button" data-k="' + s.key + '" aria-pressed="' + (act && WSEL.indexOf(s.key) >= 0) + '">' + slotLabel(s.key) + "</button>";
          });
          if (WSEL.length && !act) html += '<div class="wn">Your saved window has no games this week, so all games are showing.</div>';
          else if (act) html += '<div class="wn">Showing only games in the selected kickoff windows. Tap more than one to combine them.</div>';
          box.innerHTML = html;
        }
        box.addEventListener("click", function (ev) {
          var t = ev.target;
          if (!t || !t.tagName || t.tagName !== "BUTTON") return;
          if (t.hasAttribute("data-all")) WSEL = [];
          else {
            var k = t.getAttribute("data-k"), at = WSEL.indexOf(k);
            if (!winActive()) WSEL = [];
            if (at >= 0 && winActive()) WSEL.splice(WSEL.indexOf(k), 1); else if (WSEL.indexOf(k) < 0) WSEL.push(k);
          }
          ls("hubWindow", JSON.stringify(WSEL));
          draw();
          document.dispatchEvent(new Event("hubwindow"));
        });
        draw();
        if (winActive()) document.dispatchEvent(new Event("hubwindow"));
      }).catch(function () {});
    }

    /* ---- Installable phone app (PWA) ---- */
    function addTag(tag, attrs) {
      var el = document.createElement(tag);
      for (var k in attrs) el.setAttribute(k, attrs[k]);
      document.head.appendChild(el);
      return el;
    }
    try {
      if (!document.querySelector('link[rel="manifest"]')) addTag("link", { rel: "manifest", href: "manifest.webmanifest" });
      addTag("meta", { name: "theme-color", content: "#1f6f4a" });
      addTag("meta", { name: "apple-mobile-web-app-capable", content: "yes" });
      addTag("meta", { name: "mobile-web-app-capable", content: "yes" });
      addTag("meta", { name: "apple-mobile-web-app-title", content: "Football Hub" });
      addTag("meta", { name: "apple-mobile-web-app-status-bar-style", content: "default" });
      var cv = document.createElement("canvas");
      cv.width = cv.height = 180;
      var cx = cv.getContext("2d");
      cx.fillStyle = "#1f6f4a"; cx.fillRect(0, 0, 180, 180);
      cx.translate(90, 90); cx.rotate(-35 * Math.PI / 180);
      cx.fillStyle = "#8a4b24"; cx.beginPath(); cx.ellipse(0, 0, 60, 37, 0, 0, 2 * Math.PI); cx.fill();
      cx.strokeStyle = "#fff"; cx.lineWidth = 5; cx.lineCap = "round";
      cx.beginPath(); cx.moveTo(0, -30); cx.lineTo(0, 30); cx.moveTo(-14, -18); cx.lineTo(14, -18); cx.moveTo(-14, 0); cx.lineTo(14, 0); cx.moveTo(-14, 18); cx.lineTo(14, 18); cx.stroke();
      addTag("link", { rel: "apple-touch-icon", href: cv.toDataURL("image/png") });
    } catch (e) {}
    if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
      navigator.serviceWorker.register("sw.js").catch(function () {});
    }
    var deferred = null;
    window.addEventListener("beforeinstallprompt", function (ev) {
      ev.preventDefault();
      deferred = ev;
      var b = document.createElement("button");
      b.className = "hubadv";
      b.type = "button";
      b.textContent = "Install app";
      b.addEventListener("click", function () { deferred.prompt(); b.remove(); });
      nav.appendChild(b);
    });
  });
})();

/* Bets page only: adds the referee (when the schedule data lists one) and that referee's penalty history to the top of
   each game's "Teams, coaches and defenses" box. Nothing changes if the data files are missing. */
(function () {
  if (!/bets\.html$/.test(location.pathname)) return;
  function parse(text) {
    var rows = [], row = [], f = "", q = false, i, c;
    for (i = 0; i < text.length; i++) {
      c = text[i];
      if (q) {
        if (c === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else { q = false; } } else { f += c; }
      } else if (c === '"') { q = true; }
      else if (c === ",") { row.push(f); f = ""; }
      else if (c === "\n") { row.push(f); rows.push(row); row = []; f = ""; }
      else if (c !== "\r") { f += c; }
    }
    if (f !== "" || row.length) { row.push(f); rows.push(row); }
    var head = rows.shift() || [];
    return rows.filter(function (r) { return r.length > 1 || r[0]; }).map(function (r) {
      var o = {};
      head.forEach(function (h, k) { o[h] = r[k] === undefined ? "" : r[k]; });
      return o;
    });
  }
  function load(f) {
    return fetch("data/" + f + "?t=" + Date.now(), { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("x");
      return r.text();
    }).then(parse);
  }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function n(v) { var x = Number(v); return v === "" || v === undefined || isNaN(x) ? 0 : x; }
  function r1(x) { return String(Math.round(x * 10) / 10); }
  function sg(x) { x = Math.round(x * 10) / 10; return (x >= 0 ? "+" : "") + x; }

  var KEYS = ["flags", "def_hold", "off_hold", "dpi"];
  var UP = {}, BYKEY = {}, BYTEAMS = {}, STAT = {}, LG = { n: 0 }, READY = false;
  KEYS.forEach(function (k) { LG[k] = 0; });

  function build(up, games, pens) {
    up.forEach(function (g) { UP[g.game_id] = g; });
    var byId = {};
    pens.forEach(function (r) { (byId[r.game_id] = byId[r.game_id] || []).push(r); });
    games.forEach(function (g) {
      var played = g.home_score !== "" && g.away_score !== "";
      BYKEY[g.gameday + "|" + g.away + "|" + g.home] = g.referee || "";
      if (!played) BYTEAMS[g.away + "|" + g.home] = g.referee || "";
      var rows = byId[g.game_id];
      if (!rows || rows.length < 2) return;
      var tot = {};
      KEYS.forEach(function (k) { tot[k] = rows.reduce(function (a, r) { return a + n(r[k]); }, 0); });
      LG.n++;
      KEYS.forEach(function (k) { LG[k] += tot[k]; });
      if (!g.referee) return;
      var s = STAT[g.referee] = STAT[g.referee] || { n: 0, flags: 0, def_hold: 0, off_hold: 0, dpi: 0 };
      s.n++;
      KEYS.forEach(function (k) { s[k] += tot[k]; });
    });
    READY = games.length > 0;
  }
  function lineFor(id) {
    var g = UP[id];
    if (!g || !READY) return "";
    var key = g.gameday + "|" + g.away_team + "|" + g.home_team;
    var ref = key in BYKEY ? BYKEY[key] : (g.away_team + "|" + g.home_team) in BYTEAMS ? BYTEAMS[g.away_team + "|" + g.home_team] : null;
    if (ref === null) return "";
    if (!ref) return "<strong>Referee:</strong> not posted yet in the free schedule data";
    var s = STAT[ref];
    if (!s || s.n < 3 || !LG.n) return "<strong>Referee:</strong> " + esc(ref) + " (not enough penalty history yet)";
    function part(label, k) { var v = s[k] / s.n; return label + " " + r1(v) + " (" + sg(v - LG[k] / LG.n) + ")"; }
    return "<strong>Referee:</strong> " + esc(ref) + " &middot; last 5 seasons, " + s.n + " games, per game (difference from league average): " +
      [part("flags", "flags"), part("defensive holding", "def_hold"), part("offensive holding", "off_hold"), part("defensive pass interference", "dpi")].join(" &middot; ");
  }
  function paint() {
    if (!READY) return;
    var boxes = document.querySelectorAll('details[data-k^="t|"]');
    for (var i = 0; i < boxes.length; i++) {
      var d = boxes[i], inner = d.querySelector(".in");
      if (!inner || inner.querySelector(".hubrefline")) continue;
      var html = lineFor(d.getAttribute("data-k").slice(2));
      if (!html) continue;
      var div = document.createElement("div");
      div.className = "hubrefline";
      div.style.marginBottom = "10px";
      div.innerHTML = html;
      inner.insertBefore(div, inner.firstChild);
    }
  }
  function start() {
    Promise.all([load("games_upcoming.csv"), load("dash_games.csv"), load("dash_penalties.csv").catch(function () { return []; })]).then(function (r) {
      build(r[0], r[1], r[2]);
      paint();
    }).catch(function () {});
    if (window.MutationObserver) new MutationObserver(paint).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();

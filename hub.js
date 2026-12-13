/* Shared by every page: the top menu, phone-friendly layout and the "Details" switch.
   Pages only need <script src="hub.js" defer></script> in their <head>. */
(function () {
  var PAGES = [["index.html", "Home"], ["lineup.html", "My lineup"], ["bets.html", "Bets"], ["parlay.html", "Parlays"], ["player.html", "Props"]];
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
    "@media (max-width:640px){",
    "  .wrap{padding:12px 12px 56px !important;gap:14px !important}",
    "  h1{font-size:24px !important}",
    "  button,select,input{min-height:44px}",
    "  button.sm{min-height:36px !important}",
    "  .controls{gap:8px !important}",
    "  .hubnav a{padding:10px 14px}",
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
    nav.innerHTML = PAGES.map(function (p) {
      return '<a href="' + p[0] + '"' + (p[0] === here ? ' class="here" aria-current="page"' : "") + ">" + p[1] + "</a>";
    }).join("") + '<span class="hubsp"></span><button class="hubadv" hidden type="button"></button>';
    document.body.insertBefore(nav, document.body.firstChild);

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

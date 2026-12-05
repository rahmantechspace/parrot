/* Parrot website. No libraries, no tracking, no requests to anyone.
   The page is complete without this file: it adds the typing demo, the theme switch and the notch. */
(function () {
  "use strict";
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var $ = function (id) { return document.getElementById(id); };

  /* ---------------------------------------------------------------- theme */
  var root = document.documentElement;
  var themeButton = $("theme");
  if (themeButton) {
    themeButton.addEventListener("click", function () {
      var dark = root.getAttribute("data-theme")
        ? root.getAttribute("data-theme") === "dark"
        : window.matchMedia("(prefers-color-scheme: dark)").matches;
      var next = dark ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem("parrot-theme", next); } catch (e) { /* private mode: not remembered */ }
    });
  }

  /* ---------------------------------------------------------------- nav line once the page has moved */
  var nav = document.querySelector(".nav");
  if (nav) {
    var onScroll = function () { nav.classList.toggle("scrolled", window.scrollY > 8); };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  /* ---------------------------------------------------------------- which computer is this */
  var platform = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "";
  var isWindows = /win/i.test(platform);
  var isMac = /mac/i.test(platform) && !/iphone|ipad/i.test(navigator.userAgent);
  if (isWindows) {
    document.querySelectorAll("[data-download-label]").forEach(function (n) { n.textContent = "Download for Windows"; });
    document.querySelectorAll("[data-download-other]").forEach(function (n) { n.textContent = "Get it for Mac"; });
    document.querySelectorAll("[data-keys]").forEach(function (n) { n.innerHTML = "<kbd>Ctrl</kbd><kbd>Space</kbd>"; });
    document.querySelectorAll("[data-cmd-key]").forEach(function (n) { n.textContent = "Shift"; });
    document.querySelectorAll("[data-keys-note]").forEach(function (n) {
      n.textContent = "On a Mac: Control + Shift + Space, and add Option for an instruction.";
    });
  } else if (!isMac) {
    document.querySelectorAll("[data-download-label]").forEach(function (n) { n.textContent = "Download Parrot"; });
    document.querySelectorAll("[data-download-other]").forEach(function (n) { n.textContent = "See all downloads"; });
  }

  /* ---------------------------------------------------------------- the demo
     Each example is what Parrot really does with that sentence in that app. */
  var examples = [
    { title: "Mail · New message", pill: "Email style",
      said: "um hey team what the hell is going on, the customer called again, the login page is broken, can someone fix it today",
      typed: "Hi team,\n\nThe customer has called again about the login page, which is not working. Could someone please look into it today?\n\nBest regards,\nAsha",
      note: "In mail apps the tone is always professional. The point stays, the heat goes." },
    { title: "Slack · #launch", pill: "Messaging style",
      said: "um so the meeting is at five no wait six tomorrow and uh bring the report",
      typed: "The meeting is at 6 tomorrow, and please bring the report.",
      note: "Fillers removed, and the correction you made mid-sentence is the one that counts." },
    { title: "WhatsApp · Ravi", pill: "English letters",
      said: "सर, what happened sir, आपको कितनी बार कॉल कर रहे हैं, आप फोन ही नहीं उठा रहे हो",
      typed: "Sir, what happened? Aapko kitni baar call kar rahe hain, aap phone hi nahi utha rahe ho.",
      note: "Hindi stays Hindi and English stays English, written the way people type it. Nothing is translated." },
    { title: "Notes · Plan", pill: "Change it",
      before: "Let's meet on Tuesday at 3 to go through the plan.",
      said: "change it to Friday",
      typed: "Let's meet on <ins>Friday</ins> at 3 to go through the plan.",
      note: "Said right after dictating. Parrot rewrites what it just typed, in place, with nothing selected." },
    { title: "Mail · Reply", pill: "On your selection",
      before: "The site is slow and logins fail for valid accounts. Rahul, can you check today? We promised an update by 5 pm.",
      said: "rewrite this with action items",
      typed: "The site is slow and logins fail for valid accounts.\n\nAction items:\n- Rahul: look into both issues today\n- Send the customer an update by 5 pm",
      note: "An instruction on selected text. Every name, time and request in your text is kept." }
  ];

  var demo = $("demo"), saidEl = $("said"), typedEl = $("typed"), titleEl = $("win-title"), pillEl = $("win-pill"),
      noteEl = $("demo-note");
  var tabs = demo ? Array.prototype.slice.call(demo.querySelectorAll('[role="tab"]')) : [];
  var run = 0, current = 0, touched = false, cycle = null;

  function plain(html) { return html.replace(/<[^>]+>/g, ""); }

  function show(i, animate) {
    var ex = examples[i], mine = ++run;
    current = i;
    tabs.forEach(function (t, n) { t.setAttribute("aria-selected", n === i ? "true" : "false"); });
    titleEl.textContent = ex.title; pillEl.textContent = ex.pill; noteEl.textContent = ex.note;
    typedEl.classList.remove("typing"); demo.classList.remove("listening");
    if (!animate || reduce) { saidEl.textContent = ex.said; typedEl.innerHTML = ex.typed; return; }

    typedEl.textContent = ex.before || "";
    saidEl.textContent = "";
    demo.classList.add("listening");
    var words = ex.said.split(" "), w = 0;
    (function speak() {
      if (mine !== run) return;
      if (w < words.length) { saidEl.textContent += (w ? " " : "") + words[w++]; setTimeout(speak, 85); return; }
      demo.classList.remove("listening");
      setTimeout(write, 420);
    })();
    function write() {
      if (mine !== run) return;
      var text = plain(ex.typed), c = 0;
      typedEl.textContent = ""; typedEl.classList.add("typing");
      (function type() {
        if (mine !== run) return;
        if (c < text.length) { c += 2; typedEl.textContent = text.slice(0, c); setTimeout(type, 16); return; }
        typedEl.innerHTML = ex.typed; typedEl.classList.remove("typing");
      })();
    }
  }

  if (demo) {
    tabs.forEach(function (t, n) {
      t.addEventListener("click", function () { touched = true; clearInterval(cycle); show(n, true); });
      t.addEventListener("keydown", function (e) {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        var to = (n + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
        tabs[to].focus(); tabs[to].click();
      });
    });
    // the first example is already on the page, finished. The tour starts a little later and stops for good
    // as soon as someone picks an example themselves.
    if (!reduce) {
      setTimeout(function () {
        if (touched) return;
        show(1, true);
        cycle = setInterval(function () {
          if (touched || document.hidden) return;
          show((current + 1) % examples.length, true);
        }, 9000);
      }, 4200);
    }
  }

  /* ---------------------------------------------------------------- English letters or the language's own */
  var out = $("script-out");
  var scripts = {
    latin: "Sir, what happened? Aapko kitni baar call kar rahe hain, aap phone hi nahi utha rahe ho.",
    native: "Sir, what happened? आपको कितनी बार call कर रहे हैं, आप phone ही नहीं उठा रहे हो।"
  };
  document.querySelectorAll("[data-script]").forEach(function (b) {
    b.addEventListener("click", function () {
      document.querySelectorAll("[data-script]").forEach(function (o) { o.setAttribute("aria-pressed", o === b ? "true" : "false"); });
      out.textContent = scripts[b.getAttribute("data-script")];
    });
  });

  /* ---------------------------------------------------------------- the parrot on the page
     One bird for the whole site, as in the app. It perches on the hero window; when that has scrolled away, its
     nest slides in at the top corner. Every few seconds it flies over the page, eats seeds that land on the
     content, or catches a bug. It never takes a click, it goes home the moment you scroll, and for visitors
     who asked for reduced motion none of this starts: the bird stays where it is drawn. */
  var perch = document.querySelector(".perch");
  if (perch && !reduce) {
    var IMG = (document.currentScript && document.currentScript.src ? document.currentScript.src.replace(/app\.js.*$/, "") : "assets/") + "img/";
    var layer = document.createElement("div");
    layer.className = "roam"; layer.setAttribute("aria-hidden", "true");
    layer.innerHTML = '<div class="roost"><img class="nest-back" src="' + IMG + 'nest-back.png" alt=""><img class="nest-front" src="' +
      IMG + 'nest-front.png" alt=""></div><img class="flyer" alt=""><div class="roam-seeds"></div><img class="roam-bug" alt="">';
    document.body.appendChild(layer);
    var roost = layer.querySelector(".roost"), flyer = layer.querySelector(".flyer"), seedBox = layer.querySelector(".roam-seeds"),
        bugEl = layer.querySelector(".roam-bug"), sayEl = $("roam-say"), feedBtn = $("feed"), bugBtn = $("bugs"), restBtn = $("rest");
    var FRAMES = ["fly_up", "fly_mid", "fly_down", "fly_mid"], HEIGHT = { side: 1, happy: 1, peck: 0.62, fly_up: 1.02, fly_mid: 0.86, fly_down: 0.8 };
    ["side", "happy", "peck", "fly_up", "fly_mid", "fly_down"].forEach(function (n) { new Image().src = IMG + "parrot-" + n + ".webp"; });
    ["ladybird", "beetle"].forEach(function (k) { new Image().src = IMG + "bug-" + k + "-0.png"; new Image().src = IMG + "bug-" + k + "-1.png"; });

    // `trip` numbers each outing; an outing that finds the number has moved on stops where it is
    var cur = { x: 0, y: 0, size: 72, pose: "", dir: 1 }, trip = 0, busy = false, resting = false, timer = null, kind = 0;
    try { resting = localStorage.getItem("parrot-rest") === "1"; } catch (e) { /* not remembered */ }
    var small = function () { return window.innerWidth < 640 ? 52 : 70; };
    var draw = function () {
      flyer.style.left = cur.x + "px"; flyer.style.top = cur.y + "px";
      flyer.style.height = Math.round(cur.size * (HEIGHT[cur.pose] || 1)) + "px";
      flyer.style.setProperty("--dir", cur.dir);
    };
    var pose = function (name) { if (cur.pose !== name) { cur.pose = name; flyer.src = IMG + "parrot-" + name + ".webp"; } draw(); };
    var pause = function (ms, mine) { return new Promise(function (ok) { setTimeout(function () { ok(mine === trip); }, ms); }); };

    // where it lives right now: on the hero window while that is in view, otherwise in the nest at the corner
    var home = function () {
      var r = perch.getBoundingClientRect();
      if (r.width && r.top > 64 && r.bottom < window.innerHeight - 8) {
        return { x: r.left + r.width * 0.5, y: r.bottom - 2, size: r.height, hero: true };
      }
      var n = roost.getBoundingClientRect(), k = n.width / 108;
      return { x: window.innerWidth - (window.innerWidth < 640 ? 2 : 10) - 54 * k, y: (window.innerWidth < 640 ? 96 : 114) + 21 * k, size: small(), hero: false };
    };
    var settle = function () {
      var hm = home();
      cur.x = hm.x; cur.y = hm.y; cur.size = hm.size; cur.dir = hm.hero ? 1 : -1;
      flyer.classList.toggle("nested", !hm.hero);
      roost.classList.toggle("out", !hm.hero);
      pose("side");
      return hm;
    };
    var fly = function (to, mine) {
      var from = { x: cur.x, y: cur.y, size: cur.size }, far = Math.hypot(to.x - from.x, to.y - from.y);
      var dur = Math.max(520, Math.min(1700, far * 2.1)), arc = Math.min(70, far * 0.12), t0 = performance.now();
      flyer.classList.remove("nested");
      cur.dir = to.x >= from.x ? 1 : -1;
      return new Promise(function (done) {
        (function step(now) {
          if (mine !== trip) return done(false);
          var k = Math.min(1, (now - t0) / dur), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
          cur.x = from.x + (to.x - from.x) * e;
          cur.y = from.y + (to.y - from.y) * e - Math.sin(Math.PI * k) * arc;
          cur.size = from.size + ((to.size || from.size) - from.size) * e;
          pose(FRAMES[Math.floor((now - t0) / 95) % FRAMES.length]);            // the wings beat
          if (k < 1) requestAnimationFrame(step); else done(true);
        })(t0);
      });
    };
    var goHome = function (mine) {
      var hm = home();
      roost.classList.toggle("out", !hm.hero);
      return fly(hm, mine).then(function (ok) { if (ok) settle(); return ok; });
    };
    var peck = function (mine) {
      pose("peck");
      return pause(230, mine).then(function (ok) { if (ok) pose("side"); return pause(170, mine); });
    };
    var tell = function (text) { if (sayEl) sayEl.textContent = text; };
    var clear = function () { seedBox.innerHTML = ""; bugEl.style.display = "none"; };

    // somewhere to land: the top edge of a card or window that is on screen now, else the bottom of the window
    var ledge = function () {
      var all = document.querySelectorAll(".window, .cell, .case, .shot-main img, .ledger, .script, .roam-bar, .download, .lid-bar, .said");
      var fit = [], vh = window.innerHeight, vw = window.innerWidth;
      Array.prototype.forEach.call(all, function (el) {
        var r = el.getBoundingClientRect();
        if (r.width >= 220 && r.top > 150 && r.top < vh - 90 && r.left >= 0 && r.right <= vw + 2) fit.push(r);
      });
      if (!fit.length) return { y: vh - 4, left: vw * 0.18, right: vw * 0.82 };
      var r = fit[Math.floor(Math.random() * fit.length)];
      return { y: r.top, left: r.left + 18, right: r.right - 18 };
    };

    var lock = function (on) { busy = on; if (feedBtn) feedBtn.disabled = on; if (bugBtn) bugBtn.disabled = on; };
    var finish = function (mine) {
      return goHome(mine).then(function (ok) { if (ok) { clear(); lock(false); plan(); } });
    };

    var flyby = function () {
      var mine = ++trip; lock(true);
      var vw = window.innerWidth, vh = window.innerHeight, left = cur.x > vw / 2;
      var a = { x: left ? vw * 0.16 : vw * 0.84, y: vh * (0.3 + Math.random() * 0.3), size: small() };
      var b = { x: vw * (0.35 + Math.random() * 0.3), y: vh * (0.55 + Math.random() * 0.2), size: small() };
      tell("Just stretching its wings.");
      fly(a, mine).then(function (ok) { return ok && fly(b, mine); }).then(function (ok) { if (ok) finish(mine); });
    };

    var seeds = function () {
      var mine = ++trip; lock(true);
      var where = ledge(), n = 4 + Math.floor(Math.random() * 2), room = where.right - where.left;
      var start = where.left + Math.random() * Math.max(0, room - n * 34), list = [];
      clear();
      for (var i = 0; i < n; i++) {
        var seed = document.createElement("span"), x = start + i * 34 + (i % 2 ? 7 : -5);
        seed.style.left = x + "px"; seed.style.top = "-12px";
        seedBox.appendChild(seed); list.push({ el: seed, x: x });
      }
      tell("Seeds. It flies down and pecks them up, one by one.");
      requestAnimationFrame(function () { requestAnimationFrame(function () {
        list.forEach(function (sd, i) { sd.el.style.transitionDelay = (i * 70) + "ms"; sd.el.style.top = (where.y - 6) + "px"; });
      }); });
      var chain = pause(900, mine).then(function (ok) { return ok && fly({ x: list[0].x - 16, y: where.y, size: small() }, mine); });
      list.forEach(function (sd) {
        chain = chain.then(function (ok) {
          if (!ok) return false;
          cur.x = sd.x - 16; cur.dir = 1; pose("side");
          return peck(mine).then(function (still) { if (still) sd.el.classList.add("eaten"); return still; });
        });
      });
      chain.then(function (ok) { return ok && pause(350, mine); }).then(function (ok) { if (ok) finish(mine); });
    };

    var bug = function () {
      var mine = ++trip; lock(true);
      var where = ledge(), name = (kind++ % 2) ? "beetle" : "ladybird", frame = 0, right = Math.random() < 0.5;
      var from = right ? where.left : where.right, to = right ? Math.min(where.right, where.left + 300) : Math.max(where.left, where.right - 300);
      var span = 2400, t0 = performance.now();
      clear();
      bugEl.src = IMG + "bug-" + name + "-0.png"; bugEl.style.display = "block";
      bugEl.style.transform = "translate(-50%, -62%) scaleX(" + (right ? 1 : -1) + ")";
      bugEl.style.top = where.y + "px"; bugEl.style.left = from + "px";
      tell("A " + name + ". The parrot has seen it.");
      (function walk(now) {
        if (mine !== trip) return;
        var k = Math.min(1, (now - t0) / span);
        bugEl.style.left = (from + (to - from) * k) + "px";
        var f = Math.floor((now - t0) / 120) % 2;
        if (f !== frame) { frame = f; bugEl.src = IMG + "bug-" + name + "-" + f + ".png"; }
        if (k < 1) requestAnimationFrame(walk);
      })(t0);
      pause(span * 0.4, mine).then(function (ok) { return ok && fly({ x: to - (right ? 30 : -30), y: where.y, size: small() }, mine); })
        .then(function (ok) { return ok && pause(Math.max(0, t0 + span - performance.now()), mine); })
        .then(function (ok) { if (!ok) return false; cur.dir = right ? 1 : -1; return peck(mine); })
        .then(function (ok) { if (!ok) return false; bugEl.style.display = "none"; tell("Caught. It carries the catch home."); return pause(220, mine); })
        .then(function (ok) { return ok && goHome(mine); })
        .then(function (ok) { if (!ok) return false; pose("happy"); return pause(1200, mine); })
        .then(function (ok) { if (ok) { settle(); clear(); lock(false); plan(); } });
    };

    // what it does next, by itself: something every few seconds while the page is being looked at
    var plan = function (soon) {
      clearTimeout(timer);
      if (resting) return;
      timer = setTimeout(function () {
        if (busy || resting || document.hidden) return plan();
        var roll = Math.random();
        (roll < 0.4 ? seeds : roll < 0.7 ? bug : flyby)();
      }, soon || 7000 + Math.random() * 6000);
    };

    // a scroll or a resize: whatever it was doing is over, and it goes back to where it lives now
    var lastY = window.scrollY, moved = null;
    var relocate = function () {
      if (busy) {
        var mine = ++trip; clear();
        goHome(mine).then(function (ok) { if (ok) { lock(false); plan(); } });
        return;
      }
      var hm = home(), wasHero = !roost.classList.contains("out");
      if (hm.hero && wasHero) { settle(); return; }                // riding along on the hero window
      if (hm.hero !== wasHero) {                                    // it moves house
        var mine2 = ++trip; lock(true);
        goHome(mine2).then(function (ok) { if (ok) { lock(false); plan(); } });
      } else settle();
    };
    window.addEventListener("scroll", function () {
      var hm = home();
      if (!busy && hm.hero && !roost.classList.contains("out")) { settle(); lastY = window.scrollY; return; }
      if (Math.abs(window.scrollY - lastY) < 24) return;
      lastY = window.scrollY;
      clearTimeout(moved); moved = setTimeout(relocate, 140);
    }, { passive: true });
    window.addEventListener("resize", function () { clearTimeout(moved); moved = setTimeout(relocate, 200); });
    // a browser may scroll without telling (a jump to a section, a restored position): look now and then anyway
    setInterval(function () {
      if (busy || document.hidden) return;
      var hm = home(), wasHero = !roost.classList.contains("out");
      if (hm.hero !== wasHero || Math.abs(hm.x - cur.x) > 2 || Math.abs(hm.y - cur.y) > 2) relocate();
    }, 700);

    if (feedBtn) feedBtn.addEventListener("click", function () { if (!busy) seeds(); });
    if (bugBtn) bugBtn.addEventListener("click", function () { if (!busy) bug(); });
    if (restBtn) {
      var showRest = function () {
        restBtn.setAttribute("aria-pressed", resting ? "true" : "false");
        restBtn.textContent = resting ? "Wake it up" : "Let it rest";
      };
      showRest();
      restBtn.addEventListener("click", function () {
        resting = !resting;
        try { localStorage.setItem("parrot-rest", resting ? "1" : "0"); } catch (e) { /* not remembered */ }
        showRest();
        tell(resting ? "Resting. It stays where it is until you wake it." : "Awake again.");
        if (resting) clearTimeout(timer); else plan(2500);
      });
    }

    perch.style.visibility = "hidden";               // the drawn bird steps aside for the live one, in the same spot
    settle();
    plan(4000);                                      // the first outing comes a few seconds in
  }

  /* ---------------------------------------------------------------- the notch: hover does it; a tap or the keyboard too */
  var lid = $("lid"), notch = $("notch");
  if (lid && notch) {
    notch.addEventListener("click", function () {
      var on = !lid.classList.contains("out");
      lid.classList.toggle("out", on);
      notch.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
})();

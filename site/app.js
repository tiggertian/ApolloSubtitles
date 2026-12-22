// Script2Subs landing page behaviour: download resolution, header state,
// scroll reveals, and the interactive bilingual subtitle stage.
(function () {
  "use strict";

  var REPO = "tiggertian/script2subs";

  /* ---- Header shadow once the page scrolls ---- */
  var header = document.getElementById("siteHeader");
  if (header) {
    var onScroll = function () {
      header.classList.toggle("is-scrolled", window.scrollY > 12);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
  }

  /* ---- Reveal sections as they enter the viewport ---- */
  var reveals = Array.prototype.slice.call(document.querySelectorAll(".reveal"));
  if ("IntersectionObserver" in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-in");
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -8% 0px" });
    reveals.forEach(function (el) { io.observe(el); });
  } else {
    reveals.forEach(function (el) { el.classList.add("is-in"); });
  }

  /* ---- Point every download link at the newest release DMG ---- */
  var meta = document.getElementById("download-meta");
  var versionChip = document.getElementById("versionChip");
  var downloadLinks = document.querySelectorAll("[data-download]");
  if (meta) meta.textContent = "Checking latest release…";

  fetch("https://api.github.com/repos/" + REPO + "/releases/latest", {
    headers: { Accept: "application/vnd.github+json" }
  })
    .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
    .then(function (release) {
      var tag = release.tag_name || "";
      var assets = release.assets || [];
      var dmg = assets.find(function (a) { return /\.dmg$/i.test(a.name); });
      if (dmg) {
        downloadLinks.forEach(function (a) { a.href = dmg.browser_download_url; });
        if (meta) meta.textContent = dmg.name + (tag ? " \u00b7 " + tag : "");
      } else if (meta) {
        meta.textContent = tag ? "Latest release " + tag : "Free & open source \u00b7 macOS app + CLI";
      }
      if (versionChip && tag) {
        versionChip.textContent = tag;
        versionChip.setAttribute("aria-label", "View releases (current version " + tag + ")");
      }
    })
    .catch(function () {
      if (meta) meta.textContent = "See all releases on GitHub";
    });

  /* ---- Interactive bilingual stage ---- */
  var CUES = [
    {
      en: "We shipped it on a Friday, and nobody slept.",
      zh: "\u6211\u4eec\u5468\u4e94\u4e0a\u7ebf\uff0c\u6ca1\u6709\u4e00\u4e2a\u4eba\u5408\u773c\u3002",
      start: "00:02.40",
      end: "00:05.80",
      cps: "12.6 CPS \u00b7 comfortable",
      label: "Cue 01 \u00b7 00:02.40",
      seg: 2
    },
    {
      en: "The script said one thing. The audio said another.",
      zh: "\u7a3f\u5b50\u5199\u7684\u662f\u4e00\u4e2a\u6837\uff0c\u5f55\u97f3\u542c\u5230\u7684\u5374\u662f\u53e6\u4e00\u4e2a\u6837\u3002",
      start: "00:05.80",
      end: "00:09.90",
      cps: "11.2 CPS \u00b7 comfortable",
      label: "Cue 02 \u00b7 00:05.80",
      seg: 5
    },
    {
      en: "So we aligned every word to your voice.",
      zh: "\u4e8e\u662f\u6211\u4eec\u628a\u6bcf\u4e2a\u8bcd\uff0c\u90fd\u5bf9\u9f50\u5230\u4f60\u7684\u58f0\u97f3\u3002",
      start: "00:09.90",
      end: "00:13.40",
      cps: "10.6 CPS \u00b7 comfortable",
      label: "Cue 03 \u00b7 00:09.90",
      seg: 8
    },
    {
      en: "No rewrites. No guessing. Just your words, on time.",
      zh: "\u4e0d\u6539\u4e00\u4e2a\u5b57\uff0c\u4e0d\u731c\u4e00\u4e2a\u65ad\u70b9\u3002\u53ea\u6709\u4f60\u7684\u539f\u8bdd\uff0c\u51c6\u65f6\u51fa\u73b0\u3002",
      start: "00:13.40",
      end: "00:18.20",
      cps: "10.0 CPS \u00b7 comfortable",
      label: "Cue 04 \u00b7 00:13.40",
      seg: 10
    }
  ];

  var stage = document.getElementById("stage");
  if (stage) {
    var els = {
      en: document.getElementById("capEn"),
      zh: document.getElementById("capZh"),
      timecode: document.getElementById("stageTimecode"),
      island: document.getElementById("islandTitle"),
      cps: document.getElementById("chipCps"),
      playhead: document.getElementById("playhead"),
      cta: document.getElementById("stageCta")
    };
    var cueEls = Array.prototype.slice.call(stage.querySelectorAll(".timeline__cue"));
    var track = els.playhead.parentNode;
    var current = 0;
    var playing = false;
    var timer = null;
    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

    function placePlayhead() {
      var cue = cueEls[CUES[current].seg];
      if (!cue || !track) return;
      var pct = ((cue.offsetLeft + cue.offsetWidth / 2) / track.offsetWidth) * 100;
      els.playhead.style.left = pct + "%";
    }

    function renderCue(index) {
      current = index;
      var cue = CUES[index];
      els.en.textContent = cue.en;
      els.zh.textContent = cue.zh;
      els.timecode.textContent = cue.start + " \u2014 " + cue.end;
      els.island.textContent = cue.label;
      els.cps.textContent = cue.cps;
      cueEls.forEach(function (el, i) {
        el.classList.toggle("is-active", i === cue.seg);
      });
      placePlayhead();
    }

    function next() {
      renderCue((current + 1) % CUES.length);
    }

    function stop() {
      playing = false;
      if (timer) { clearInterval(timer); timer = null; }
      stage.classList.remove("is-playing");
      stage.setAttribute("aria-pressed", "false");
      els.cta.textContent = "Press to play";
    }

    function play() {
      if (reduceMotion.matches) {
        next();
        return;
      }
      playing = true;
      stage.classList.add("is-playing");
      stage.setAttribute("aria-pressed", "true");
      els.cta.textContent = "Pause preview";
      if (timer) clearInterval(timer);
      timer = setInterval(next, 2800);
    }

    stage.addEventListener("click", function () {
      if (playing) stop(); else play();
    });

    stage.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (playing) stop(); else play();
      }
    });

    renderCue(0);
    window.addEventListener("resize", placePlayhead);
    window.addEventListener("load", placePlayhead);
  }
})();

// ApolloSubtitles landing page behaviour: download resolution, header state,
// scroll reveals, and the FAQ accordion.
(function () {
  "use strict";

  var REPO = "tiggertian/apollosubtitles";
  var root = document.documentElement;
  var IS_ZH = /^zh/i.test(root.lang || "");

  var STRINGS = IS_ZH
    ? {
        checking: "\u6b63\u5728\u68c0\u67e5\u6700\u65b0\u7248\u672c\u2026",
        fallback: "\u514d\u8d39\u5f00\u6e90 \u00b7 macOS \u5e94\u7528 + \u547d\u4ee4\u884c",
        releasesFallback: "\u5728 GitHub \u67e5\u770b\u6240\u6709\u7248\u672c",
        latestRelease: "\u6700\u65b0\u7248\u672c "
      }
    : {
        checking: "Checking latest release\u2026",
        fallback: "Free & open source \u00b7 macOS app + CLI",
        releasesFallback: "See all releases on GitHub",
        latestRelease: "Latest release "
      };

  /* ---- Fast fade between language versions ---- */
  function fadeIn() {
    root.classList.remove("is-leaving");
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        root.classList.add("is-ready");
      });
    });
  }
  fadeIn();

  Array.prototype.forEach.call(document.querySelectorAll("[data-lang-switch]"), function (link) {
    link.addEventListener("click", function (e) {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      var href = link.href;
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        window.location.href = href;
        return;
      }
      root.classList.add("is-leaving");
      window.setTimeout(function () {
        window.location.href = href;
      }, 150);
    });
  });

  window.addEventListener("pageshow", function (e) {
    if (e.persisted) root.classList.remove("is-leaving");
  });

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

  /* ---- FAQ accordion (one item open at a time) ---- */
  var faqItems = Array.prototype.slice.call(document.querySelectorAll("[data-faq-item]"));
  function setFaqOpen(item, open) {
    item.classList.toggle("is-open", open);
    var trigger = item.querySelector("[data-faq-trigger]");
    var panel = item.querySelector(".faq__panel");
    if (trigger) trigger.setAttribute("aria-expanded", open ? "true" : "false");
    if (panel) panel.toggleAttribute("inert", !open);
  }
  faqItems.forEach(function (item) {
    item.addEventListener("click", function (e) {
      if (e.target.closest(".faq__panel")) return;
      var open = !item.classList.contains("is-open");
      faqItems.forEach(function (other) { setFaqOpen(other, other === item && open); });
    });
  });

  /* ---- Point every download link at the newest release DMG ---- */
  var meta = document.getElementById("download-meta");
  var downloadLinks = document.querySelectorAll("[data-download]");
  if (meta) meta.textContent = STRINGS.checking;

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
        meta.textContent = tag ? STRINGS.latestRelease + tag : STRINGS.fallback;
      }
    })
    .catch(function () {
      if (meta) meta.textContent = STRINGS.releasesFallback;
    });
})();

/* The local API's launch token (T1). Loaded first on every page.
 *
 * The desktop shell puts this launch's token in window.__OCULIZ_TOKEN__.
 * Running from source in a browser, run.sh opens the page with #token=...
 * (a URL fragment never reaches the server or its logs); it is kept in
 * sessionStorage and removed from the address bar.
 *
 * Every same-origin /api/ fetch gets the X-Oculiz-Token header. The token
 * never goes into a page's URL (F39), with one exception: the two
 * EventSource streams (STREAMS), which can't send headers, get ?token=.
 *   - An image or video: oculizBlobUrl(path) fetches it with the header and
 *     returns a blob: URL; oculizLoad(el, path) sets el.src to one.
 *   - Anything shown in a frame (a saved Library page, a site preview):
 *     oculizTicketUrl(path) asks for a one-time ticket (60 s, once, this
 *     path only) and returns its URL.
 */
(function () {
  var t = window.__OCULIZ_TOKEN__ || "";
  try {
    var m = (location.hash || "").match(/(?:^#|&)token=([A-Za-z0-9_\-]+)/);
    if (m) {
      t = m[1];
      sessionStorage.setItem("oculizToken", t);
      history.replaceState(null, "", location.pathname + location.search);
    }
    if (!t) t = sessionStorage.getItem("oculizToken") || "";
  } catch (e) { /* storage off: the shell's token is enough */ }
  window.__OCULIZ_TOKEN__ = t;

  function isApi(url) {
    try {
      var u = new URL(url, location.href);
      return u.origin === location.origin && u.pathname.indexOf("/api/") === 0;
    } catch (e) { return false; }
  }

  // The only paths that take ?token= (security.STREAM_PATHS).
  var STREAMS = ["/api/agents/stream", "/api/companion/wake/stream"];

  function isStream(url) {
    try {
      var u = new URL(url, location.href);
      return u.origin === location.origin && STREAMS.indexOf(u.pathname) >= 0;
    } catch (e) { return false; }
  }

  function withToken(url) {
    if (!t || !isStream(url) || /[?&]token=/.test(url)) return url;
    return url + (url.indexOf("?") < 0 ? "?" : "&") + "token=" + encodeURIComponent(t);
  }

  var origFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || String(input);
    if (t && isApi(url)) {
      init = init || {};
      var base = init.headers || (typeof input !== "string" && input && input.headers) || {};
      var h = new Headers(base);
      h.set("X-Oculiz-Token", t);
      init.headers = h;
    }
    return origFetch(input, init);
  };

  var OrigES = window.EventSource;
  if (OrigES) {
    var ES = function (url, cfg) { return new OrigES(withToken(String(url)), cfg); };
    ES.prototype = OrigES.prototype;
    ES.CONNECTING = OrigES.CONNECTING; ES.OPEN = OrigES.OPEN; ES.CLOSED = OrigES.CLOSED;
    window.EventSource = ES;
  }

  // An image or video from the API, as a blob: URL (fetched with the header).
  // Blobs are kept per path while the page lives, so a list re-render
  // doesn't fetch again.
  var blobs = {};
  window.oculizBlobUrl = function (path) {
    if (!blobs[path]) {
      blobs[path] = window.fetch(path).then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.blob();
      }).then(function (b) { return URL.createObjectURL(b); });
      blobs[path].catch(function () { delete blobs[path]; });
    }
    return blobs[path];
  };
  window.oculizLoad = function (el, path) {
    if (!el || !path) return;
    var hash = path.indexOf("#") >= 0 ? path.slice(path.indexOf("#")) : "";  // e.g. a video's #t=1
    window.oculizBlobUrl(path.split("#")[0]).then(function (u) { el.src = u + hash; }).catch(function () {});
  };
  // Fill every [data-oculiz-src] under root (images and videos rendered as HTML).
  window.oculizLoadAll = function (root) {
    var els = (root || document).querySelectorAll("[data-oculiz-src]");
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var p = el.getAttribute("data-oculiz-src");
      el.removeAttribute("data-oculiz-src");
      window.oculizLoad(el, p);
    }
  };
  // Pages render HTML strings: fill [data-oculiz-src] as soon as it lands.
  function watch() {
    window.oculizLoadAll(document);
    if (!window.MutationObserver) return;
    new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var added = muts[i].addedNodes;
        for (var j = 0; j < added.length; j++) {
          var n = added[j];
          if (n.nodeType !== 1) continue;
          if (n.hasAttribute("data-oculiz-src")) {
            var p = n.getAttribute("data-oculiz-src");
            n.removeAttribute("data-oculiz-src");
            window.oculizLoad(n, p);
          }
          window.oculizLoadAll(n);
        }
      }
    }).observe(document.documentElement, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watch);
  else watch();

  // A one-time URL for a frame (security.issue): 60 s, once, this path only.
  window.oculizTicketUrl = function (path) {
    return window.fetch("/api/tickets", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: path }),
    }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (d) { return d.url; });
  };
})();

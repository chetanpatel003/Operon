/* The local API's launch token (T1). Loaded first on every page.
 *
 * The desktop shell puts this launch's token in window.__OCULIZ_TOKEN__.
 * Running from source in a browser, run.sh opens the page with #token=...
 * (a URL fragment never reaches the server or its logs); it is kept in
 * sessionStorage and removed from the address bar.
 *
 * Every same-origin /api/ fetch gets the X-Oculiz-Token header. EventSource,
 * <img> and <iframe> can't send headers: their URLs get ?token= (GET only;
 * the backend strips it before anything logs the request). Use
 * oculizUrl("/api/...") for an image or frame source.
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

  function withToken(url) {
    if (!t || !isApi(url) || /[?&]token=/.test(url)) return url;
    return url + (url.indexOf("?") < 0 ? "?" : "&") + "token=" + encodeURIComponent(t);
  }
  window.oculizUrl = withToken;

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
})();

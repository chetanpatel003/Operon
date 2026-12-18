/* The app's touch: one highlight that glides to what you pick (the sidebar, Settings, every segment), and a soft light on
 * a card under the pointer. Nothing here runs while nobody is moving or choosing. */
(function () {
  "use strict";
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

  /* One highlight inside `box`, behind whichever item matches `on`. The items keep their own markup and code. */
  function glide(box, on) {
    if (!box || box.dataset.glide) return;
    box.dataset.glide = "1";
    const mark = document.createElement("i");
    mark.className = "oc-glide";
    mark.setAttribute("aria-hidden", "true");
    box.appendChild(mark);
    let shown = false;
    const place = () => {
      const at = box.querySelector(on);
      if (!at || !at.offsetWidth) {
        if (box.offsetWidth) { mark.style.opacity = "0"; shown = false; }
        return;
      }
      // The first time (and after nothing was picked) it appears in place; from then on it travels.
      mark.style.transition = shown ? "" : "opacity 0.2s";
      mark.style.width = at.offsetWidth + "px";
      mark.style.height = at.offsetHeight + "px";
      mark.style.transform = `translate(${at.offsetLeft}px, ${at.offsetTop}px)`;
      mark.style.opacity = "1";
      shown = true;
    };
    new MutationObserver(place).observe(box, { subtree: true, attributes: true, attributeFilter: ["class", "aria-checked"] });
    new ResizeObserver(place).observe(box);  // also when its page is first shown
    place();
  }
  const segments = () => document.querySelectorAll(".set-seg:not([data-glide])").forEach((s) => glide(s, '[aria-checked="true"]'));

  /* The light follows the pointer over glass: two numbers per frame, only on the card it is over. */
  const GLASS = ".set-group, .composer-main, .ap-choice, .settings-panel .pro-card, .oa-card";
  let at = null, queued = false;
  document.addEventListener("pointermove", (e) => {
    const card = e.target instanceof Element ? e.target.closest(GLASS) : null;
    if (!card || calm.matches) return;
    at = [card, e.clientX, e.clientY];
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      const r = at[0].getBoundingClientRect();
      at[0].style.setProperty("--mx", `${(at[1] - r.left).toFixed(0)}px`);
      at[0].style.setProperty("--my", `${(at[2] - r.top).toFixed(0)}px`);
    });
  }, { passive: true });

  glide(document.querySelector(".hub-nav"), ".hub-nav-item.active");
  glide(document.getElementById("settingsNav"), ".settings-nav-item.active");
  segments();
  const settings = document.getElementById("settingsView");
  if (settings) new MutationObserver(segments).observe(settings, { childList: true, subtree: true });
  window.OcMotion = { glide };
})();

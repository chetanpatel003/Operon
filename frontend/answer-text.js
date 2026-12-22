/* The text of an answer card. A spoken answer arrives as several lines, one
 * "line" event each; the card shows the whole answer so far, not just the
 * line being spoken. (It used to REPLACE the card's text on every line, so the
 * card ended up holding only the last sentence.)
 *
 * Plain functions, no DOM: companion.js calls them, and tests/test_answer_card.py
 * runs them under Node with a streamed three-sentence answer.
 */
(function (root) {
  "use strict";

  function create() {
    return { order: [], text: new Map() };
  }

  /** The line `id` is being spoken (or seen again): add it once, return the card's whole text. */
  function add(answer, id, text) {
    const t = (text == null ? "" : String(text)).trim();
    if (t) {
      // Live, 22 Dec: a question asked again showed twice in the bubble. A line that repeats one already shown, word
      // for word, isn't added again.
      const same = (x) => String(x || "").toLowerCase().replace(/\s+/g, " ").trim();
      const dup = !answer.text.has(id) && answer.order.some((o) => same(answer.text.get(o)) === same(t));
      if (!dup) {
        if (!answer.text.has(id)) answer.order.push(id);
        answer.text.set(id, t);
      }
    }
    return whole(answer);
  }

  /** Everything said so far, in the order it arrived. */
  function whole(answer) {
    return answer.order.map((id) => answer.text.get(id)).join(" ");
  }

  const api = { create, add, whole };
  root.OculizAnswerText = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);

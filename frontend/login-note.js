/* F28: the note under "Start Oculiz when I sign in". The shell reports the
 * login item's state (autostart_status); this says what, if anything, the
 * user should know. Oculiz never answers macOS's Login Items setting for the
 * user: when macOS needs their OK, the note tells them where to give it.
 *
 * Plain function, no DOM: extras.js calls it, and tests/test_login_note.py
 * runs it under Node.
 */
(function (root) {
  "use strict";

  /** status: {state, platform} from autostart_status (or null outside the app). */
  function text(status, checked) {
    if (!status || !checked) return "";
    if (status.platform === "macos" && status.state === "requires_approval") {
      return "macOS needs your OK: open System Settings › General › Login Items and turn on Oculiz.";
    }
    if (status.platform === "macos" && status.state === "unsupported") {
      return "Starting at login needs macOS 13 or later.";
    }
    return "";
  }

  const api = { text };
  root.OculizLoginNote = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);

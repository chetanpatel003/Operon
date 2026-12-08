# Notes for the next worker change

- **Thinking "none" may be rejected for Flash-Lite** (to confirm once error
  bodies are logged). On 8 December 2026 a probe pinned to
  `gemini-flash-lite-latest` with `x-oculiz-files-thinking: none` got 503
  "busy" (the client library also retried it twice). The same pin with no
  thinking header was applied and answered, and all 97 calls of the phase 9
  live eval then succeeded. A passing overload would look the same, so this is
  not proof. A pinned call has no fallback, so any Gemini error reads as
  "busy": log the per-model status (`tried`) server-side, and consider
  dropping `none` from `FILES_THINKING_LEVELS` for Lite models if Gemini
  answers 400.

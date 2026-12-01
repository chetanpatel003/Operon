"""Oculiz's on-screen companion.

Hold the talk key, say something, and Oculiz looks at the screen you're on,
answers out loud, and draws on the exact things it's talking about: rings
around buttons, arrows, numbered steps, a short explanation card. For
"how do I…" questions it guides you one click at a time, waiting for each
click before showing the next step.

Pieces (each small and testable on its own):
  displays  monitors, cursor and DPI (Windows, ctypes)
  capture   screenshot of one monitor, scaled to the size the model sees
  uia       the foreground window's controls and their exact boxes
  script    the line protocol the model answers in (say / ring / target ...)
  prompt    the instructions that teach the model that protocol
  brain     which connected model answers, and the streamed call
  speech    the voice, with "this line started" timing for the drawing
  recorder  hold-to-talk microphone capture
  session   one turn end to end, as a stream of events for the overlay
  routes    the HTTP API the overlay window talks to
"""

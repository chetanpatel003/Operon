"""Background jobs: longer work Oculiz does on its own.

Ask the companion for something that takes many steps ("research our top
three competitors and make me a one-page PDF") and it hands the work to a
job. Each job gets its own folder (output/ for what it makes, tmp/ for
working files, report.md for what it did), runs a tool-using model loop in
the background, shows its plan and progress in Oculiz, pauses to ask when it
needs something only the user knows, and announces itself when it's done.
"""

"""Recipes: code-built shortcuts for the known part of a task, with no model call (docs/ui-executor-design.md).

A recipe reads the user's own words, builds a link, calls the Driver protocol, and returns Commands or results. It
never imports UIX-A or UIX-B code. Every command it makes still goes through Check like any other (UIX-Z connects it).
"""

"""A recipe's answer card: its words (written by code, with real line breaks) and the actions it offers.

A card offers only what the recipe can really do (F122): each action here has a handler in its recipe, and an action
whose handler can't run is left off. No "show me the results" or "filter by airline" pills.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..types import Tier

BOOK = "book"
SEARCH_AGAIN = "search_again"


@dataclass(frozen=True)
class CardAction:
    kind: str  # BOOK | SEARCH_AGAIN
    label: str
    tier: Tier  # the lowest tier Check must give the step this action starts (Book: ASK, always)


@dataclass(frozen=True)
class AnswerCard:
    text: str  # lines joined with real "\n"
    actions: tuple[CardAction, ...] = ()

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(a.label for a in self.actions)


BOOK_ACTION = CardAction(BOOK, "Book", Tier.ASK)
SEARCH_AGAIN_ACTION = CardAction(SEARCH_AGAIN, "Search again", Tier.READ)

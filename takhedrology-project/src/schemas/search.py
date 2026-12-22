"""Search result schema for Takhedrology bot.

Standardized result format used across all search modules.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SearchResult:
    """A single search result.

    All search methods return lists of this dataclass regardless
    of which module or search strategy produced them.

    Attributes:
        id:        Topic primary key.
        title:     Display title (topic title or detail field).
        subtitle:  Secondary text (description, generic name, etc.).
        module:    Module slug for routing and display.
        score:     Relevance score (0.0–1.0). Higher = better match.
        url_slug:  Topic slug for deep-linking.
        thumbnail: Optional emoji or image URL for display.
    """

    id: int
    title: str
    subtitle: str
    module: str
    score: float
    url_slug: str
    thumbnail: str | None = None

    @property
    def display_title(self) -> str:
        """Title with thumbnail prefix if available."""
        if self.thumbnail:
            return f"{self.thumbnail} {self.title}"
        return self.title

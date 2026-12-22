"""Search repository for Takhedrology bot.

Provides all database-level search operations.
Each method is a focused query that returns SearchResult lists.
Handlers never contain SQL — they call repository methods.
"""

from __future__ import annotations

import logging
from difflib import SequenceMatcher
from typing import Sequence

from sqlalchemy import or_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.airway_detail import AirwayDetail
from src.models.drug_detail import DrugDetail
from src.models.lecture_detail import LectureDetail
from src.models.module import Module
from src.models.protocol_detail import ProtocolDetail
from src.models.topic import Topic
from src.models.ventilator_detail import VentilatorDetail
from src.schemas.search import SearchResult

logger = logging.getLogger(__name__)

# Module slug → (detail model, subtitle column name)
_MODULE_DETAIL_MAP: dict[str, tuple[type, str]] = {
    "drugs": (DrugDetail, "generic_name"),
    "airway": (AirwayDetail, "technique_name"),
    "ventilator": (VentilatorDetail, "mode_name"),
    "protocols": (ProtocolDetail, "protocol_name"),
    "lectures": (LectureDetail, "speaker"),
}

# Searchable columns per detail model (for the "all" search)
_ALL_DETAIL_SEARCH_FIELDS: dict[str, str] = {
    "drugs": "generic_name",
    "airway": "technique_name",
    "ventilator": "mode_name",
    "protocols": "protocol_name",
    "lectures": "speaker",
}


class SearchRepository:
    """Database search operations."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ── Module-specific search ────────────────────────────────────────

    async def search_exact(
        self,
        query: str,
        module_slug: str | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Exact match on title or detail-specific field.

        Args:
            query:       The search term.
            module_slug: Restrict to one module, or None for all.
            limit:       Maximum results to return.

        Returns:
            List of SearchResult sorted by relevance score.
        """
        query_upper = query.strip().upper()
        results: list[SearchResult] = []

        if module_slug and module_slug in _MODULE_DETAIL_MAP:
            detail_model, subtitle_col = _MODULE_DETAIL_MAP[module_slug]
            results.extend(
                await self._search_detail_exact(
                    query_upper, module_slug, detail_model, subtitle_col, limit
                )
            )
        else:
            for slug, (detail_model, subtitle_col) in _MODULE_DETAIL_MAP.items():
                results.extend(
                    await self._search_detail_exact(
                        query_upper, slug, detail_model, subtitle_col, limit
                    )
                )

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    async def search_partial(
        self,
        query: str,
        module_slug: str | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Substring match using LIKE '%query%' on title + detail fields."""
        pattern = f"%{query.strip()}%"
        results: list[SearchResult] = []

        if module_slug and module_slug in _MODULE_DETAIL_MAP:
            detail_model, subtitle_col = _MODULE_DETAIL_MAP[module_slug]
            results.extend(
                await self._search_detail_partial(
                    pattern, module_slug, detail_model, subtitle_col, limit
                )
            )
        else:
            for slug, (detail_model, subtitle_col) in _MODULE_DETAIL_MAP.items():
                results.extend(
                    await self._search_detail_partial(
                        pattern, slug, detail_model, subtitle_col, limit
                    )
                )

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    async def search_prefix(
        self,
        query: str,
        module_slug: str | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Prefix match using LIKE 'query%' on title + detail fields."""
        prefix = query.strip()
        results: list[SearchResult] = []

        if module_slug and module_slug in _MODULE_DETAIL_MAP:
            detail_model, subtitle_col = _MODULE_DETAIL_MAP[module_slug]
            results.extend(
                await self._search_detail_prefix(
                    prefix, module_slug, detail_model, subtitle_col, limit
                )
            )
        else:
            for slug, (detail_model, subtitle_col) in _MODULE_DETAIL_MAP.items():
                results.extend(
                    await self._search_detail_prefix(
                        prefix, slug, detail_model, subtitle_col, limit
                    )
                )

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    async def search_fuzzy(
        self,
        query: str,
        module_slug: str | None = None,
        limit: int = 10,
        threshold: float = 0.4,
    ) -> list[SearchResult]:
        """Fuzzy match using Python SequenceMatcher.

        Fetches all topics for the module, then scores each with
        SequenceMatcher. Results below `threshold` are discarded.
        Future-ready: swap in SQLite Levenshtein extension or FTS5
        trigram when available.
        """
        results: list[SearchResult] = []

        if module_slug and module_slug in _MODULE_DETAIL_MAP:
            detail_model, subtitle_col = _MODULE_DETAIL_MAP[module_slug]
            results.extend(
                await self._search_detail_fuzzy(
                    query.strip(), module_slug, detail_model, subtitle_col, threshold
                )
            )
        else:
            for slug, (detail_model, subtitle_col) in _MODULE_DETAIL_MAP.items():
                results.extend(
                    await self._search_detail_fuzzy(
                        query.strip(), slug, detail_model, subtitle_col, threshold
                    )
                )

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    async def search_all(
        self,
        query: str,
        module_slug: str | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Combined search: tries exact → prefix → partial → fuzzy.

        Returns the first batch of meaningful results (score > 0).
        """
        seen_ids: set[int] = set()
        combined: list[SearchResult] = []

        # Layer 1: exact
        exact = await self.search_exact(query, module_slug=module_slug, limit=limit)
        for r in exact:
            if r.id not in seen_ids:
                seen_ids.add(r.id)
                combined.append(r)

        if len(combined) >= limit:
            return combined[:limit]

        # Layer 2: prefix
        remaining = limit - len(combined)
        prefix = await self.search_prefix(query, module_slug=module_slug, limit=remaining + 5)
        for r in prefix:
            if r.id not in seen_ids:
                seen_ids.add(r.id)
                combined.append(r)

        if len(combined) >= limit:
            return combined[:limit]

        # Layer 3: partial
        remaining = limit - len(combined)
        partial = await self.search_partial(query, module_slug=module_slug, limit=remaining + 5)
        for r in partial:
            if r.id not in seen_ids:
                seen_ids.add(r.id)
                combined.append(r)

        if len(combined) >= limit:
            return combined[:limit]

        # Layer 4: fuzzy
        remaining = limit - len(combined)
        fuzzy = await self.search_fuzzy(query, module_slug=module_slug, limit=remaining)
        for r in fuzzy:
            if r.id not in seen_ids:
                seen_ids.add(r.id)
                combined.append(r)

        return combined[:limit]

    # ── Private: detail-level search helpers ──────────────────────────

    async def _search_detail_exact(
        self,
        query_upper: str,
        module_slug: str,
        detail_model: type,
        subtitle_col: str,
        limit: int,
    ) -> list[SearchResult]:
        """Exact match within a specific module's detail table."""
        stmt = (
            select(Topic, getattr(detail_model, subtitle_col))
            .join(detail_model, Topic.id == detail_model.topic_id)
            .join(Module, Topic.module_id == Module.id)
            .where(
                Module.slug == module_slug,
                or_(
                    func.upper(Topic.title) == query_upper,
                    func.upper(getattr(detail_model, subtitle_col)) == query_upper,
                ),
            )
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            SearchResult(
                id=topic.id,
                title=topic.title,
                subtitle=str(detail_value or topic.description or ""),
                module=module_slug,
                score=1.0,
                url_slug=topic.slug,
            )
            for topic, detail_value in rows
        ]

    async def _search_detail_partial(
        self,
        pattern: str,
        module_slug: str,
        detail_model: type,
        subtitle_col: str,
        limit: int,
    ) -> list[SearchResult]:
        """LIKE substring match within a specific module."""
        stmt = (
            select(Topic, getattr(detail_model, subtitle_col))
            .join(detail_model, Topic.id == detail_model.topic_id)
            .join(Module, Topic.module_id == Module.id)
            .where(
                Module.slug == module_slug,
                or_(
                    Topic.title.ilike(pattern),
                    getattr(detail_model, subtitle_col).ilike(pattern),
                ),
            )
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        results = []
        for topic, detail_value in rows:
            score = self._compute_title_score(
                str(topic.title), str(detail_value or ""), pattern
            )
            results.append(
                SearchResult(
                    id=topic.id,
                    title=topic.title,
                    subtitle=str(detail_value or topic.description or ""),
                    module=module_slug,
                    score=score,
                    url_slug=topic.slug,
                )
            )
        return results

    async def _search_detail_prefix(
        self,
        prefix: str,
        module_slug: str,
        detail_model: type,
        subtitle_col: str,
        limit: int,
    ) -> list[SearchResult]:
        """Prefix match within a specific module."""
        pattern = f"{prefix}%"
        stmt = (
            select(Topic, getattr(detail_model, subtitle_col))
            .join(detail_model, Topic.id == detail_model.topic_id)
            .join(Module, Topic.module_id == Module.id)
            .where(
                Module.slug == module_slug,
                or_(
                    Topic.title.ilike(pattern),
                    getattr(detail_model, subtitle_col).ilike(pattern),
                ),
            )
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        results = []
        for topic, detail_value in rows:
            score = self._compute_title_score(
                str(topic.title), str(detail_value or ""), prefix
            )
            # Boost prefix matches slightly
            score = min(1.0, score + 0.1)
            results.append(
                SearchResult(
                    id=topic.id,
                    title=topic.title,
                    subtitle=str(detail_value or topic.description or ""),
                    module=module_slug,
                    score=score,
                    url_slug=topic.slug,
                )
            )
        return results

    async def _search_detail_fuzzy(
        self,
        query: str,
        module_slug: str,
        detail_model: type,
        subtitle_col: str,
        threshold: float,
    ) -> list[SearchResult]:
        """Fuzzy match via SequenceMatcher within a specific module."""
        stmt = (
            select(Topic, getattr(detail_model, subtitle_col))
            .join(detail_model, Topic.id == detail_model.topic_id)
            .join(Module, Topic.module_id == Module.id)
            .where(Module.slug == module_slug)
        )
        rows = (await self._session.execute(stmt)).all()
        results = []
        for topic, detail_value in rows:
            title = str(topic.title)
            detail_val = str(detail_value or "")
            # Score against both title and detail field
            score_title = SequenceMatcher(None, query.lower(), title.lower()).ratio()
            score_detail = SequenceMatcher(None, query.lower(), detail_val.lower()).ratio()
            best_score = max(score_title, score_detail)
            if best_score >= threshold:
                results.append(
                    SearchResult(
                        id=topic.id,
                        title=title,
                        subtitle=detail_val or str(topic.description or ""),
                        module=module_slug,
                        score=round(best_score, 3),
                        url_slug=topic.slug,
                    )
                )
        return results

    # ── Private: scoring helpers ──────────────────────────────────────

    @staticmethod
    def _compute_title_score(title: str, detail: str, pattern: str) -> float:
        """Compute a relevance score for partial/prefix matches.

        Scoring:
            - Exact title match:     1.0
            - Title starts with:     0.9
            - Title contains:        0.7
            - Detail starts with:    0.6
            - Detail contains:       0.4
        """
        title_lower = title.lower()
        detail_lower = detail.lower()
        pattern_lower = pattern.lower().strip("%")

        if title_lower == pattern_lower:
            return 1.0
        if title_lower.startswith(pattern_lower):
            return 0.9
        if pattern_lower in title_lower:
            return 0.7
        if detail_lower.startswith(pattern_lower):
            return 0.6
        if pattern_lower in detail_lower:
            return 0.4
        return 0.3

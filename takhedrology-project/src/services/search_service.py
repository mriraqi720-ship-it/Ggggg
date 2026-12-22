"""Search service for Takhedrology bot.

Orchestrates search across modules, applies module routing,
and falls back to mock data when the database is empty.
"""

from __future__ import annotations

import logging
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.repositories.search_repository import SearchRepository
from src.schemas.search import SearchResult

logger = logging.getLogger(__name__)

# ── Module search configuration ────────────────────────────────────

MODULE_CONFIG: dict[str, dict[str, Any]] = {
    "drugs": {
        "subtitle_field": "generic_name",
        "search_fields": ["title", "generic_name"],
        "icon": "💊",
    },
    "airway": {
        "subtitle_field": "technique_name",
        "search_fields": ["title", "technique_name"],
        "icon": "🪱",
    },
    "ventilator": {
        "subtitle_field": "mode_name",
        "search_fields": ["title", "mode_name"],
        "icon": "🫁",
    },
    "protocols": {
        "subtitle_field": "protocol_name",
        "search_fields": ["title", "protocol_name"],
        "icon": "📋",
    },
    "lectures": {
        "subtitle_field": "speaker",
        "search_fields": ["title", "speaker"],
        "icon": "🎓",
    },
}

# ── Mock data (used when DB is empty) ──────────────────────────────

_MOCK_DATA: dict[str, list[dict[str, str]]] = {
    "drugs": [
        {
            "id": "1001",
            "title": "Propofol",
            "generic_name": "Propofol",
            "description": "Induction agent — Ultra-short acting",
            "slug": "drugs-propofol",
        },
        {
            "id": "1002",
            "title": "Rocuronium",
            "generic_name": "Rocuronium",
            "description": "Neuromuscular blocker — Non-depolarizing",
            "slug": "drugs-rocuronium",
        },
        {
            "id": "1003",
            "title": "Succinylcholine",
            "generic_name": "Succinylcholine",
            "description": "Depolarizing muscle relaxant — Rapid sequence intubation",
            "slug": "drugs-succinylcholine",
        },
        {
            "id": "1004",
            "title": "Ketamine",
            "generic_name": "Ketamine",
            "description": "Dissociative anesthetic — Analgesic properties",
            "slug": "drugs-ketamine",
        },
        {
            "id": "1005",
            "title": "Fentanyl",
            "generic_name": "Fentanyl",
            "description": "Opioid analgesic — Potent, short-acting",
            "slug": "drugs-fentanyl",
        },
        {
            "id": "1006",
            "title": "Midazolam",
            "generic_name": "Midazolam",
            "description": "Benzodiazepine — Amnestic, anxiolytic",
            "slug": "drugs-midazolam",
        },
        {
            "id": "1007",
            "title": "Lidocaine",
            "generic_name": "Lidocaine",
            "description": "Local anesthetic — Anti-arrhythmic",
            "slug": "drugs-lidocaine",
        },
        {
            "id": "1008",
            "title": "Norepinephrine",
            "generic_name": "Norepinephrine",
            "description": "Vasopressor — First-line septic shock",
            "slug": "drugs-norepinephrine",
        },
        {
            "id": "1009",
            "title": "Epinephrine",
            "generic_name": "Epinephrine",
            "description": "Vasopressor / bronchodilator — Cardiac arrest",
            "slug": "drugs-epinephrine",
        },
        {
            "id": "1010",
            "title": "Dexmedetomidine",
            "generic_name": "Dexmedetomidine",
            "description": "Alpha-2 agonist — Sedation without respiratory depression",
            "slug": "drugs-dexmedetomidine",
        },
    ],
    "airway": [
        {
            "id": "2001",
            "title": "Direct Laryngoscopy",
            "technique_name": "Direct Laryngoscopy",
            "description": "Macintosh blade — Standard technique",
            "slug": "airway-direct-laryngoscopy",
        },
        {
            "id": "2002",
            "title": "Video Laryngoscopy",
            "technique_name": "Video Laryngoscopy",
            "description": "Angled blade with camera — Improved view",
            "slug": "airway-video-laryngoscopy",
        },
        {
            "id": "2003",
            "title": "Fibreoptic Intubation",
            "technique_name": "Fibreoptic Intubation",
            "description": "Awake intubation — Difficult airway management",
            "slug": "airway-fibreoptic-intubation",
        },
        {
            "id": "2004",
            "title": "LMA Insertion",
            "technique_name": "Laryngeal Mask Airway",
            "description": "Supraglottic airway — Rescue device",
            "slug": "airway-lma-insertion",
        },
        {
            "id": "2005",
            "title": "Surgical Cricothyrotomy",
            "technique_name": "Surgical Cricothyrotomy",
            "description": "Emergency front-of-neck access — Cannot intubate, cannot oxygenate",
            "slug": "airway-surgical-cricothyrotomy",
        },
        {
            "id": "2006",
            "title": "Double Lumen Tube",
            "technique_name": "Double Lumen Tube",
            "description": "Lung isolation — One-lung ventilation",
            "slug": "airway-double-lumen-tube",
        },
        {
            "id": "2007",
            "title": "Endobronchial Intubation",
            "technique_name": "Endobronchial Intubation",
            "description": "Bronchial blocker — Single lung ventilation",
            "slug": "airway-endobronchial-intubation",
        },
    ],
    "ventilator": [
        {
            "id": "3001",
            "title": "Volume Control (VCV)",
            "mode_name": "Volume Control Ventilation",
            "description": "Set tidal volume — Guaranteed minute ventilation",
            "slug": "vent-vcv",
        },
        {
            "id": "3002",
            "title": "Pressure Control (PCV)",
            "mode_name": "Pressure Control Ventilation",
            "description": "Set inspiratory pressure — Lung protective",
            "slug": "vent-pcv",
        },
        {
            "id": "3003",
            "title": "Pressure Support (PSV)",
            "mode_name": "Pressure Support Ventilation",
            "description": "Spontaneous breathing trial — Weaning mode",
            "slug": "vent-psv",
        },
        {
            "id": "3004",
            "title": "SIMV",
            "mode_name": "Synchronized Intermittent Mandatory Ventilation",
            "description": "Combined mandatory + spontaneous breaths",
            "slug": "vent-simv",
        },
        {
            "id": "3005",
            "title": "CPAP",
            "mode_name": "Continuous Positive Airway Pressure",
            "description": "Spontaneous breathing at constant pressure",
            "slug": "vent-cpap",
        },
        {
            "id": "3006",
            "title": "BiPAP",
            "mode_name": "Bilevel Positive Airway Pressure",
            "description": "Two pressure levels — Non-invasive ventilation",
            "slug": "vent-bipap",
        },
        {
            "id": "3007",
            "title": "HFOV",
            "mode_name": "High Frequency Oscillatory Ventilation",
            "description": "Ultra-high rate, low tidal volume — ARDS rescue",
            "slug": "vent-hfov",
        },
    ],
    "protocols": [
        {
            "id": "4001",
            "title": "RSI Protocol",
            "protocol_name": "Rapid Sequence Intubation",
            "description": "60-second sequence for emergency airway",
            "slug": "proto-rsi",
        },
        {
            "id": "4002",
            "title": "Difficult Airway Algorithm",
            "protocol_name": "DAS Difficult Airway Algorithm",
            "description": "Stepwise approach — Cannot intubate, cannot oxygenate",
            "slug": "proto-difficult-airway",
        },
        {
            "id": "4003",
            "title": "Sepsis Bundle",
            "protocol_name": "Surviving Sepsis Campaign Bundle",
            "description": "Hour-1 bundle — Early recognition and management",
            "slug": "proto-sepsis-bundle",
        },
        {
            "id": "4004",
            "title": "Cardiac Arrest Algorithm",
            "protocol_name": "AHA ACLS Cardiac Arrest",
            "description": "CPR, defibrillation, and post-ROSC care",
            "slug": "proto-cardiac-arrest",
        },
        {
            "id": "4005",
            "title": "PACU Handover",
            "protocol_name": "Post-Anesthesia Care Unit Handover",
            "description": "Structured handover from OR to PACU",
            "slug": "proto-pacu-handover",
        },
        {
            "id": "4006",
            "title": "Massive Transfusion Protocol",
            "protocol_name": "MTP — Ratio-Based Transfusion",
            "description": "1:1:1 RBC:FFP:Platelets — Hemorrhagic shock",
            "slug": "proto-mtp",
        },
    ],
    "lectures": [
        {
            "id": "5001",
            "title": "Pharmacokinetics of IV Anesthetics",
            "speaker": "Dr. Smith",
            "description": "Context-sensitive half-time, volume of distribution",
            "slug": "lec-pharmacokinetics-iv",
        },
        {
            "id": "5002",
            "title": "Airway Assessment",
            "speaker": "Dr. Patel",
            "description": "Mallampati score, thyromental distance, head extension",
            "slug": "lec-airway-assessment",
        },
        {
            "id": "5003",
            "title": "Ventilator Modes Explained",
            "speaker": "Dr. Chen",
            "description": "VCV, PCV, PSV, SIMV — When to use each",
            "slug": "lec-ventilator-modes",
        },
        {
            "id": "5004",
            "title": "Hemodynamic Monitoring",
            "speaker": "Dr. Garcia",
            "description": "NIBP, CVP, arterial line, cardiac output",
            "slug": "lec-hemodynamic-monitoring",
        },
        {
            "id": "5005",
            "title": "Regional Anesthesia Principles",
            "speaker": "Dr. Kim",
            "description": "Ultrasound-guided nerve blocks — Basics and safety",
            "slug": "lec-regional-anesthesia",
        },
    ],
}


class SearchService:
    """Orchestrates search across all modules."""

    def __init__(self, session: AsyncSession) -> None:
        self._repo = SearchRepository(session)

    async def search(
        self,
        query: str,
        module_slug: str | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Run a combined search across all or one module.

        Tries real DB search first. Falls back to mock data
        if the database returns no results.

        Args:
            query:       User's search string.
            module_slug: Restrict to one module, or None for all.
            limit:       Maximum results.

        Returns:
            List of SearchResult, sorted by score descending.
        """
        if not query or not query.strip():
            return []

        query = query.strip()

        # Try real database search
        results = await self._repo.search_all(
            query, module_slug=module_slug, limit=limit
        )

        if results:
            logger.info(
                "DB search for '%s' in '%s': %d results",
                query, module_slug or "all", len(results),
            )
            return results

        # Fallback to mock data
        logger.info("DB empty, using mock data for query '%s'", query)
        return self._search_mock(query, module_slug, limit)

    def _search_mock(
        self,
        query: str,
        module_slug: str | None,
        limit: int,
    ) -> list[SearchResult]:
        """Search mock data using fuzzy matching."""
        modules_to_search = (
            [module_slug] if module_slug and module_slug in _MOCK_DATA
            else list(_MOCK_DATA.keys())
        )

        results: list[SearchResult] = []
        query_lower = query.lower()

        for slug in modules_to_search:
            for item in _MOCK_DATA[slug]:
                # Build a searchable string from all fields
                searchable = " ".join(
                    str(v) for v in item.values() if isinstance(v, str)
                ).lower()

                # Exact match
                if query_lower == item["title"].lower():
                    score = 1.0
                elif query_lower in item["title"].lower():
                    score = 0.9
                elif item["title"].lower().startswith(query_lower):
                    score = 0.85
                else:
                    # Fuzzy match
                    score = SequenceMatcher(
                        None, query_lower, item["title"].lower()
                    ).ratio()
                    if score < 0.5:
                        # Try against full searchable text
                        score = SequenceMatcher(
                            None, query_lower, searchable
                        ).ratio()

                if score >= 0.5:
                    # Build subtitle
                    detail_fields = [
                        "generic_name", "technique_name", "mode_name",
                        "protocol_name", "speaker", "description",
                    ]
                    subtitle = ""
                    for field in detail_fields:
                        if field in item and item[field] != item["title"]:
                            subtitle = str(item[field])
                            break
                    if not subtitle:
                        subtitle = item.get("description", "")

                    results.append(
                        SearchResult(
                            id=int(item["id"]),
                            title=item["title"],
                            subtitle=subtitle,
                            module=slug,
                            score=round(score, 3),
                            url_slug=item["slug"],
                            thumbnail=MODULE_CONFIG.get(slug, {}).get("icon"),
                        )
                    )

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    @staticmethod
    def get_module_icon(module_slug: str) -> str:
        """Return the emoji icon for a module."""
        return MODULE_CONFIG.get(module_slug, {}).get("icon", "📄")

    @staticmethod
    def get_module_title(module_slug: str) -> str:
        """Return the human-readable title for a module slug."""
        titles = {
            "drugs": "Drugs & Pharmacology",
            "airway": "Airway Management",
            "ventilator": "Ventilator Modes",
            "protocols": "Clinical Protocols",
            "lectures": "Lectures",
        }
        return titles.get(module_slug, module_slug.title())

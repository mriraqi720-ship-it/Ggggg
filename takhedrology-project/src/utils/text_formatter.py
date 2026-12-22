"""Centralized text formatter for user-facing content.

Converts raw stored text into Telegram-safe HTML **without** touching the
database. All content is HTML-escaped first so user text can never break the
message, then a small, unambiguous set of markers and structures is rendered:

    **bold**                → <b>bold</b>      (explicit manual markdown)
    # Heading / ## Heading  → <b>Heading</b>   (markdown heading line)
    • item  / - item / *     → <b>•</b> item     (bullet list)
    1. item / 1.item / 1-item → <b>1.</b> item   (numbered list, English/Arabic,
                              spaced and compact markers, see below)
    1. subsection            → <b>1. subsection</b>  (spaced marker opening a
                              paragraph block, not part of a list run)
    short Arabic label line → <blockquote>label</blockquote>  (auto main title)
    short English title line → <blockquote>title</blockquote> (auto main title)
    section-aware intro heading → <blockquote>heading</blockquote>  (first line,
                              when a section_key is passed to format_section)
    في حال ... :            → <blockquote>...</blockquote>  (clinical sub-scenario)
    أي أن / لذلك / مما يؤدي إلى → <u>statement</u>  (conclusion / takeaway)
    controlled medical terms → <b>GABA</b>, <b>GABAA</b>, ...  (curated set)

Rules are conservative on purpose:

    - Single ``*``, underscores, and other ambiguous markers are left as
      literal text (never guessed at) to avoid rewriting medical values,
      doses, units, or terminology.
    - A markdown heading is only an explicit ``#``-prefixed line; implicit
      heading lines are only auto-detected when unambiguous (see below).
    - Numbered markers are bolded only when the text after the marker is
      clearly a list item. Spaced markers (``1. item``, ``1) item``) are
      unambiguous; compact markers (``1.item``, ``1-item``) go through a
      classifier (``_is_compact_list_item``) that distinguishes LIST_MARKER
      from NUMERIC_MEDICAL_EXPRESSION, so decimals, dose ranges and units
      (``1.5-2.5mg/kg``, ``2.5mg``, ``4-12mg/kg/hour``, ``15-25%``) are never
      misread as lists (prefers false negatives). 4-digit markers
      (``2026. ...``) are treated as years, not list items.
    - Bullet markers require ``- `` / ``• `` / ``* `` followed by content;
      hyphenated words (``anti-inflammatory``) are never bullets.
    - Automatic headings are detected only for short, pure-Arabic label lines
      or short English noun-phrase titles that start their own paragraph and
      cannot be read as a sentence (see ``_is_auto_heading``); anything
      ambiguous is left unchanged. Such main titles render as a blockquote.
    - When the caller supplies the section context (``section_key``), the
      section's first line may additionally be detected as its intro heading
      (``_is_section_intro_heading``). Context only relaxes the language
      restrictions (Latin text, parentheses, drug names and longer titles are
      allowed); the structural rules are unchanged and come first, so dosage
      lines, list items, punctuated sentences and colon directives can never
      become headings. The auto-heading rules above still apply unchanged
      without section context.
    - Controlled medical terms are bolded only from an explicit, curated
      terminology set (GABA, GABAA, Propofol, Allosteric site, ...). Whole-word
      Latin-boundary matches only: other English words, doses, units and
      partial tokens (``GABAergic``) are never emphasized.
    - ``<blockquote>`` is reserved for standalone main titles and clinical
      sub-scenario lead-ins (``في حال ... :``); ``#`` headings and explicit
      ``**bold**`` lines stay bold.
    - Emojis are never inserted by the formatter.

The stored content is never modified — ``format_section`` is a pure function
that returns a new string; callers render it with ``parse_mode="HTML"``.
"""

from __future__ import annotations

import html
import re
from telegram import MessageEntity

__all__ = ["TextFormatter"]

# Inline bold handled first (matches the historical ``_bold`` helper). Applied
# per line (no DOTALL) so markers never span across paragraph breaks.
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")

# Explicit markdown heading: 1-6 hashes then whitespace then the heading text.
# ``#1`` (no space) is NOT a heading (it reads as "number 1").
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")

# Bullet markers: a single bullet/free-text char followed by whitespace.
_BULLET_RE = re.compile(r"^([•\-*])\s+(.*?)\s*$")

# Numbered list markers. Two forms are accepted:
#   spaced  ``1. item`` / ``1) item``   (whitespace separator → unambiguous)
#   compact ``1.item`` / ``1-item``     (no space → classifier must confirm)
# The content right after a marker is classified (``_is_compact_list_item``)
# so decimals, dose ranges and units (``1.5-2.5mg/kg``, ``2.5mg``,
# ``4-12mg/kg/hour``, ``15-25%``) are never misread as list items.
_NUMBERED_SPACED_RE = re.compile(r"^(\d+[.)])\s+(\S.*?)\s*$")
_NUMBERED_COMPACT_RE = re.compile(r"^(\d+[.)\-])(\S.*?)\s*$")

# A 4-digit numbered marker reads as a year (``2026. Some text``) rather than
# a list item; 4-digit list numbers are effectively nonexistent in medical
# content while years are common.
_NUMBERED_YEAR_MIN = 1000
_NUMBERED_YEAR_MAX = 9999

# Lone tokens after a numbered marker that are units (``1.mg``) rather than
# list-item text; treated as numeric expressions and left unchanged.
_UNIT_TOKENS = frozenset({
    "mg", "kg", "g", "ml", "l", "mcg", "ug", "µg", "μg",
    "mg/kg", "mg/hour", "mg/hr", "mg/min", "mg/ml",
    "mcg/kg", "mcg/min", "mcg/ml", "mcg/hour",
    "grams", "milligrams", "microgram", "units", "iu", "meq",
    "mmol", "mmol/l", "%", "cm", "mm", "hour", "hours", "min", "minute",
})

# Pure Arabic letters + spaces only (no Latin, digits, punctuation or symbols).
# Keeps auto-heading detection limited to unmistakably Arabic label lines.
_ARABIC_LETTERS_RE = re.compile(
    r"^[\u0621-\u063A\u0640-\u065F\u066E-\u06D3\u06D5\u06FA-\u06FF\u0750-\u077F\s]+$"
)

# English standalone titles (``Pharmacokinetics``, ``Side Effects``,
# ``Mechanism of Action``): Latin words only (no digits, punctuation or
# units), so ``10 mg`` / ``5 mL`` / ``50 mcg/kg/min`` can never be headings.
_LATIN_TITLE_RE = re.compile(r"^[A-Za-z]+(?:\s+[A-Za-z]+)*$")

# Lowercase words that legitimately appear mid-title (``Mechanism of Action``,
# ``Dosage and Administration``); every other word must be capitalized.
_TITLE_FUNCTION_WORDS = frozenset({
    "of", "and", "or", "in", "on", "for", "to", "with", "by", "from", "at",
    "vs", "versus", "per", "into", "after", "before",
})

# Words that read as a sentence rather than a heading; a line containing any of
# them is left unchanged even if capitalized (``The drug is ...``,
# ``is rapidly ...``). Conservative, deterministic list (no NLP).
_TITLE_DENY_WORDS = frozenset({
    # verbs / auxiliaries → sentence predicates
    "is", "are", "was", "were", "be", "been", "being", "has", "have", "had",
    "does", "do", "did", "can", "may", "might", "must", "will", "would",
    "should", "could", "shall", "used", "use", "uses", "using", "works",
    "work", "working", "acts", "act", "acting", "causes", "cause", "caused",
    "affects", "affect", "affected", "leads", "lead", "led", "produces",
    "produce", "produced", "inhibits", "inhibit", "inhibited", "blocks",
    "block", "blocked", "binds", "bind", "bound", "metabolized",
    "metabolizes", "metabolize", "increases", "decreases",
    "reduces", "prevents", "starts", "begins", "contains", "contain",
    "appears", "appear", "occurs", "occur", "administered", "given",
    "taken", "recommended", "prescribed",
    # adverbs / discourse markers → sentence-like
    "rapidly", "usually", "often", "rarely", "slowly", "quickly",
    "commonly", "typically", "however", "therefore", "thus", "also",
    "approximately", "about", "around", "moreover", "furthermore",
    # determiners / pronouns → sentence starts
    "this", "that", "these", "those", "there", "their", "its", "it",
    "they", "we", "you", "he", "she", "him", "her", "them", "his",
    "hers", "the", "a", "an", "each", "every", "some", "any",
})

# Word-initial markers that show a short clean line is a sentence fragment
# rather than a standalone heading. Conservative, deterministic safety list
# (no NLP); anything matching is left unchanged.
#
# Arabic is VSO: a sentence usually starts with a verb or a function word
# (preposition, negation, conjunction, demonstrative, quantifier, adverb).
# A genuine heading is a noun phrase, so none of these can begin one.
_HEADING_START_DENY = frozenset({
    # verbs (motion/state predicates → sentence fragments)
    "يمكن", "يجب", "يسبب", "يحدث", "يستخدم", "يعمل", "يؤثر", "يؤدي",
    "يقلل", "يزيد", "يعطي", "يعطى", "يرتبط", "يعتبر", "يصبح", "يتم",
    "يكون", "يسمى", "يوجد", "توجد", "يطرح", "يستقلب", "يتميز", "يحافظ",
    "يقل", "ينتج", "يخفف", "يمنع", "يحفز", "يثبط", "يمتص", "يوزع",
    "يحتاج", "يبدأ", "يستمر", "يعتمد", "يتبع", "يظهر",
    "تسبب", "تحدث", "تستخدم", "تعمل", "تؤثر", "تؤدي", "تقلل", "تزيد",
    "تعطي", "تعطى", "ترتبط", "تعتمد", "تبدأ", "تستمر", "تمنع", "تحفز",
    "تثبط", "تمتص", "تحتاج", "تطرح", "تستقلب", "تتميز", "تقل", "تنتج",
    "تسمى", "تحافظ",
    # conjunctions / discourse particles
    "إن", "أن", "ان", "انه", "أنه", "انها", "إنها", "لأنه", "لانه",
    "لأن", "لان", "لكن", "ولكن", "كما", "بينما", "عندما", "اذا",
    "إذا", "حيث", "لذلك", "وبالتالي", "لذا", "بل", "قد", "هل", "ما",
    "خصوصا", "خصوصًا", "مثل", "بأن", "بانه", "وقد", "ولا", "ولم", "فإن",
    "فان", "وبما", "ثم", "أو", "او", "حتى", "إلا", "الا", "لكي", "لكى",
    "إنما", "أما", "اما", "إما", "حينما", "حيثما", "إذ", "اذ", "بما",
    "بعدما", "إلاّ", "لا", "لم", "لن", "ليس", "ليست", "وليس", "وليست",
    "أي", "أيًا", "أيا", "أيضًا", "ايضا", "أيضا",
    # prepositions (dangling starters → continuation lines)
    "في", "فى", "على", "علي", "عن", "من", "إلى", "الى", "مع",
    "عند", "قبل", "بعد", "بين", "خلال", "ضد", "نحو", "لدى", "بدون",
    "حسب", "مقابل", "رغم", "وفق", "منذ", "عبر",
    # demonstratives / quantifiers (this/that/all lines → continuation)
    "هذا", "هذه", "ذلك", "تلك", "هذين", "هاتين", "هنا", "هناك",
    "كل", "جميع", "بعض", "كلا", "كلتا", "أكثر", "اكثر", "أقل", "اقل",
    "معظم", "غالبية",
    # adverbs
    "نادرًا", "نادرا", "نادراً", "عادةً", "عادة", "أحيانًا",
    "احيانا", "أحيانا", "أحياناً", "غالبًا", "غالبا", "ربما",
    "غالباً",
})

# Words that only make sense before more text; a line ending with one
# continues onto the next line and is therefore not a standalone heading.
_HEADING_END_DENY = frozenset({
    "في", "فى", "من", "على", "عن", "مع", "إلى", "الى", "حتى", "خلال",
    "بين", "ضد", "نحو", "لدى", "ل", "ب", "و", "منذ", "عبر",
    "منها", "منه", "منهم",
    "الذي", "التي", "الذين", "أنه", "انه", "لأن", "لانه", "حيث",
    "هو", "هي", "كان", "كانت",
})

# ── Phase 6: medical presentation engine ───────────────────────────

# Controlled medical terms emphasized in body text. Whole-word matches only,
# with Latin-letter boundaries: a term is never split out of a longer Latin
# token (``GABAergic`` stays plain) and dose/unit expressions are unaffected.
# Ordered longest-first so phrases match before their single-word parts.
_BOLD_TERMS: tuple[str, ...] = (
    "Gamma-Aminobutyric Acid",
    "Allosteric modulation",
    "Systemic vascular resistance",
    "Allosteric site",
    "Benzodiazepines",
    "cardiac output",
    "Vasodilation",
    "Bradycardia",
    "Tachypnea",
    "Hypercapnia",
    "Hypoxia",
    "Sedation",
    "Affinity",
    "Propofol",
    "bronchodilation",
    "opioids",
    "GABAA",
    "GABA",
    "TIVA",
)

# First alternative keeps existing ``<b>...</b>`` spans (explicit ``**bold**``)
# untouched; the second bolds a controlled term.
_TERM_BOLD_RE = re.compile(
    r"(<b>.*?</b>)|((?<![A-Za-z])(?:" + "|".join(_BOLD_TERMS) + r")(?![A-Za-z]))",
    re.IGNORECASE,
)

# Clinical sub-scenario lead-in: ``في حال ... :`` / ``وفي حال ... :`` with real
# content before the trailing colon (a bare ``:`` alone is never enough). An
# earlier colon in the line means the scenario continues on the same line, so
# only a trailing-colon line qualifies for a blockquote.
_SUBSCENARIO_RE = re.compile(r"^و?في حال\s+\S[^:]*:$")

# Conclusion / takeaway lead-ins; a line starting with one is underlined as a
# whole. Conservative, deterministic prefixes (no NLP).
_CONCLUSION_PREFIXES = ("أي أن", "لذلك", "مما يؤدي إلى")


def _bold_terms(line: str) -> str:
    """Bold controlled medical terms in an already-escaped line.

    Existing ``<b>...</b>`` spans (explicit ``**bold**``) are left untouched.
    """
    return _TERM_BOLD_RE.sub(
        lambda m: m.group(1) or f"<b>{m.group(2)}</b>", line
    )


def _apply_emphasis(line: str) -> str:
    """Convert ``**bold**`` markers to <b> tags in an already-escaped line."""
    return _BOLD_RE.sub(r"<b>\1</b>", line)


class TextFormatter:
    """Render raw stored text as Telegram-safe HTML for topic sections.

    Stateless; safe to call from handler/service layers. Arabic and English
    are handled identically (marker-based), so the formatter supports both
    without any language-specific branching.
    """

    @staticmethod
    def escape(text: str) -> str:
        """HTML-escape user content so it cannot break a Telegram message."""
        return html.escape(text, quote=True)

    @staticmethod
    def apply_bold(text: str) -> str:
        """Convert ``**bold**`` markdown to <b> tags (escape first).

        Convenience for short fragments (e.g. UI labels) that only need bold.
        """
        return _BOLD_RE.sub(r"<b>\1</b>", TextFormatter.escape(text))

    @classmethod
    def format_section(
        cls,
        text: str | None,
        _lang: str | None = None,
        section_key: str | None = None,
    ) -> str:
        """Render stored section content as Telegram-safe HTML.

        No automatic formatting is applied – the text is simply HTML‑escaped.
        The optional ``section_key`` and ``_lang`` parameters are accepted for API
        compatibility but are ignored.
        """
        if not text:
            return ""
        # Escape text to ensure safe HTML rendering. Preserve original whitespace.
        return html.escape(text, quote=True)

    @classmethod
    def _is_auto_heading(cls, lines: list[str], index: int) -> bool:
        """Whether the line at ``index`` is an unambiguous standalone heading.

        Conservative structural detection of plain-text headings in otherwise
        unmarked content: a short Arabic label line (``الآثار الجانبية``) or a
        short English noun-phrase title (``Pharmacokinetics``,
        ``Mechanism of Action``) that starts its own paragraph, has content
        after it, and cannot be read as a sentence.

        False positives are worse than missed headings, so anything ambiguous
        is left unchanged.
        """
        return cls._is_arabic_label(lines, index) or cls._is_english_title(
            lines, index
        )

    @classmethod
    def _is_arabic_label(cls, lines: list[str], index: int) -> bool:
        """Whether the line is a short, pure-Arabic standalone heading.

        A line is a heading only when ALL of these hold:

            - it is short (3..40 chars) and pure Arabic letters/spaces (no
              Latin, digits, punctuation or symbols),
            - it starts its own paragraph (first line, or after a blank line),
            - there is more content after it,
            - it cannot be read as a sentence (common verb/particle starters
              and dangling endings are excluded).
        """
        line = lines[index].strip()
        if not line:
            return False
        if not (3 <= len(line) <= 40):
            return False
        if not _ARABIC_LETTERS_RE.match(line):
            return False

        words = line.split()
        if not (1 <= len(words) <= 6):
            return False

        # Starts a paragraph (first line or preceded by a blank line).
        if index > 0 and lines[index - 1].strip():
            return False
        # There must be content after the heading.
        if not any(ln.strip() for ln in lines[index + 1 :]):
            return False

        first, last = words[0], words[-1]
        if first in _HEADING_START_DENY:
            return False
        if first.startswith("و"):  # leading waaw conjunction → continuation
            return False
        return last not in _HEADING_END_DENY

    @classmethod
    def _is_english_title(cls, lines: list[str], index: int) -> bool:
        """Whether the line is a short English noun-phrase standalone heading.

        Structural and conservative: Latin words only (no digits, punctuation
        or units), the first word capitalized, every other word either
        capitalized or a known title function-word, and no word that reads as a
        sentence (verbs, adverbs, determiners). ``The drug is rapidly
        metabolized.`` and ``Ketamine is a dissociative anesthetic`` therefore
        stay literal, while ``Pharmacokinetics`` / ``Side Effects`` /
        ``Mechanism of Action`` become headings.
        """
        line = lines[index].strip()
        if not line:
            return False
        if not (3 <= len(line) <= 60):
            return False
        if not _LATIN_TITLE_RE.match(line):
            return False

        words = line.split()
        if not (1 <= len(words) <= 6):
            return False

        # Starts a paragraph (first line or preceded by a blank line).
        if index > 0 and lines[index - 1].strip():
            return False
        # There must be content after the heading.
        if not any(ln.strip() for ln in lines[index + 1 :]):
            return False

        lowered = [word.lower() for word in words]
        if any(word in _TITLE_DENY_WORDS for word in lowered):
            return False
        if not words[0][:1].isupper():  # a title is capitalized
            return False
        # Every non-first word is either capitalized or a title function-word;
        # a lowercase content word reads as a sentence fragment.
        for word in words[1:]:
            if word[:1].isupper():
                continue
            if word.lower() in _TITLE_FUNCTION_WORDS:
                continue
            return False
        return True

    @staticmethod
    def _first_non_blank_index(lines: list[str]) -> int | None:
        """Index of the first non-blank line, or None when all lines are blank."""
        for j, ln in enumerate(lines):
            if ln.strip():
                return j
        return None

    @classmethod
    def _is_section_intro_heading(cls, lines: list[str], index: int) -> bool:
        """Whether ``index`` is the section's intro heading, given section context.

        Called only when a ``section_key`` was passed to ``format_section``.
        The section context relaxes the auto-heading language restrictions so
        the first line may contain Latin text, parentheses, drug names and more
        than a few words; the structural rules are unchanged and come first.
        The line must be the section's first meaningful line, must stand alone
        (a blank line separates it from the body, so a multi-line explanatory
        paragraph can never be mistaken for a title), must be followed by a
        content block, and must not read as a list item, bullet, explicit
        heading, manual-bold line, dosage line, punctuated sentence or colon
        directive. Ambiguous lines are left unchanged (false negatives preferred).
        """
        if cls._first_non_blank_index(lines) != index:
            return False
        line = lines[index].strip()
        if not line:
            return False
        # Standalone heading line: a blank line separates it from the body.
        if index + 1 >= len(lines) or lines[index + 1].strip():
            return False
        # There must be a content block after the heading.
        if not any(ln.strip() for ln in lines[index + 2 :]):
            return False
        # Explicit markdown headings, list markers and manual bold stay as-is.
        if _HEADING_RE.match(line) or cls._is_list_marker_line(line):
            return False
        if "**" in line:
            return False
        # Dosage lines and other numeric lead-ins are never headings.
        if line[0].isdigit():
            return False
        # A punctuated sentence or a colon directive is not a heading.
        if line.endswith(".") or ":" in line:
            return False
        words = line.split()
        if not words:
            return False
        first, last = words[0], words[-1]
        if first in _HEADING_START_DENY or first.startswith("و"):
            return False
        return last not in _HEADING_END_DENY

    @classmethod
    def _match_numbered(cls, line: str, lines: list[str], index: int) -> str | None:
        """Return a formatted numbered line, or None if no list marker matches.

        Spaced markers (``1. item`` / ``1) item``) are unambiguous list items
        unless the number reads as a year. A spaced marker that opens a
        paragraph block rather than joining a list run renders as a full-bold
        subsection heading (``<b>1. subsection</b>``). Compact markers
        (``1.item`` / ``1-item``) are only formatted when
        ``_is_compact_list_item`` confirms the content is a real list item
        rather than a numeric expression, and always stay number-only bold.
        """
        spaced = _NUMBERED_SPACED_RE.match(line)
        if spaced:
            marker, content = spaced.group(1), spaced.group(2)
            if cls._is_clear_list_number(marker):
                if cls._is_numbered_subsection(lines, index) and "<b>" not in line:
                    return f"<b>{marker} {content}</b>"
                return f"<b>{marker}</b> {_bold_terms(content)}"
            return None

        compact = _NUMBERED_COMPACT_RE.match(line)
        if compact:
            marker, content = compact.group(1), compact.group(2)
            context = cls._has_numbered_context(lines, index)
            if cls._is_compact_list_item(marker, content, context):
                return f"<b>{marker}</b> {_bold_terms(content)}"
            return None

        return None

    @classmethod
    def _is_numbered_subsection(cls, lines: list[str], index: int) -> bool:
        """Whether a spaced numbered line opens a subsection paragraph block.

        An isolated numbered marker (neither neighbouring line is itself a list
        marker) with non-list content following it reads as a subsection
        heading; a marker inside a consecutive list run stays a list item.
        """
        prev = cls._prev_non_blank(lines, index)
        if prev is not None and cls._is_list_marker_line(lines[prev]):
            return False
        nxt = cls._next_non_blank(lines, index)
        return nxt is not None and not cls._is_list_marker_line(lines[nxt])

    @staticmethod
    def _prev_non_blank(lines: list[str], index: int) -> int | None:
        """Index of the previous non-blank line, or None."""
        for j in range(index - 1, -1, -1):
            if lines[j].strip():
                return j
        return None

    @staticmethod
    def _next_non_blank(lines: list[str], index: int) -> int | None:
        """Index of the next non-blank line, or None."""
        for j in range(index + 1, len(lines)):
            if lines[j].strip():
                return j
        return None

    @staticmethod
    def _is_list_marker_line(line: str) -> bool:
        """Whether a line is itself a numbered or bullet list marker."""
        probe = line.strip()
        return bool(
            _NUMBERED_SPACED_RE.match(probe)
            or _NUMBERED_COMPACT_RE.match(probe)
            or _BULLET_RE.match(probe)
        )

    @staticmethod
    def _is_clear_list_number(marker: str) -> bool:
        """Spaced marker (``1.`` / ``1)``): a list number unless it is a year."""
        number = int(marker.rstrip(".)-"))
        return not (_NUMBERED_YEAR_MIN <= number <= _NUMBERED_YEAR_MAX)

    @classmethod
    def _has_numbered_context(cls, lines: list[str], index: int) -> bool:
        """Whether an adjacent non-blank line also opens with a numbered marker.

        Consecutive numbered lines are strong evidence of a real list, so a
        single isolated ambiguous line is judged more conservatively.
        """
        for j in (index - 1, index + 1):
            if 0 <= j < len(lines):
                probe = lines[j].strip()
                if not probe:
                    continue
                if _NUMBERED_SPACED_RE.match(probe) or _NUMBERED_COMPACT_RE.match(probe):
                    return True
        return False

    @classmethod
    def _is_compact_list_item(
        cls, marker: str, content: str, has_context: bool = False
    ) -> bool:
        """Whether a compact marker + content is a list item, not numeric text.

        Explicit LIST_MARKER vs NUMERIC_MEDICAL_EXPRESSION classification.
        Conservative on purpose: false negatives are preferred over false
        positives for ambiguous medical numeric content.

            - year markers (``2026.item``) → not a list
            - content starting with a digit or ``.`` is a decimal/range/unit
              continuation (``1.5-2.5mg/kg``, ``2.5mg``, ``4-12mg/kg/hour``,
              ``15-25%``) → not a list
            - multi-word content is unmistakably a list item → list
            - single-token content is a list item only when clearly textual
              (no digits, not a bare unit); a token containing digits
              (``2.H2O``) is accepted only when neighbouring lines are also
              numbered markers.
        """
        if not cls._is_clear_list_number(marker):
            return False
        if not content:
            return False
        if content[0].isdigit() or content[0] == ".":
            return False
        if len(content.split()) > 1:
            return True
        token = content
        if any(ch.isdigit() for ch in token):
            return has_context
        return token.lower() not in _UNIT_TOKENS

    @classmethod
    def _format_line(
        cls,
        lines: list[str],
        index: int,
        is_auto_heading: bool = False,
        is_section_heading: bool = False,
    ) -> str:
        """Apply formatting while preserving explicit ``**...**`` markup.

        The function first extracts any explicit bold spans (``**text**``) and
        replaces them with temporary placeholders. Automatic formatting -
        headings, list markers, conclusions, sub-scenarios, term emphasis - is
        applied only to the placeholder-free text. After all automatic rules
        have run, the original explicit markup is restored, ensuring manual
        formatting always wins.
        """
        # ------------------------------------------------------------------
        # 1️⃣ Protect explicit markdown bold (``**...**``) spans.
        # ------------------------------------------------------------------
        raw_line = lines[index]
        manual_spans: dict[str, str] = {}
        def _protect_manual(m: re.Match[str]) -> str:
            placeholder = f"@@MANUAL{len(manual_spans)}@@"
            # Store the HTML replacement for later restoration.
            manual_spans[placeholder] = f"<b>{m.group(1)}</b>"
            return placeholder
        # Replace all ``**text**`` occurrences with placeholders.
        line = re.sub(r"\*\*(.+?)\*\*", _protect_manual, raw_line)

        # ------------------------------------------------------------------
        # 2️⃣ Apply automatic formatting on the protected-free line.
        # ------------------------------------------------------------------
        heading = _HEADING_RE.match(line)
        if heading:
            result = f"<b>{heading.group(2).title()}</b>"
        else:
            numbered = cls._match_numbered(line, lines, index)
            if numbered is not None:
                result = numbered
            else:
                bullet = _BULLET_RE.match(line)
                if bullet:
                    result = f"<b>{bullet.group(1)}</b> {_bold_terms(bullet.group(2))}"
                elif cls._is_conclusion_line(line):
                    result = f"<u>{line}</u>"
                elif _SUBSCENARIO_RE.match(line):
                    result = f"<blockquote>{_bold_terms(line)}</blockquote>"
                elif is_auto_heading:
                    result = f"<blockquote>{line}</blockquote>"
                elif is_section_heading:
                    result = f"<blockquote>{_bold_terms(line)}</blockquote>"
                else:
                    result = _bold_terms(line)

        # ------------------------------------------------------------------
        # 3️⃣ Restore any explicit formatting placeholders.
        # ------------------------------------------------------------------
        for placeholder, html_fragment in manual_spans.items():
            result = result.replace(placeholder, html_fragment)
        return result

    @classmethod
    def _is_conclusion_line(cls, line: str) -> bool:
        """Whether the line opens with a conclusion prefix (with content after)."""
        return any(
            line.startswith(prefix) and len(line) > len(prefix)
            for prefix in _CONCLUSION_PREFIXES
        )

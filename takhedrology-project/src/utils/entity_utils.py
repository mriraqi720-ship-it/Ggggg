import json
import html
from typing import List, Tuple

from telegram import MessageEntity, User

# Mapping from Telegram MessageEntity type to HTML tag for rendering
_ENTITY_TAGS = {
    MessageEntity.BOLD: "b",
    MessageEntity.ITALIC: "i",
    MessageEntity.UNDERLINE: "u",
    MessageEntity.STRIKETHROUGH: "s",
    MessageEntity.CODE: "code",
    MessageEntity.PRE: "pre",
    MessageEntity.BLOCKQUOTE: "blockquote",
    MessageEntity.EXPANDABLE_BLOCKQUOTE: "blockquote",
    # Spoiler etc. not supported in HTML rendering here
}

def _utf16_to_str_index(text: str, utf16_offset: int) -> int:
    """Convert a UTF‑16 offset to a Python string index.
    Characters outside the BMP (e.g., emoji) occupy two UTF‑16 code units.
    """
    count = 0
    for i, ch in enumerate(text):
        # BMP characters count as 1, others as 2 code units
        inc = 2 if ord(ch) > 0xFFFF else 1
        if count + inc > utf16_offset:
            return i
        count += inc
    return len(text)

def _slice_by_utf16(text: str, offset: int, length: int) -> str:
    start = _utf16_to_str_index(text, offset)
    end = _utf16_to_str_index(text, offset + length)
    return text[start:end]

def _utf16_len(text: str) -> int:
    """Return the length of ``text`` in UTF‑16 code units."""
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text)

def shift_entities_for_stripped(
    original: str, stripped: str, entities: list[MessageEntity]
) -> list[MessageEntity]:
    """Rebase entity offsets to match ``stripped`` (a whitespace-stripped copy of ``original``).

    Telegram computes MessageEntity offsets against the full message text. When a
    caller strips the text (``text.strip()``) before saving, the stored text is
    shorter while entity offsets still point into the unstripped string. This
    helper shifts every entity by the number of leading UTF‑16 code units removed
    and clamps entity lengths to the stripped text, so author-selected formatting
    survives stripping instead of being silently lost.
    """
    if not entities or original == stripped:
        return list(entities)
    leading = original[: len(original) - len(original.lstrip())]
    shift = _utf16_len(leading)
    text_len_utf16 = _utf16_len(stripped)
    out: list[MessageEntity] = []
    for e in entities:
        offset = e.offset - shift
        if offset < 0 or offset > text_len_utf16:
            continue
        length = min(e.length, text_len_utf16 - offset)
        if length <= 0:
            continue
        out.append(MessageEntity(type=e.type, offset=offset, length=length))
    return out

def serialize_entities(entities: List[MessageEntity]) -> List[dict]:
    """Serialize MessageEntity objects into JSON‑compatible dicts.
    Only the most common fields are kept – extra fields are stored if present.
    """
    serialized = []
    for e in entities:
        d = {
            "type": e.type,
            "offset": e.offset,
            "length": e.length,
        }
        if getattr(e, "url", None):
            d["url"] = e.url
        if getattr(e, "user", None):
            # Store only user id – sufficient for TEXT_MENTION
            d["user_id"] = e.user.id
        if getattr(e, "language", None):
            d["language"] = e.language
        if getattr(e, "custom_emoji_id", None):
            d["custom_emoji_id"] = e.custom_emoji_id
        if getattr(e, "unix_time", None):
            d["unix_time"] = e.unix_time
        serialized.append(d)
    return serialized

def deserialize_entities(data: List[dict]) -> List[MessageEntity]:
    """Convert stored dicts back into MessageEntity objects.
    Missing optional fields are ignored.
    """
    entities: List[MessageEntity] = []
    for d in data:
        kwargs = {
            "type": d["type"],
            "offset": d["offset"],
            "length": d["length"],
        }
        if "url" in d:
            kwargs["url"] = d["url"]
        if "user_id" in d:
            # Build a minimal User object with just the id – other fields are optional
            kwargs["user"] = User(id=d["user_id"], is_bot=False, first_name="", username=None)
        if "language" in d:
            kwargs["language"] = d["language"]
        if "custom_emoji_id" in d:
            kwargs["custom_emoji_id"] = d["custom_emoji_id"]
        if "unix_time" in d:
            kwargs["unix_time"] = d["unix_time"]
        entities.append(MessageEntity(**kwargs))
    return entities

def encode_section_content(text: str, entities: List[MessageEntity] | None = None) -> str:
    """Encode section content for storage.
    If there are no entities, the raw text is stored unchanged (backward compatible).
    If entities exist, a JSON object ``{"text": ..., "entities": ...}`` is stored.
    """
    if not entities:
        return text
    payload = {
        "text": text,
        "entities": serialize_entities(entities),
    }
    return json.dumps(payload, ensure_ascii=False)

def decode_section_content(stored: str) -> Tuple[str, List[MessageEntity]]:
    """Decode stored section content.
    Returns a tuple (text, entities). If the stored value does not contain JSON
    with the expected keys, it is treated as plain text with no entities.
    """
    try:
        data = json.loads(stored)
        if isinstance(data, dict) and "text" in data:
            text = data.get("text", "")
            entities_data = data.get("entities", [])
            entities = deserialize_entities(entities_data)
            return text, entities
    except Exception:
        pass
    # Fallback – treat as plain text with no entities
    return stored, []

def apply_entities_to_html(text: str, entities: List[MessageEntity]) -> str:
    """Render text with MessageEntity formatting as HTML.

    Treats entities as formatting ranges over ONE underlying text string.
    Overlapping and nested entities are merged so the source text never
    appears more than once. Unsupported entity types are ignored for
    formatting but still consume their range (no duplication).

    Supported overlapping/nested cases:
      - multiple entities on the exact same range → nested tags
      - nested entities (one inside another) → split into tagged segments
      - partially overlapping entities → split at every boundary
      - non-overlapping entities → independent tagged segments
    """
    if not entities:
        return html.escape(text, quote=True)

    # Keep only entities that fall within the text bounds.
    text_len_utf16 = sum(2 if ord(ch) > 0xFFFF else 1 for ch in text)
    valid_entities = [
        e for e in entities
        if e.offset >= 0 and e.length > 0 and e.offset + e.length <= text_len_utf16
    ]
    if not valid_entities:
        return html.escape(text, quote=True)

    # Build sorted list of unique UTF-16 boundaries (start and end of every entity).
    boundaries: set[int] = {0, text_len_utf16}
    for e in valid_entities:
        boundaries.add(e.offset)
        boundaries.add(e.offset + e.length)
    sorted_boundaries = sorted(boundaries)

    parts: List[str] = []
    for i in range(len(sorted_boundaries) - 1):
        seg_start_utf = sorted_boundaries[i]
        seg_end_utf = sorted_boundaries[i + 1]
        if seg_start_utf >= seg_end_utf:
            continue

        # Convert UTF-16 boundaries to Python string indices.
        str_start = _utf16_to_str_index(text, seg_start_utf)
        str_end = _utf16_to_str_index(text, seg_end_utf)
        segment = text[str_start:str_end]
        if not segment:
            continue

        # Collect all entities active in this segment (sorted by open order then type).
        active = [
            e for e in valid_entities
            if e.offset <= seg_start_utf and e.offset + e.length >= seg_end_utf
        ]
        # Sort by open offset (earlier-opening wraps outside), then by length desc
        # so longer entities wrap shorter ones when they start together.
        active.sort(key=lambda e: (e.offset, -(e.offset + e.length)))

        # Build the tag pair stack: opening tags then closing tags (reversed).
        open_tags: list[str] = []
        close_tags: list[str] = []
        for e in active:
            tag = _ENTITY_TAGS.get(e.type)
            if tag:
                open_tags.append(f"<{tag}>")
                close_tags.append(f"</{tag}>")

        escaped_segment = html.escape(segment, quote=True)
        parts.append("".join(open_tags) + escaped_segment + "".join(reversed(close_tags)))

    return "".join(parts)

"""Deterministic rule-based entity extraction engine for user utterances."""

import re
import uuid
from typing import Any

from mj.entities.models import Entity, EntityType
from mj.entities.normalizer import EntityNormalizer


class EntityExtractor:
    """Extracts typed entities (apps, websites, files, paths, search queries, percentages, people) from text."""

    def __init__(self, normalizer: EntityNormalizer | None = None) -> None:
        self.normalizer = normalizer or EntityNormalizer()

    # Common Regex Patterns
    _EMAIL_RE = re.compile(r"\b[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+\b")
    _FILE_RE = re.compile(r"\b[\w-]+\.(?:pdf|txt|docx|xlsx|py|js|ts|json|png|jpg|mp3|mp4|zip)\b", re.IGNORECASE)
    _PATH_RE = re.compile(r"\b[A-Za-z]:\\(?:[\w-]+\\)*[\w.-]*\b")
    _PERCENTAGE_RE = re.compile(r"\b(\d+)\s*%(?!\w)|\b(\d+)\s*percent\b", re.IGNORECASE)
    _NUMBER_COMMAND_RE = re.compile(
        r"\b(?:volume|brightness|sound)\s+(\d+)\b|\b(\d+)\s+(?:kar do|karo)\b", re.IGNORECASE
    )
    _TIME_RE = re.compile(r"\b(\d{1,2})\s*(?:baje|am|pm|o'clock)\b", re.IGNORECASE)
    _DURATION_RE = re.compile(r"\b(\d+)\s*(?:minute|min|minutes|hour|hours|ghante|second|seconds|sec)\b", re.IGNORECASE)
    _DATE_RE = re.compile(r"\b(aaj|kal|parso|today|tomorrow|yesterday|next monday|next week)\b", re.IGNORECASE)
    _PERSON_RE = re.compile(r"\b([A-Z][a-z]+)\s+ko\s+(?:mail|email|message|bhejo)\b", re.IGNORECASE)

    # Complex Folder/Path Patterns
    _FOLDER_CREATION_RE = re.compile(
        r"\b(downloads|documents|desktop|pictures|videos|music)\s+(?:mein|in)\s+(\w+)\s+(?:folder|directory)\b",
        re.IGNORECASE,
    )

    def extract(self, text: str) -> list[Entity]:
        """Execute deterministic extraction pipeline on given text string."""
        entities: list[Entity] = []
        lower = text.lower()
        extracted_spans: list[tuple[int, int]] = []

        def add_entity(
            e_type: EntityType,
            val: Any,
            norm_val: str,
            src: str,
            match: re.Match | None = None,
            attrs: dict[str, Any] | None = None,
            conf: float = 1.0,
        ):
            start = match.start() if match else None
            end = match.end() if match else None
            entities.append(
                Entity(
                    entity_id=f"ent-{uuid.uuid4().hex[:8]}",
                    entity_type=e_type,
                    value=val,
                    normalized_value=norm_val,
                    source_text=src,
                    confidence=conf,
                    position_start=start,
                    position_end=end,
                    attributes=attrs or {},
                )
            )
            if start is not None and end is not None:
                extracted_spans.append((start, end))

        # 1. Email Extraction
        for match in self._EMAIL_RE.finditer(text):
            raw = match.group(0)
            add_entity(EntityType.EMAIL_RECIPIENT, raw, raw.lower(), raw, match=match)

        # 2. File Extraction
        for match in self._FILE_RE.finditer(text):
            raw = match.group(0)
            ext = raw.split(".")[-1].lower() if "." in raw else ""
            add_entity(EntityType.FILE, raw, raw, raw, match=match, attrs={"extension": ext})

        # 3. Path Extraction (e.g. C:\Users\... or D:\MJ\docs)
        for match in self._PATH_RE.finditer(text):
            raw = match.group(0)
            add_entity(EntityType.PATH, raw, raw, raw, match=match)

        # 4. Folder Creation Pattern (e.g. "Downloads mein MJ folder bana do")
        folder_match = self._FOLDER_CREATION_RE.search(text)
        if folder_match:
            loc_raw = folder_match.group(1)
            folder_raw = folder_match.group(2)
            add_entity(
                EntityType.PATH,
                loc_raw,
                self.normalizer.normalize_folder_or_path(loc_raw),
                loc_raw,
                attrs={"is_container": True},
            )
            add_entity(EntityType.FOLDER, folder_raw, folder_raw, folder_raw, attrs={"action": "create"})

        # 4b. Standalone Location / Folder Mentions (e.g. "Downloads kholo", "Desktop open karo")
        for folder_key, canonical_name in self.normalizer.FOLDER_MAP.items():
            pattern = r"\b" + re.escape(folder_key) + r"\b"
            for match in re.finditer(pattern, lower):
                start, end = match.start(), match.end()
                if not any(s <= start and end <= e for (s, e) in extracted_spans):
                    raw = text[start:end]
                    add_entity(EntityType.LOCATION, canonical_name, canonical_name, raw, match=match)
                break

        # 5. Percentage Extraction
        for match in self._PERCENTAGE_RE.finditer(text):
            raw = match.group(0)
            val, norm = self.normalizer.normalize_percentage(raw)
            add_entity(EntityType.PERCENTAGE, val, norm, raw, match=match, attrs={"unit": "%"})

        # 6. Number Extraction
        for match in self._NUMBER_COMMAND_RE.finditer(text):
            raw_val = match.group(1) or match.group(2)
            if raw_val and not any(e.entity_type == EntityType.PERCENTAGE for e in entities):
                add_entity(EntityType.NUMBER, int(raw_val), raw_val, match.group(0), match=match)

        # 7. Website Extraction
        for site_key in self.normalizer.WEBSITE_MAP:
            pattern = r"\b" + re.escape(site_key) + r"\b"
            for match in re.finditer(pattern, lower):
                raw = text[match.start() : match.end()]
                norm = self.normalizer.normalize_website(raw)
                add_entity(EntityType.WEBSITE, norm, norm, raw, match=match)
                break

        # 8. Application Extraction
        for app_key in self.normalizer.APP_MAP:
            pattern = r"\b" + re.escape(app_key) + r"\b"
            for match in re.finditer(pattern, lower):
                # Ensure it's not already extracted as website (e.g. spotify)
                if not any(
                    e.entity_type == EntityType.WEBSITE
                    and e.normalized_value == self.normalizer.normalize_application(app_key)
                    for e in entities
                ):
                    raw = text[match.start() : match.end()]
                    norm = self.normalizer.normalize_application(raw)
                    add_entity(EntityType.APPLICATION, norm, norm, raw, match=match)
                break

        # 9. Search Query Extraction
        search_kw_re = re.compile(r"\b(?:search|dhoondo|khojo)\b", re.IGNORECASE)
        if search_kw_re.search(text):
            cleaned = search_kw_re.sub("", text)
            cleaned = re.sub(
                r"\b(?:karo|kardo|karna|please|for|pe|par|in|ke|latest|papers)\b", "", cleaned, flags=re.IGNORECASE
            ).strip()
            for e in entities:
                if e.entity_type in {EntityType.WEBSITE, EntityType.APPLICATION}:
                    cleaned = re.sub(r"\b" + re.escape(e.source_text) + r"\b", "", cleaned, flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"[^\w\s]", "", cleaned).strip()
            if cleaned and not any(e.entity_type == EntityType.SEARCH_QUERY for e in entities):
                add_entity(EntityType.SEARCH_QUERY, cleaned.title(), cleaned.title(), text)

        # 10. Person Extraction
        person_match = self._PERSON_RE.search(text)
        if person_match:
            person_name = person_match.group(1).strip().title()
            add_entity(EntityType.PERSON, person_name, person_name, person_match.group(1), match=person_match)

        # 11. Date / Time / Duration
        for match in self._DATE_RE.finditer(text):
            raw = match.group(0)
            add_entity(EntityType.DATE, raw.lower(), raw.title(), raw, match=match)

        for match in self._TIME_RE.finditer(text):
            raw = match.group(0)
            add_entity(EntityType.TIME, raw, raw, raw, match=match)

        for match in self._DURATION_RE.finditer(text):
            raw = match.group(0)
            add_entity(EntityType.DURATION, raw, raw, raw, match=match)

        return entities

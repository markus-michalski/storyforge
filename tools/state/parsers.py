"""Markdown and YAML frontmatter parsers for StoryForge project files.

Scope (Phase 5 / Issue #283):
- Book, chapter, character, series, and person file parsing (YAML frontmatter)
- Status normalization and rank helpers
- Word counting and book-status derivation from chapter aggregates

NOT in scope — these live in SQLite (Issues #280–#282):
- Writing Discoveries (author_discoveries table)
- Character snapshots (character_snapshots table)
- Book rules / callbacks (book_rules table)
- Sessions (sessions table)
- Canon facts (canon_facts table)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from tools.db.connection import _normalize_series_value

# Pre-compiled patterns
_RE_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Extract YAML frontmatter and body from markdown text.

    Returns (metadata_dict, body_text).
    """
    match = _RE_FRONTMATTER.match(text)
    if not match:
        return {}, text

    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        meta = {}

    body = text[match.end() :]
    return meta, body


def parse_book_readme(path: Path) -> dict[str, Any]:
    """Parse a book project README.md into structured data."""
    text = path.read_text(encoding="utf-8")
    meta, _body = parse_frontmatter(text)

    return {
        "slug": path.parent.name,
        "title": meta.get("title", path.parent.name),
        "author": meta.get("author", ""),
        "genres": meta.get("genres", []),
        "book_type": meta.get("book_type", "novel"),
        # Path E (#54): broad category orthogonal to book_type length class.
        # Default "fiction" preserves backwards compat for books written pre-#54.
        "book_category": meta.get("book_category", "fiction"),
        "status": _normalize_book_status(meta.get("status", "Idea")),
        "language": meta.get("language", "en"),
        "target_word_count": meta.get("target_word_count", 0),
        # A YAML-null `series:` key (present, no value) parses to Python
        # None — meta.get("series", "") only applies its default when the
        # key is *absent*, not when it's present-but-null, so this would
        # otherwise carry a literal None through to get_book_full()/
        # list_books()/the indexer (Issue #588 — mirrors #584's
        # _normalize_series_value() fix for get_book_series_slug()).
        "series": _normalize_series_value(meta.get("series")),
        "series_number": meta.get("series_number", 0),
        "description": meta.get("description", ""),
        "author_writing_mode": meta.get("author_writing_mode", ""),
        "created": str(meta.get("created", "")),
        "updated": str(meta.get("updated", "")),
    }


def parse_chapter_readme(path: Path) -> dict[str, Any]:
    """Parse chapter metadata for the chapter at ``path.parent``.

    Resolution order (Issue #16): a sibling ``chapter.yaml`` is the preferred
    source of truth. If absent or empty, fall back to the README's YAML
    frontmatter. This lets books scaffolded with a separate metadata file work
    transparently alongside the README-frontmatter convention.
    """
    text = path.read_text(encoding="utf-8")
    readme_meta, _body = parse_frontmatter(text)

    chapter_yaml = path.parent / "chapter.yaml"
    yaml_meta: dict[str, Any] = {}
    if chapter_yaml.exists():
        try:
            loaded = yaml.safe_load(chapter_yaml.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                yaml_meta = loaded
        except yaml.YAMLError:
            yaml_meta = {}

    # chapter.yaml wins; README frontmatter only fills missing keys
    meta = {**readme_meta, **yaml_meta}

    # Common alternate field names found in older/manual scaffolds
    pov = meta.get("pov_character") or meta.get("pov", "")

    return {
        "slug": path.parent.name,
        "title": meta.get("title", path.parent.name),
        "number": meta.get("number", _extract_number(path.parent.name)),
        "status": _normalize_chapter_status(meta.get("status", "Outline")),
        "pov_character": pov,
        "summary": meta.get("summary", ""),
        "word_count_target": meta.get("word_count_target", 0),
        # Issue #479: per-chapter revision sub-phase tracking. Written by
        # chapter-reviewer/chapter-humanizer/chapter-proofreader via update_field()
        # on chapter.yaml after each pass completes. Absent (pre-existing chapters,
        # or update_field's quoted-string round-trip) defaults to False.
        "reviewer_pass_done": _parse_bool_flag(meta.get("reviewer_pass_done", False)),
        "humanizer_pass_done": _parse_bool_flag(meta.get("humanizer_pass_done", False)),
        "proofreader_pass_done": _parse_bool_flag(meta.get("proofreader_pass_done", False)),
    }


def _parse_bool_flag(value: Any) -> bool:
    """Coerce a YAML-round-tripped flag to a real bool.

    ``update_field()`` always writes values as YAML strings (Issue #372's
    surgical patcher renders every value via ``yaml.safe_dump``, which quotes
    ``"true"``/``"false"`` to avoid bool ambiguity on reload) — so a flag set
    via ``update_field(..., "true")`` round-trips as the Python string
    ``"true"``, not the bool ``True``. Also accepts a native bool for callers
    that write chapter.yaml directly.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def parse_character_file(path: Path) -> dict[str, Any]:
    """Parse a character markdown file into structured data."""
    text = path.read_text(encoding="utf-8")
    meta, _body = parse_frontmatter(text)

    return {
        "slug": path.stem,
        "name": meta.get("name", path.stem),
        "role": meta.get("role", "supporting"),
        "status": _normalize_character_status(meta.get("status", "Concept")),
        "age": meta.get("age", ""),
        "gender": meta.get("gender", ""),
        "description": meta.get("description", ""),
    }


# Path E #59: real-person schema for memoir books. Distinct from the fiction
# character schema — there is no ``role`` (no protagonist/antagonist), no
# arc fields. Instead: relationship to the memoirist, ethics-relevant
# category, consent posture, and anonymization decision. Mirrors the
# four-category model in book_categories/memoir/craft/real-people-ethics.md.

# Allowed values — kept here so parsers, validators, and the create_person
# MCP tool stay aligned. memoir-ethics-checker (#65) consumes these too.
_ALLOWED_PERSON_CATEGORIES: tuple[str, ...] = (
    "public-figure",
    "private-living-person",
    "deceased",
    "anonymized-or-composite",
)
_ALLOWED_CONSENT_STATUSES: tuple[str, ...] = (
    "confirmed-consent",
    "pending",
    "not-required",
    "refused",
    "not-asking",
)
_ALLOWED_ANONYMIZATION_LEVELS: tuple[str, ...] = (
    "none",
    "partial",
    "pseudonym",
    "composite",
)

# Path E #58: memoir books use one of four structure types instead of
# fiction's three-act / hero's-journey / etc. catalog. plot-architect
# (memoir mode) lets the user pick; downstream skills (chapter-writer #57,
# rolling-planner) consume the choice from plot/structure.md frontmatter.
# Reference: book_categories/memoir/craft/memoir-structure-types.md.
_ALLOWED_MEMOIR_STRUCTURE_TYPES: tuple[str, ...] = (
    "chronological",
    "thematic",
    "braided",
    "vignette",
)


def is_valid_person_category(value: str) -> bool:
    return value in _ALLOWED_PERSON_CATEGORIES


def is_valid_consent_status(value: str) -> bool:
    return value in _ALLOWED_CONSENT_STATUSES


def is_valid_anonymization(value: str) -> bool:
    return value in _ALLOWED_ANONYMIZATION_LEVELS


def is_valid_memoir_structure_type(value: str) -> bool:
    return value in _ALLOWED_MEMOIR_STRUCTURE_TYPES


def parse_person_file(path: Path) -> dict[str, Any]:
    """Parse a real-person markdown file (memoir mode) into structured data.

    Schema lives in `book_categories/memoir/craft/real-people-ethics.md`:
    - relationship: free-text relationship to the memoirist
    - person_category: one of ``_ALLOWED_PERSON_CATEGORIES``
    - consent_status: one of ``_ALLOWED_CONSENT_STATUSES``
    - anonymization: one of ``_ALLOWED_ANONYMIZATION_LEVELS``
    - real_name: only set when anonymization != "none" (kept private)

    Unknown values are passed through as-is so memoir-ethics-checker (#65)
    can flag them. The parser does not reject malformed files — it only
    surfaces what is on disk.
    """
    text = path.read_text(encoding="utf-8")
    meta, _body = parse_frontmatter(text)

    return {
        "slug": path.stem,
        "name": meta.get("name", path.stem),
        "relationship": meta.get("relationship", ""),
        "person_category": meta.get("person_category", ""),
        "consent_status": meta.get("consent_status", ""),
        "anonymization": meta.get("anonymization", "none"),
        "real_name": meta.get("real_name", ""),
        "status": _normalize_character_status(meta.get("status", "Concept")),
        "description": meta.get("description", ""),
    }


def parse_author_profile(path: Path) -> dict[str, Any]:
    """Parse an author profile.md into structured data — Issue #281 / #294.

    Writing Discoveries are no longer parsed from Markdown; they are read
    from the author_discoveries SQLite table by get_author() in the router.
    ``writing_discoveries`` is omitted here so the state cache does not carry
    stale Markdown data — the router always merges fresh DB rows before
    returning get_author() responses.

    ``style_notes`` contains the profile body above ``## Writing Discoveries``
    (Voice tables, Tone Profile, Signature Moves, Dialog Voice, etc.) — rich
    hand-crafted content that has never been in the DB and must be surfaced to
    chapter-writer and author-check via get_author() (Issue #294).
    """
    text = path.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)

    # Strip ## Writing Discoveries section — that content lives in DB (Issue #281).
    # Everything above it (Voice tables, Tone Profile, Signature Moves) becomes style_notes.
    discoveries_match = re.search(r"^## Writing Discoveries\b", body, re.MULTILINE)
    style_notes = body[: discoveries_match.start()].strip() if discoveries_match else body.strip()

    return {
        "slug": path.parent.name,
        "name": meta.get("name", path.parent.name),
        "primary_genres": meta.get("primary_genres", []),
        "narrative_voice": meta.get("narrative_voice", "third-limited"),
        "tense": meta.get("tense", "past"),
        "tone": meta.get("tone", []),
        "sentence_style": meta.get("sentence_style", "varied"),
        "vocabulary_level": meta.get("vocabulary_level", "moderate"),
        "dialog_style": meta.get("dialog_style", "naturalistic"),
        "pacing": meta.get("pacing", "tension-driven"),
        "themes": meta.get("themes", []),
        "influences": meta.get("influences", []),
        "avoid": meta.get("avoid", []),
        "author_writing_mode": meta.get("author_writing_mode", "outliner"),
        "created": str(meta.get("created", "")),
        "updated": str(meta.get("updated", "")),
        "style_notes": style_notes,
        "dialog_ratio_target": meta.get("dialog_ratio_target", ""),
        "fragment_ratio_target": meta.get("fragment_ratio_target", ""),
        "single_line_paragraph_ratio_target": meta.get("single_line_paragraph_ratio_target", ""),
        "avg_sentence_length_target": meta.get("avg_sentence_length_target", ""),
        # Language fields: written via update_author() since create_author() itself has no
        # language params, but never projected here before (found via create-author's
        # skill-eval live tier) — every skill reading state via get_author() (the mandated
        # read path per Important Rule 1 in reference/plugin-spec.md) got an empty/missing field even though profile.md
        # had the real value, e.g. the proofreader's native_language-aware explanations.
        "native_language": meta.get("native_language", ""),
        "preferred_writing_language": meta.get("preferred_writing_language", ""),
        # Memoir-specific (create-author memoir mode). Same gap: written correctly to
        # profile.md frontmatter, silently dropped by get_author() before this fix — meaning
        # chapter-writer-memoir and memoir-ethics-checker could never actually see off_limits
        # decisions to enforce them, despite create-author's own docs promising they would.
        "subject_position": meta.get("subject_position", ""),
        "relationship_to_material": meta.get("relationship_to_material", ""),
        "off_limits": meta.get("off_limits", []),
    }


def parse_series_readme(path: Path) -> dict[str, Any]:
    """Parse a series README.md into structured data."""
    text = path.read_text(encoding="utf-8")
    meta, _body = parse_frontmatter(text)

    return {
        "slug": path.parent.name,
        "title": meta.get("title", path.parent.name),
        "genres": meta.get("genres", []),
        "planned_books": meta.get("planned_books", 0),
        "status": meta.get("status", "Planning"),
        "description": meta.get("description", ""),
    }


def count_words_in_file(path: Path) -> int:
    """Count words in a markdown file (body only, no frontmatter)."""
    if not path.exists():
        return 0
    text = path.read_text(encoding="utf-8")
    _, body = parse_frontmatter(text)
    return len(body.split())


def _extract_number(dirname: str) -> int:
    """Extract number from dirname like '01-the-beginning'."""
    match = re.match(r"^(\d+)", dirname)
    return int(match.group(1)) if match else 0


# --- Status normalization ---

_BOOK_STATUS_MAP = {
    "idea": "Idea",
    "concept": "Concept",
    "research": "Research",
    "plot outlined": "Plot Outlined",
    "characters created": "Characters Created",
    "world built": "World Built",
    "drafting": "Drafting",
    "revision": "Revision",
    "editing": "Editing",
    "proofread": "Proofread",
    "export ready": "Export Ready",
    "published": "Published",
}

_CHAPTER_STATUS_MAP = {
    "outline": "Outline",
    "draft": "Draft",
    "revision": "Revision",
    "polished": "Polished",
    "final": "Final",
}

_CHARACTER_STATUS_MAP = {
    "concept": "Concept",
    "profile": "Profile",
    "backstory": "Backstory",
    "arc defined": "Arc Defined",
    "final": "Final",
}


def _normalize_book_status(raw: str) -> str:
    """Normalize book status string to canonical form."""
    if not raw:
        return "Idea"
    return _BOOK_STATUS_MAP.get(raw.strip().lower(), raw.strip())


def _normalize_chapter_status(raw: str) -> str:
    """Normalize chapter status string to canonical form."""
    if not raw:
        return "Outline"
    return _CHAPTER_STATUS_MAP.get(raw.strip().lower(), raw.strip())


def _normalize_character_status(raw: str) -> str:
    """Normalize character status string to canonical form."""
    if not raw:
        return "Concept"
    return _CHARACTER_STATUS_MAP.get(raw.strip().lower(), raw.strip())


# Issue #19: derive book-level status from chapter aggregates so books don't
# stay stuck at "Idea" after the user starts drafting.

# Ordered book-status progression (lowest → highest). Statuses missing from
# this list rank as 0 so unknown custom statuses pass through untouched.
_BOOK_STATUS_RANK = [
    "Idea",
    "Concept",
    "Research",
    "Plot Outlined",
    "Characters Created",
    "World Built",
    "Drafting",
    "Revision",
    "Editing",
    "Proofread",
    "Export Ready",
    "Published",
]


def _book_status_rank(status: str) -> int:
    try:
        return _BOOK_STATUS_RANK.index(status)
    except ValueError:
        return 0


def is_chapter_drafted(status: str) -> bool:
    """Return True if a chapter status indicates *any* progress past outline.

    Tolerant of case and unknown values: anything other than ``"outline"``
    (case-insensitive) counts as drafted. This lets non-canonical statuses
    like ``"review"`` from a user's chapter.yaml be recognized correctly.
    """
    if not status:
        return False
    return status.strip().lower() != "outline"


# Chapter-status ranks for tier derivation. Canonical progression:
# Outline (0) → Draft (1) → Revision (2) → Polished (3) → Final (4).
# Common synonyms map to their semantic rank without changing the
# displayed string (the parser preserves the literal user value).
_CHAPTER_RANK: dict[str, int] = {
    "outline": 0,
    "draft": 1,
    "drafting": 1,
    "revision": 2,
    "review": 2,  # user-friendly alias: "Erstentwurf fertig, wartet auf Revision"
    "reviewed": 2,
    "polished": 3,
    "polishing": 3,
    "final": 4,
    "done": 4,
}


def _chapter_rank(status: str) -> int:
    """Map a chapter status to a rank for tier derivation.

    Unknown statuses rank as Draft (1): they're clearly past Outline but
    we can't safely assume they've reached Revision without a known alias.
    """
    if not status:
        return 0
    return _CHAPTER_RANK.get(status.strip().lower(), 1)


def derive_book_status(current: str, chapters: dict[str, Any]) -> str:
    """Derive the effective book status from chapter state.

    Only escalates forward — never moves the book backward. Rules (Issue #21):

    * ``Drafting`` — any chapter past Outline
    * ``Revision`` — every chapter at Revision rank or higher (incl. ``review``)
    * ``Proofread`` — every chapter Final

    Higher tiers (``Editing``, ``Export Ready``, ``Published``) remain
    explicit: they require qualitative judgment beyond chapter aggregation.
    ``Editing`` in particular is intentionally skipped — its distinction
    from Revision is too fuzzy to auto-derive predictably.
    """
    current = current or "Idea"
    if not chapters:
        return current

    ranks = [_chapter_rank(c.get("status", "")) for c in chapters.values()]
    min_rank = min(ranks)
    max_rank = max(ranks)

    if min_rank >= 4:  # all Final
        derived = "Proofread"
    elif min_rank >= 2:  # all Revision-rank or higher (review, Polished, Final)
        derived = "Revision"
    elif max_rank >= 1:  # any non-Outline
        derived = "Drafting"
    else:  # all Outline
        return current

    if _book_status_rank(current) < _book_status_rank(derived):
        return derived
    return current

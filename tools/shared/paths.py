"""Path resolution utilities for StoryForge."""

from __future__ import annotations

import functools
import inspect
import json
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

_F = TypeVar("_F", bound=Callable[..., str])

# Audit H2 (#116): characters and patterns that must never appear in a slug
# accepted by an MCP tool. Path separators escape into sibling directories;
# `..` walks up the tree; null bytes can fool C-level path handling; a
# leading dot lets an attacker target dotfiles inside the project root.
# `:` is a Windows drive-letter/NTFS-alternate-data-stream marker — on
# Windows, pathlib silently discards everything before a `<drive>:` segment
# when composing paths with `/`, so e.g. `Path("D:/root") / "C:evil.md"`
# resolves to `C:evil.md` in the process's current directory, entirely
# outside `root` (issue #524 code review, finding M-3). Same-drive slugs
# like `"C:evil"` don't escape but silently desync the stored value from
# the actual filename, which pathlib strips the prefix from on join.
_UNSAFE_SLUG_CHARS = ("/", "\\", "\x00", ":")


class SlugValidationError(ValueError):
    """Raised by :func:`_validate_slug` when a slug fails a safety check.

    Subclasses ``ValueError`` so every existing ``except ValueError`` handler
    in this codebase keeps working unchanged. New code — in particular
    :func:`catch_slug_value_error` — catches this specifically instead of
    bare ``ValueError``, so it can't accidentally swallow an unrelated
    ``ValueError`` raised for a different reason deeper in a tool function's
    call graph (e.g. an internal invariant check, a bad enum value) and
    report it as if it were a slug-validation failure (Issue #523 code
    review, finding M-1).
    """


def _validate_slug(slug: str, name: str = "slug") -> str:
    """Reject slugs that could escape their containing directory.

    Empty slugs pass through — callers use them as a "no chapter / no
    component" marker. Any non-empty slug is checked for separators,
    traversal sequences, null bytes, and leading dots. Raises
    ``SlugValidationError`` (a ``ValueError`` subclass) with an actionable
    message on rejection.
    """
    if not slug:
        return slug
    if any(ch in slug for ch in _UNSAFE_SLUG_CHARS) or ".." in slug or slug.startswith("."):
        # %r (not %s): the rejected slug is untrusted and may itself contain
        # newlines — logged verbatim via %s it could forge extra log lines
        # (issue #533 code review, finding M-4). %r escapes control chars.
        logger.warning("rejected %s: %r", name, slug)
        raise SlugValidationError(
            f"Invalid {name} '{slug}': must not contain path separators, ':', '..', "
            "null bytes, or start with '.'"
        )
    return slug


def catch_slug_value_error(func: _F) -> _F:
    """Convert an escaping :class:`SlugValidationError` into this codebase's
    standard ``{"error": ...}`` JSON response (Issue #523).

    MCP tool functions call the ``resolve_*_path()`` helpers in this module,
    which raise ``SlugValidationError`` via :func:`_validate_slug` on a null
    byte, ``..``, a path separator, or a leading dot. Without this decorator
    that propagates as a raw, unhandled server exception instead of the
    JSON error contract every other validation failure in this codebase
    already returns (Issue #523). Applied to every MCP tool function that
    reaches a ``resolve_*_path()`` helper (or an equivalent local slug
    guard, e.g. ``routers/ideas.py``'s ``_idea_path()``);
    ``tests/server/test_catch_slug_value_error_coverage.py`` enforces that
    the set stays complete as the router modules evolve.

    Catches ``SlugValidationError`` specifically, not bare ``ValueError`` —
    see the class docstring for why that distinction matters.

    Apply as the innermost decorator, directly above the function
    definition and below ``@mcp.tool(...)``, so it only ever sees an
    exception that the function itself didn't already handle — any
    existing, more specific ``except`` clause still takes precedence.
    """
    if inspect.iscoroutinefunction(func):
        # The sync wrapper below would return the coroutine object without
        # awaiting it, so try/except never observes the exception — a
        # silent no-op decorator is worse than no decorator (issue #523
        # code review, finding L-5). No StoryForge MCP tool is async today;
        # if one becomes async, it needs an async wrapper variant, not this
        # one applied unchanged.
        raise TypeError(f"catch_slug_value_error does not support async functions (got {func.__qualname__})")

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return func(*args, **kwargs)
        except SlugValidationError as exc:
            # Logging happens in _validate_slug() itself, not here (issue
            # #533 code review, finding M-3) — this decorator only wraps
            # MCP tool entry points, but _validate_slug() is also called
            # from plain helper functions with no decorator in between
            # (e.g. get_story_anchor, build_chapter_writing_brief). Logging
            # at the raise site catches every caller, not just these.
            return json.dumps({"error": str(exc)})

    # Marker for introspection (e.g. a coverage test asserting every
    # intended MCP tool is actually decorated) — functools.wraps doesn't
    # give an unambiguous way to detect this specific decorator.
    wrapper._catches_slug_value_error = True  # type: ignore[attr-defined]
    return wrapper  # type: ignore[return-value]


def slugify(text: str) -> str:
    """Convert text to a URL-friendly slug."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text.strip("-")


def resolve_project_path(config: dict[str, Any], book_slug: str) -> Path:
    """Resolve the filesystem path for a book project.

    Checks projects/ first (standalone books), then scans series/*/
    for books nested inside a series directory (Issue #279). Falls back
    to the legacy projects/ path for new books that don't exist yet.
    """
    _validate_slug(book_slug, "book_slug")
    content_root = Path(config["paths"]["content_root"])
    legacy = content_root / "projects" / book_slug
    if legacy.exists():
        return legacy
    series_root = content_root / "series"
    if series_root.exists():
        for series_dir in sorted(series_root.iterdir()):
            if series_dir.is_dir():
                candidate = series_dir / book_slug
                if candidate.is_dir():
                    return candidate
    return legacy


def resolve_chapter_path(config: dict[str, Any], book_slug: str, chapter_slug: str) -> Path:
    """Resolve path for a chapter within a book."""
    _validate_slug(chapter_slug, "chapter_slug")
    return resolve_project_path(config, book_slug) / "chapters" / chapter_slug


# Issue #17: book scaffolds occasionally use alternate names for the
# world-building directory. The MCP must recognize them so skill prerequisites
# (e.g. loading `world/setting.md` for the Travel Matrix) keep working without
# forcing users to rename their existing layout.
WORLD_DIR_CANDIDATES: tuple[str, ...] = ("world", "worldbuilding", "world-building")


def resolve_world_dir(project_dir: Path) -> Path | None:
    """Return the existing world-building directory under ``project_dir``.

    Tries the canonical ``world/`` first, then known aliases. Returns ``None``
    when none exists, leaving the caller to decide whether to use the
    canonical default for new content.
    """
    for name in WORLD_DIR_CANDIDATES:
        candidate = project_dir / name
        if candidate.exists():
            return candidate
    return None


def resolve_character_path(config: dict[str, Any], book_slug: str, character_slug: str) -> Path:
    """Resolve path for a character file within a book."""
    _validate_slug(character_slug, "character_slug")
    return resolve_project_path(config, book_slug) / "characters" / f"{character_slug}.md"


# Path E #59: memoir books store real-people profiles under `people/`
# instead of `characters/`. Scaffolded by `new-book` (#63), populated by
# the memoir-mode branch of `character-creator`. The candidate list runs
# `people/` first so memoir books resolve there even when a stray legacy
# `characters/` directory exists alongside it.
PEOPLE_DIR_CANDIDATES: tuple[str, ...] = ("people", "characters")


def resolve_people_dir(project_dir: Path, book_category: str = "fiction") -> Path:
    """Return the directory holding character / real-person profile files.

    For memoir books, prefers ``people/`` and falls back to ``characters/``
    when the memoir layout has not been scaffolded yet (legacy memoir books
    written before #63 / #59 land). For fiction, always returns
    ``characters/``.

    The returned path may not exist — callers decide whether to create it
    or treat absence as an empty cast.
    """
    if book_category == "memoir":
        for name in PEOPLE_DIR_CANDIDATES:
            candidate = project_dir / name
            if candidate.exists():
                return candidate
        # Neither exists yet — return the canonical memoir path.
        return project_dir / "people"
    return project_dir / "characters"


def resolve_person_path(
    config: dict[str, Any],
    book_slug: str,
    person_slug: str,
    book_category: str = "fiction",
) -> Path:
    """Resolve path for a person / character file within a book.

    Memoir books resolve to ``people/{slug}.md``; fiction books to
    ``characters/{slug}.md``.
    """
    _validate_slug(person_slug, "person_slug")
    return resolve_people_dir(resolve_project_path(config, book_slug), book_category) / f"{person_slug}.md"


def resolve_series_path(config: dict[str, Any], series_slug: str) -> Path:
    """Resolve path for a series directory."""
    _validate_slug(series_slug, "series_slug")
    return Path(config["paths"]["content_root"]) / "series" / series_slug


def resolve_author_path(config: dict[str, Any], author_slug: str) -> Path:
    """Resolve path for an author profile directory."""
    _validate_slug(author_slug, "author_slug")
    return Path(config["paths"]["authors_root"]) / author_slug


def find_projects(config: dict[str, Any]) -> list[Path]:
    """Find all book project directories under content root.

    Scans both the legacy projects/ directory and books nested inside
    series/ directories (Issue #279). Returns a unified sorted list.
    """
    content_root = Path(config["paths"]["content_root"])
    found: list[Path] = []

    projects_root = content_root / "projects"
    if projects_root.exists():
        found.extend(p for p in projects_root.iterdir() if p.is_dir() and (p / "README.md").exists())

    series_root = content_root / "series"
    if series_root.exists():
        for series_dir in series_root.iterdir():
            if series_dir.is_dir():
                found.extend(
                    p for p in series_dir.iterdir() if p.is_dir() and (p / "README.md").exists()
                )

    return sorted(found)


def find_chapters(config: dict[str, Any], book_slug: str) -> list[Path]:
    """Find all chapter directories within a book."""
    chapters_dir = resolve_project_path(config, book_slug) / "chapters"
    if not chapters_dir.exists():
        return []
    return sorted(p for p in chapters_dir.iterdir() if p.is_dir() and (p / "README.md").exists())


def find_authors(config: dict[str, Any]) -> list[Path]:
    """Find all author profile directories."""
    root = Path(config["paths"]["authors_root"])
    if not root.exists():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and (p / "profile.md").exists())


def resolve_book_in_series_path(config: dict[str, Any], series_slug: str, book_slug: str) -> Path:
    """Resolve the path for a book nested inside a series directory (Issue #279)."""
    _validate_slug(series_slug, "series_slug")
    _validate_slug(book_slug, "book_slug")
    return Path(config["paths"]["content_root"]) / "series" / series_slug / book_slug


def find_series(config: dict[str, Any]) -> list[Path]:
    """Find all series directories under content root.

    Recognises both series.yaml (new format, Issue #279) and README.md
    (legacy format from old create_series()) for backward compatibility.
    """
    root = Path(config["paths"]["content_root"]) / "series"
    if not root.exists():
        return []
    return sorted(
        p
        for p in root.iterdir()
        if p.is_dir() and ((p / "series.yaml").exists() or (p / "README.md").exists())
    )

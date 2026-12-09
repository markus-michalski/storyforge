"""State indexer for StoryForge — builds and maintains the filesystem index.

Scans the content directory for books, chapters, characters, series, and authors,
reading YAML frontmatter only. Writes a consolidated state.json used by MCP tools
for list/get operations.

Scope (Phase 5 / Issue #283):
Structured data (Writing Discoveries, character snapshots, book rules, canon facts,
sessions) is owned by SQLite and always current — the indexer does not need to
re-derive those. rebuild_state() is now a lightweight filesystem rescan: it tells
you which books/authors exist and their basic metadata, nothing more.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tools.shared.config import CACHE_DIR, CONFIG_PATH, STATE_PATH, load_config
from tools.state.parsers import (
    _book_status_rank,
    count_words_in_file,
    derive_book_status,
    parse_author_profile,
    parse_book_readme,
    parse_chapter_readme,
    parse_character_file,
    parse_frontmatter,
    parse_person_file,
    parse_series_readme,
)

SCHEMA_VERSION = "1.0.0"
PLUGIN_VERSION = "0.1.0-dev"


class StateCache:
    """Thread-safe in-memory state cache with staleness detection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, Any] | None = None
        self._state_mtime: float = 0.0
        self._config_mtime: float = 0.0

    def get(self) -> dict[str, Any]:
        """Get current state, rebuilding if stale."""
        with self._lock:
            if self._is_stale():
                self._state = self._load_or_rebuild()
            return self._state or {}

    def invalidate(self) -> None:
        """Force a full rebuild on next access.

        Clears the in-memory state AND removes the on-disk cache file.
        Without deleting the file, ``_load_or_rebuild`` would reload the
        stale snapshot and silently serve pre-mutation data — the exact
        opposite of what callers expect after writing to disk.
        """
        with self._lock:
            self._state = None
            self._state_mtime = 0.0
            try:
                STATE_PATH.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                # Don't let a permissions / filesystem quirk block the cache clear.
                pass

    def _is_stale(self) -> bool:
        """Check if cached state is stale."""
        if self._state is None:
            return True

        if STATE_PATH.exists():
            mtime = STATE_PATH.stat().st_mtime
            if mtime > self._state_mtime:
                return True

        if CONFIG_PATH.exists():
            mtime = CONFIG_PATH.stat().st_mtime
            if mtime > self._config_mtime:
                return True

        return False

    def _load_or_rebuild(self) -> dict[str, Any]:
        """Load from cache file or rebuild from scratch."""
        if STATE_PATH.exists():
            try:
                data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
                if data.get("schema_version") == SCHEMA_VERSION:
                    self._state_mtime = STATE_PATH.stat().st_mtime
                    if CONFIG_PATH.exists():
                        self._config_mtime = CONFIG_PATH.stat().st_mtime
                    return data
            except (json.JSONDecodeError, KeyError):
                pass

        state = build_state()
        self._state_mtime = STATE_PATH.stat().st_mtime if STATE_PATH.exists() else 0.0
        return state


def build_state() -> dict[str, Any]:
    """Build complete state from content directory and write to cache."""
    config = load_config()
    content_root = Path(config["paths"]["content_root"])
    authors_root = Path(config["paths"]["authors_root"])

    sync_log: list[dict[str, str]] = []

    state: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "plugin_version": PLUGIN_VERSION,
        "built_at": datetime.now(UTC).isoformat(),
        "config": config,
        "books": {},
        "authors": {},
        "series": {},
        "ideas": [],
        "sync_log": sync_log,
        "session": {
            "last_book": "",
            "last_chapter": "",
            "last_phase": "",
            "active_author": "",
        },
    }

    # Scan books
    projects_dir = content_root / "projects"
    if projects_dir.exists():
        state["books"] = _scan_books(projects_dir, sync_log)

    # Scan authors
    if authors_root.exists():
        state["authors"] = _scan_authors(authors_root)

    # Scan series
    series_dir = content_root / "series"
    if series_dir.exists():
        state["series"] = _scan_series(series_dir)
        # Issue #279: books migrated from projects/ into series/{name}/{book}/
        for s_subdir in sorted(series_dir.iterdir()):
            if s_subdir.is_dir():
                for slug, book in _scan_books(s_subdir, sync_log).items():
                    if slug in state["books"] and sync_log is not None:
                        sync_log.append({
                            "event": "slug_collision",
                            "slug": slug,
                            "existing": str(state["books"][slug].get("root", "?")),
                            "incoming": str(book.get("root", "?")),
                            "winner": "incoming",
                        })
                    state["books"][slug] = book

    # Scan ideas
    ideas_dir = content_root / "ideas"
    state["ideas"] = _scan_ideas_dir(ideas_dir)

    _write_state(state)
    return state


def rebuild(preserve_session: bool = True) -> dict[str, Any]:
    """Rebuild state, optionally preserving session data."""
    old_session = {}
    if preserve_session and STATE_PATH.exists():
        try:
            old = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            old_session = old.get("session", {})
        except (json.JSONDecodeError, KeyError):
            pass

    state = build_state()

    if preserve_session and old_session:
        state["session"] = old_session

    _write_state(state)
    return state


# --- Scanners ---


def _scan_books(projects_dir: Path, sync_log: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Scan all book project directories.

    When ``sync_log`` is provided (Issue #25), each book's README frontmatter
    is updated in place if the derived status is a forward move from the
    disk status. Forward-sync events are appended to the list. Pass
    ``None`` to skip disk writes (read-only scan).
    """
    books = {}

    for book_dir in sorted(projects_dir.iterdir()):
        readme = book_dir / "README.md"
        if not book_dir.is_dir() or not readme.exists():
            continue

        book = parse_book_readme(readme)
        slug = book["slug"]

        # Scan chapters
        chapters_dir = book_dir / "chapters"
        if chapters_dir.exists():
            book["chapters_data"] = _scan_chapters(chapters_dir)
            book["chapter_count"] = len(book["chapters_data"])
            book["total_words"] = sum(ch.get("word_count", 0) for ch in book["chapters_data"].values())
        else:
            book["chapters_data"] = {}
            book["chapter_count"] = 0
            book["total_words"] = 0

        # Issue #19: derive effective status from chapter aggregates so the
        # book doesn't stay stuck at "Idea" after drafting begins.
        disk_status = book["status"]
        derived_status = derive_book_status(disk_status, book["chapters_data"])

        # Issue #25: write the derived status back to README frontmatter
        # when it's a forward move (floor rule — never downgrade a user-set
        # higher tier like "Export Ready" or "Published").
        if sync_log is not None:
            sync_event = _sync_book_status_to_disk(book_dir, disk_status, derived_status)
            if sync_event is not None:
                sync_log.append(sync_event)
                book["status_disk"] = derived_status  # disk now matches derived
            else:
                book["status_disk"] = disk_status
        else:
            book["status_disk"] = disk_status
        book["status"] = derived_status

        # Scan characters / people. Path E #59: memoir books carry their
        # cast under `people/` with a real-person schema; fiction stays at
        # `characters/` with the historical schema. Both keys exist on
        # every book so consumers can ask without checking book_category
        # first — the irrelevant key is just empty.
        chars_dir = book_dir / "characters"
        if chars_dir.exists():
            book["characters"] = _scan_characters(chars_dir)
            book["character_count"] = len(book["characters"])
        else:
            book["characters"] = {}
            book["character_count"] = 0

        if book.get("book_category") == "memoir":
            people_dir = book_dir / "people"
            if people_dir.exists():
                book["people"] = _scan_people(people_dir)
                book["people_count"] = len(book["people"])
            else:
                book["people"] = {}
                book["people_count"] = 0
        else:
            book["people"] = {}
            book["people_count"] = 0

        books[slug] = book

    return books


def _sync_book_status_to_disk(project_dir: Path, disk_status: str, derived_status: str) -> dict[str, str] | None:
    """Write derived book status back to README frontmatter (Issue #25).

    Only writes when ``derived_status`` is a strictly forward move from
    ``disk_status`` (floor rule — never downgrades a user-set higher tier).
    Returns a sync event dict on write, ``None`` otherwise.

    Edge case: a README with no frontmatter block at all gets a minimal
    block prepended. Existing frontmatter fields and body content are
    otherwise preserved verbatim, with one exception: a bare ``series:``
    key (YAML null) is normalized to ``""`` rather than round-tripping as
    an explicit ``series: null`` (Issue #588, L9).
    """
    import yaml as _yaml

    if _book_status_rank(derived_status) <= _book_status_rank(disk_status):
        return None

    readme = project_dir / "README.md"
    text = readme.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)

    if not meta:
        # parse_frontmatter returned (empty, original_text) — no block found.
        # Prepend a minimal frontmatter while keeping the original content.
        new_text = f"---\nstatus: {derived_status}\n---\n\n{body}"
    else:
        # A bare `series:` key (YAML null) round-trips through this
        # function's own yaml.safe_dump() as an explicit `series: null`
        # line — this function only meant to touch `status`, but silently
        # turns an ambiguous-but-harmless bare key into a permanent,
        # explicit one on every forward status-sync (Issue #588, L9).
        #
        # Deliberately narrower than parse_book_readme()'s
        # _normalize_series_value() fix: this is a WRITE path, and that
        # helper also coerces non-str "malformed" values (a stray YAML
        # list, an unquoted number that resolves to a bool via YAML 1.1,
        # ...) to "" as a read-time fallback. Applying that same coercion
        # here would silently DESTROY whatever the user actually had on
        # disk the next time an unrelated status sync ran — a read-path
        # graceful-degradation choice is not an acceptable write-path
        # data-loss default. Only the specific null-round-trip case this
        # bug is about gets normalized; anything else present is left
        # untouched, same as every other frontmatter field this function
        # doesn't know about.
        if meta.get("series") is None and "series" in meta:
            meta["series"] = ""
        meta["status"] = derived_status
        fm = _yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
        new_text = f"---\n{fm}---\n{body}"

    readme.write_text(new_text, encoding="utf-8")
    return {
        "book": project_dir.name,
        "from": disk_status or "Idea",
        "to": derived_status,
    }


def _scan_chapters(chapters_dir: Path) -> dict[str, Any]:
    """Scan all chapter directories within a book."""
    chapters = {}

    for ch_dir in sorted(chapters_dir.iterdir()):
        readme = ch_dir / "README.md"
        if not ch_dir.is_dir() or not readme.exists():
            continue

        chapter = parse_chapter_readme(readme)
        slug = chapter["slug"]

        # Count words in draft
        draft = ch_dir / "draft.md"
        chapter["word_count"] = count_words_in_file(draft)
        chapter["has_draft"] = draft.exists()

        chapters[slug] = chapter

    return chapters


def _scan_characters(chars_dir: Path) -> dict[str, Any]:
    """Scan all character files within a book."""
    characters = {}

    for char_file in sorted(chars_dir.glob("*.md")):
        if char_file.name == "INDEX.md":
            continue
        char = parse_character_file(char_file)
        characters[char["slug"]] = char

    return characters


def _scan_people(people_dir: Path) -> dict[str, Any]:
    """Scan all real-person files within a memoir book (Path E #59)."""
    people = {}

    for person_file in sorted(people_dir.glob("*.md")):
        if person_file.name == "INDEX.md":
            continue
        person = parse_person_file(person_file)
        people[person["slug"]] = person

    return people


def _scan_authors(authors_dir: Path) -> dict[str, Any]:
    """Scan all author profile directories."""
    authors = {}

    for author_dir in sorted(authors_dir.iterdir()):
        profile = author_dir / "profile.md"
        if not author_dir.is_dir() or not profile.exists():
            continue

        author = parse_author_profile(profile)
        # Count studied works
        studied = author_dir / "studied-works"
        if studied.exists():
            author["studied_works_count"] = len(list(studied.glob("analysis-*.md")))
        else:
            author["studied_works_count"] = 0

        authors[author["slug"]] = author

    return authors


def _scan_series(series_dir: Path) -> dict[str, Any]:
    """Scan all series directories."""
    all_series = {}

    for s_dir in sorted(series_dir.iterdir()):
        readme = s_dir / "README.md"
        if not s_dir.is_dir() or not readme.exists():
            continue

        series = parse_series_readme(readme)
        all_series[series["slug"]] = series

    return all_series


def _scan_ideas_dir(ideas_dir: Path) -> list[dict]:
    """Scan ideas/ directory and return a list of idea metadata dicts.

    Each .md file (excluding _archive/ subdirectory) is parsed for its
    YAML frontmatter. Non-.md files are silently ignored.
    """
    if not ideas_dir.exists():
        return []

    ideas = []
    for md_file in sorted(ideas_dir.glob("*.md")):
        if not md_file.is_file():
            continue
        try:
            meta, _ = parse_frontmatter(md_file.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001,S112  intentional best-effort catch; failure is non-fatal
            continue
        if not meta:
            continue
        ideas.append(
            {
                "slug": meta.get("slug", md_file.stem),
                "title": meta.get("title", md_file.stem),
                "status": meta.get("status", "raw"),
                "genres": meta.get("genres", []),
                "logline": meta.get("logline", ""),
                "book_category": meta.get("book_category", "fiction"),
                "created": str(meta.get("created", "")),
                "last_touched": str(meta.get("last_touched", "")),
                "promoted_to": meta.get("promoted_to"),
            }
        )

    return ideas


def _write_state(state: dict[str, Any]) -> None:
    """Write state to cache file."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(state, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )

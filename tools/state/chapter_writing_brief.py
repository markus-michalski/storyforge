"""Chapter-writing brief assembler — orchestrator (Issue #78, refactored #121).

Replaces the 16 prose prereq-loads in ``chapter-writer`` with a single
structured JSON brief. The brief gathers data from every Sprint 1/2
sub-tool (story anchor, recent timelines, banlist, tactical setup,
POV knowledge boundary) plus the older book-context sources (book
CLAUDE.md rules + callbacks, tone litmus questions, character
profiles) into one deterministic payload.

This file is a thin orchestrator (#121). Each sub-source lives in its
own loader under ``tools/state/loaders/`` and is independently
testable. The orchestrator wraps every loader call in a recorder so a
single failure records itself in ``errors`` and the brief still ships
with partial data.

Output is plain dicts/lists/strings — JSON-serializable without
custom encoders.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.analysis.tactical_checker import (
    analyze_tactical_setup,
    is_tactical_scene,
    load_tactical_profiles,
)
from tools.db.brief_helpers import load_callbacks_for_brief, load_rules_for_brief
from tools.shared.paths import _validate_slug, resolve_people_dir, slugify
from tools.state.chapter_timeline_parser import get_recent_chapter_timelines
from tools.state.loaders.banlist import collect_banned_phrases
from tools.state.loaders.canon_brief import build_canon_brief
from tools.state.loaders.chapter_meta import (
    load_book_category,
    load_chapter_meta,
    load_series_link,
    serialize_chapter_meta,
)
from tools.state.loaders.claudemd_sections import litmus_questions
from tools.state.loaders.people import (
    character_payload,
    consent_status_warnings,
    person_payload,
    scan_for_named_characters,
)
from tools.state.loaders.pov_inventory import extract_pov_inventory
from tools.state.loaders.pov_state import extract_pov_state
from tools.state.loaders.recent_chapters import (
    collect_recent_chapters,
    count_similes,
    last_paragraph,
)
from tools.state.loaders.recent_chapters import (
    prev_chapter_draft as _prev_chapter_draft_text,
)
from tools.state.loaders.series import build_series_evolution_for_character
from tools.timeline_anchor import get_story_anchor

# Issue #170 + follow-up: char-budget for pov_relevant_facts in the inline
# canon_brief. Books with narrative-style canon logs (~200 chars/bullet)
# accumulate 75k+ chars of pov-matching facts on Act 3.
#
# The original 30k value assumed a ~100k tool-result limit, but the real
# MCP output cap is closer to ~50k chars. With the rest of the brief
# routinely at ~28-30k (characters_present ~8k, banned_phrases ~8k,
# rules ~3k, callbacks ~3k, character_state ~2k, plus framing), 30k
# pushed total briefs to 55-60k and triggered tool-result overflow on
# act-3 chapters of `blood-and-binary-firelight`.
#
# 15k keeps total brief comfortably under 45k. Keeps ~25-30 most-recent
# facts (recency-sorted), which is the high-risk continuity zone for
# the chapter being written; older facts are stable and redundantly
# covered by recent_chapter_endings + characters_present + callbacks.
POV_FACTS_CHAR_BUDGET = 15_000

_CHAPTER_NUM_RE = re.compile(r"^(?P<num>\d{1,3})")


def _chapter_num_for_sort(slug: Any) -> int:
    if not isinstance(slug, str):
        return 0
    m = _CHAPTER_NUM_RE.match(slug)
    return int(m.group("num")) if m else 0


def _trim_pov_facts(
    facts: list[dict[str, Any]],
    budget: int,
) -> tuple[list[dict[str, Any]], bool]:
    """Keep newest facts (by chapter number) until cumulative JSON-length
    exceeds ``budget``. Return ``(kept_facts, truncated_flag)``.

    Newest-first because for chapter-writing the most relevant facts are
    the most recently established canon — older facts are stable, the
    high-risk continuity zone is the last 1-2 chapters.

    Always keeps at least one fact when ``facts`` is non-empty so the
    writer never falls through to an empty signal silently.
    """
    if not facts:
        return [], False
    by_chapter_desc = sorted(
        facts,
        key=lambda f: _chapter_num_for_sort(f.get("chapter")),
        reverse=True,
    )
    kept: list[dict[str, Any]] = []
    used = 0
    for fact in by_chapter_desc:
        size = len(json.dumps(fact, ensure_ascii=False))
        if used + size > budget and kept:
            return kept, True
        kept.append(fact)
        used += size
    return kept, False


@dataclass
class _Recorder:
    """Collects sub-loader errors so the brief can ship with partial data."""

    errors: list[dict[str, str]]

    def run(self, component: str, fn, default):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-except
            self.errors.append(
                {
                    "component": component,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            return default


def _gather_characters(
    book_root: Path,
    chapter_readme: Path,
    pov_character: str,
    *,
    is_memoir: bool,
    recorder: _Recorder,
) -> list[dict[str, Any]]:
    """POV first, then any other named characters mentioned in the outline."""
    chars_dir = resolve_people_dir(book_root, "memoir") if is_memoir else book_root / "characters"
    payload_loader = person_payload if is_memoir else character_payload
    characters: list[dict[str, Any]] = []
    pov_added = False

    if pov_character:
        pov_slug = slugify(pov_character)
        pov_path = chars_dir / f"{pov_slug}.md"
        if pov_path.is_file():
            payload = recorder.run(
                "characters.pov",
                lambda: payload_loader(pov_path),
                None,
            )
            if payload:
                characters.append(payload)
                pov_added = True

    outline_text = ""
    if chapter_readme.is_file():
        try:
            outline_text = chapter_readme.read_text(encoding="utf-8")
        except OSError:
            outline_text = ""

    other_slugs = recorder.run(
        "characters.scan",
        lambda: scan_for_named_characters(outline_text, chars_dir),
        [],
    )
    for slug in other_slugs:
        if pov_added and slug == slugify(pov_character):
            continue
        path = chars_dir / f"{slug}.md"
        if not path.is_file():
            continue
        payload = recorder.run(
            f"characters.{slug}",
            lambda p=path: payload_loader(p),
            None,
        )
        if payload:
            characters.append(payload)
    return characters


def _gather_recent(
    recent_chapter_paths: list[Path],
    *,
    recorder: _Recorder,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Last-paragraph + simile-count for the three chapters before this one.

    Accepts a pre-computed predecessor list so ``collect_recent_chapters``
    is called only once per brief assembly (shared with
    ``_gather_prev_chapter_draft``).
    """
    recent_endings: list[dict[str, Any]] = []
    simile_counts: dict[str, int] = {}
    for ch in recent_chapter_paths:
        draft = ch / "draft.md"
        if not draft.is_file():
            continue
        ending = recorder.run(
            f"endings.{ch.name}",
            lambda d=draft: last_paragraph(d),
            "",
        )
        if ending:
            recent_endings.append(
                {
                    "chapter": ch.name,
                    "last_paragraph": ending,
                }
            )
        count = recorder.run(
            f"similes.{ch.name}",
            lambda d=draft: count_similes(d),
            0,
        )
        simile_counts[ch.name] = count
    return recent_endings, simile_counts


def _gather_prev_chapter_draft(
    recent_chapter_paths: list[Path],
    *,
    recorder: _Recorder,
) -> dict[str, Any] | None:
    """Return the last ~600–700 words of the directly preceding chapter draft.

    Populated into ``prev_chapter_draft`` in the brief (Issue #342).
    The model skipped the manual Prerequisite #10 Read under context
    pressure; bundling the text here makes it automatic and non-skippable.

    Accepts a pre-computed predecessor list (same slice used by
    ``_gather_recent``) so ``collect_recent_chapters`` is not called twice.

    Returns None when writing Chapter 1 or when the predecessor has no
    draft yet (new chapter directly after an outline-only chapter).
    """
    if not recent_chapter_paths:
        return None
    prev_dir = recent_chapter_paths[-1]
    draft = prev_dir / "draft.md"
    if not draft.is_file():
        return None

    text = recorder.run(
        f"prev_chapter_draft.{prev_dir.name}",
        lambda d=draft: _prev_chapter_draft_text(d, max_chars=3500),
        "",
    )
    if not text:
        return None
    return {"chapter": prev_dir.name, "text": text}


def _gather_tone(
    book_root: Path,
    *,
    recorder: _Recorder,
) -> list[str]:
    tone_path = book_root / "plot" / "tone.md"
    if not tone_path.is_file():
        return []
    tone_text = recorder.run(
        "tone.read",
        lambda: tone_path.read_text(encoding="utf-8"),
        "",
    )
    return litmus_questions(tone_text) if tone_text else []


def _gather_tone_banned(
    book_root: Path,
    *,
    recorder: _Recorder,
) -> dict[str, list[str]]:
    """Banned prose patterns of plot/tone.md, split by machine-checkability."""
    from tools.banlist_loader import load_tone_banned_rule_texts

    enforced, unenforced = recorder.run(
        "tone.banned_patterns",
        lambda: load_tone_banned_rule_texts(book_root),
        ([], []),
    )
    return {"enforced": list(enforced), "advisory_unenforced": list(unenforced)}


def _gather_tactical(
    book_root: Path,
    outline_text: str,
    characters: list[dict[str, Any]],
    *,
    recorder: _Recorder,
) -> dict[str, Any] | None:
    if not outline_text or not is_tactical_scene(outline_text):
        return None
    present_slugs = [c["slug"] for c in characters]
    if not present_slugs:
        return None
    profiles = recorder.run(
        "tactical.load_profiles",
        lambda: load_tactical_profiles(book_root, present_slugs),
        [],
    )
    return recorder.run(
        "tactical.analyze",
        lambda: analyze_tactical_setup(outline_text, profiles).to_dict(),
        None,
    )


def _enrich_with_series_evolution(
    characters: list[dict[str, Any]],
    book_root: Path,
    series_slug: str,
    series_number: int,
    *,
    recorder: _Recorder,
) -> None:
    """Mutate ``characters`` to add a ``series_evolution`` field per char.

    Issue #205 (D-3 of Epic #195). When the book is part of a series,
    each present character gets enriched with the matching tracker's
    prev-band-Ende, current-band-geplant (or fallback), and
    relationships-evolution narrative. The field is ``None`` when:

    - The book is not in a series (``series_slug`` empty / ``series_number``
      zero or negative)
    - No tracker exists for the character
    - The current band has no Evolution per Band content

    No-op when the series directory does not exist on disk.
    """
    # Always set the field so downstream consumers can rely on its
    # presence — None signals "no series context here".
    for char in characters:
        char.setdefault("series_evolution", None)

    if not series_slug or series_number < 1:
        return

    # Two book layouts put book_root at a different depth under content_root:
    # - Flat: content_root/projects/{book_slug} (two levels down).
    # - Nested (create_book_structure(series_slug=...), Issue #632):
    #   content_root/series/{series_slug}/{book_slug} (three levels down).
    # Detect which one by position, not by comparing book_root.parent's name
    # against series_slug — a book nested under one series can later be
    # re-linked to a different series via add_book_to_series() without
    # moving on disk, so the directory it actually sits under and the
    # series_slug this book now declares can differ.
    if book_root.parent.parent.name == "series":
        content_root = book_root.parent.parent.parent
    else:
        content_root = book_root.parent.parent
    series_dir = content_root / "series" / series_slug
    if not series_dir.is_dir():
        return

    current_band = f"B{series_number}"
    prev_band = f"B{series_number - 1}" if series_number > 1 else None

    for char in characters:
        slug = char.get("slug")
        if not slug:
            continue
        payload = recorder.run(
            f"series_evolution.{slug}",
            lambda s=slug: build_series_evolution_for_character(series_dir, s, current_band, prev_band),
            None,
        )
        char["series_evolution"] = payload


def build_chapter_writing_brief(
    *,
    book_root: Path,
    book_slug: str,
    chapter_slug: str,
    plugin_root: Path,
    review_handle: str = "Markus",
) -> dict[str, Any]:
    """Assemble the chapter-writing brief.

    The brief is a single dict that ``chapter-writer`` can consume in
    one tool call instead of running 16 separate prereq-loads.
    """
    _validate_slug(chapter_slug, "chapter_slug")

    recorder = _Recorder(errors=[])
    chapter_dir = book_root / "chapters" / chapter_slug
    chapter_readme = chapter_dir / "README.md"

    chapter_meta, pov_character, _overview = recorder.run(
        "chapter",
        lambda: load_chapter_meta(chapter_readme, chapter_slug),
        ({}, "", {}),
    )
    if not chapter_readme.is_file():
        recorder.errors.append(
            {
                "component": "chapter",
                "error": f"chapter README missing: {chapter_readme}",
            }
        )

    book_category = recorder.run(
        "book.read",
        lambda: load_book_category(book_root),
        "fiction",
    )
    is_memoir = book_category == "memoir"

    series_slug, series_number = recorder.run(
        "book.series_link",
        lambda: load_series_link(book_root),
        ("", 0),
    )

    characters = _gather_characters(
        book_root,
        chapter_readme,
        pov_character,
        is_memoir=is_memoir,
        recorder=recorder,
    )
    _enrich_with_series_evolution(
        characters,
        book_root,
        series_slug,
        series_number,
        recorder=recorder,
    )

    consent_warnings: list[dict[str, str]] = []
    if is_memoir:
        consent_warnings = recorder.run(
            "consent_status_warnings",
            lambda: consent_status_warnings(characters),
            [],
        )

    chars_dir = resolve_people_dir(book_root, "memoir") if is_memoir else book_root / "characters"
    pov_character_inventory = recorder.run(
        "pov_character_inventory",
        lambda: extract_pov_inventory(
            book_root,
            pov_character,
            chapter_slug,
            chars_dir=chars_dir,
        ),
        {
            "items": [],
            "as_of": None,
            "extraction_method": "none",
            "warnings": ["pov_character_inventory loader failed — see errors"],
        },
    )

    story_anchor = recorder.run(
        "story_anchor",
        lambda: get_story_anchor(book_root, chapter_slug).to_dict(),
        None,
    )

    recent_timelines = recorder.run(
        "recent_chapter_timelines",
        lambda: [g.to_dict() for g in get_recent_chapter_timelines(book_root, n=3)],
        [],
    )

    recent_chapter_paths = collect_recent_chapters(
        book_root / "chapters", chapter_slug, n=3
    )
    recent_endings, simile_counts = _gather_recent(
        recent_chapter_paths,
        recorder=recorder,
    )

    prev_chapter_draft = _gather_prev_chapter_draft(
        recent_chapter_paths,
        recorder=recorder,
    )

    # ----- rules + callbacks from book_rules DB (#304) ----------------------
    rules_to_honor = recorder.run(
        "rules_to_honor",
        lambda: load_rules_for_brief(book_root),
        [],
    )
    callbacks_in_register = recorder.run(
        "callbacks_in_register",
        lambda: load_callbacks_for_brief(book_root),
        [],
    )

    banned_phrases = recorder.run(
        "banned_phrases",
        lambda: collect_banned_phrases(book_root, plugin_root),
        [],
    )

    tone_questions = _gather_tone(book_root, recorder=recorder)
    tone_banned = _gather_tone_banned(book_root, recorder=recorder)

    outline_text = ""
    if chapter_readme.is_file():
        try:
            outline_text = chapter_readme.read_text(encoding="utf-8")
        except OSError:
            outline_text = ""

    pov_character_state = recorder.run(
        "pov_character_state",
        lambda: extract_pov_state(
            book_root,
            pov_character,
            chapter_slug,
            chars_dir=chars_dir,
            outline_text=outline_text,
        ),
        {
            "clothing": [],
            "injuries": [],
            "altered_states": [],
            "environmental_limiters": [],
            "as_of": None,
            "extraction_methods": {
                "clothing": "none",
                "injuries": "none",
                "altered_states": "none",
                "environmental_limiters": "none",
            },
            "warnings": ["pov_character_state loader failed — see errors"],
        },
    )

    canon_brief = recorder.run(
        "canon_brief",
        lambda: build_canon_brief(
            book_root,
            chapter_slug,
            pov_character,
            book_category=book_category,
        ),
        {
            "changed_facts": [],
            "pov_relevant_facts": [],
            "scanned_chapters": [],
            "as_of": None,
            "extraction_method": "none",
            "warnings": ["canon_brief loader failed — see errors"],
        },
    )
    # Issue #165: drop current_facts from the inline projection — it scales
    # with canon-log size × scope_chapters and pushes the brief past the
    # MCP tool-result token limit on long-running books. The chapter-writer
    # skill calls get_canon_brief() separately when it needs the full list;
    # pov_relevant_facts (already inlined) covers the POV signal.
    canon_brief.pop("current_facts", None)

    # Issue #170: pov_relevant_facts also scales with canon-log content ×
    # bullet length × scope_chapters. On books with narrative-style canon
    # logs (~200 chars/bullet) it can hit 75k chars on its own and push the
    # brief past the tool-result limit. Trim newest-first to a char budget
    # and surface truncated/total_count so the skill can fall back to
    # standalone get_canon_brief() when older facts are needed.
    pov_facts_full = canon_brief.get("pov_relevant_facts") or []
    trimmed, was_truncated = _trim_pov_facts(pov_facts_full, POV_FACTS_CHAR_BUDGET)
    canon_brief["pov_relevant_facts"] = trimmed
    canon_brief["pov_relevant_facts_truncated"] = was_truncated
    canon_brief["pov_relevant_facts_total_count"] = len(pov_facts_full)

    tactical = _gather_tactical(
        book_root,
        outline_text,
        characters,
        recorder=recorder,
    )

    return {
        "book_slug": book_slug,
        "book_category": book_category,
        "chapter_slug": chapter_slug,
        "chapter": serialize_chapter_meta(chapter_meta),
        "pov_character": pov_character,
        "story_anchor": story_anchor,
        "recent_chapter_timelines": recent_timelines,
        "recent_chapter_endings": recent_endings,
        "prev_chapter_draft": prev_chapter_draft,
        "characters_present": characters,
        "pov_character_inventory": pov_character_inventory,
        "pov_character_state": pov_character_state,
        "canon_brief": canon_brief,
        "consent_status_warnings": consent_warnings,
        "rules_to_honor": rules_to_honor,
        "callbacks_in_register": callbacks_in_register,
        "banned_phrases": banned_phrases,
        "recent_simile_count_per_chapter": simile_counts,
        "tone_litmus_questions": tone_questions,
        "tone_banned_patterns": tone_banned,
        "tactical_constraints": tactical,
        "review_handle": review_handle,
        "errors": list(recorder.errors),
    }


__all__ = ["build_chapter_writing_brief"]

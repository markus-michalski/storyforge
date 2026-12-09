"""Cross-chapter manuscript checker — package layout (Issue #118).

Scans all chapter drafts of a book for prose-quality issues that only
surface when the whole manuscript is read in one pass. Produces a
structured report for the ``manuscript-checker`` skill, which turns it
into human-readable Markdown with revision recommendations.

The module is dependency-free (stdlib only) so it can run inside the
MCP server without extra installs.

Detection categories
--------------------
- **book_rule_violation** — Patterns extracted from the book's CLAUDE.md rules.
- **simile / character_tell / blocking_tic / sensory / structural /
  signature_phrase** — Cross-chapter repeated n-grams.
- **filter_word** — POV-distancing verbs ("felt", "noticed", "saw that") that
  weaken close-third narration.
- **adverb_density** — Per-chapter ``-ly`` adverb ratio.
- **cliche** — Curated banlist of worn-out fiction phrasings.
- **question_as_statement** — Dialogue that starts with an interrogative word
  but ends with a period instead of a question mark.
- **sentence_repetition / snapshot / callback_dropped / callback_deferred** —
  Structural pattern checks.
- **book_rules_unreadable / callbacks_unreadable** — Meta-finding (Issue
  #579/#584): the book_rules/callback DB itself couldn't be read (e.g. a
  series book not yet linked via ``add_book_to_series()``), so this category
  was never actually checked — not a prose finding, no ``occurrences``.
- Memoir-specific (``book_category: memoir``):
  **anonymization_leak / tidy_lesson_ending / reflective_platitude /
  timeline_ambiguity / real_people_consistency**.

Public API: :func:`scan_repetitions` (the orchestrator) and
:func:`render_report` (Markdown rendering).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from tools.analysis.manuscript.body_tells import _MIN_OCCURRENCES as _BODY_TELLS_MIN_OCCURRENCES
from tools.analysis.manuscript.body_tells import _canonical_body_part, _scan_body_state_tells
from tools.analysis.manuscript.memoir_patterns import (
    _scan_anonymization_leak,
    _scan_real_people_consistency,
    _scan_reflective_platitudes,
    _scan_tidy_lesson_endings,
    _scan_timeline_ambiguity,
)
from tools.analysis.manuscript.metadata import (
    _read_allowed_repetitions,
    _read_book_category,
    _read_book_genres,
    _read_people_profiles,
    _read_snapshot_threshold,
)
from tools.analysis.manuscript.renderer import render_report
from tools.analysis.manuscript.rules import (
    _extract_patterns_from_author_dont,
    _extract_patterns_from_rule,
    _read_author_rules,
    _read_book_rules,
    _rule_label,
    _scan_author_rules,
    _scan_author_vocab,
    _scan_book_rules,
    _scan_global_ai_tells,
    _scan_global_shape_bans,
    _scan_writing_discoveries,
)
from tools.analysis.manuscript.scanners import (
    _load_action_verbs,
    _load_cliche_banlist,
    _scan_adverb_density,
    _scan_callbacks,
    _scan_cliches,
    _scan_filter_words,
    _scan_plot_holes,
    _scan_question_as_statement,
    _scan_sentence_repetitions,
    _scan_snapshots,
    _strip_dialogue,
)
from tools.analysis.manuscript.text_utils import (
    _make_snippet,
    _ngrams_in_line,
    _read_chapter_drafts,
    _strip_markdown,
    _tokenise,
)
from tools.analysis.manuscript.types import (
    Finding,
    Occurrence,
    _classify,
    _collapse_overlapping_findings,
    _looks_structural,
)
from tools.analysis.manuscript.vocabularies import (
    BLOCKING_VERBS,
    BODY_PARTS,
    DEFAULT_MIN_OCCURRENCES,
    DEFAULT_NGRAM_SIZES,
    SENSORY_TOKENS,
    STOP_WORDS,
    STRUCTURAL_HINTS,
)

# Plugin root: three levels up from tools/analysis/manuscript/
_PLUGIN_ROOT = Path(__file__).resolve().parents[3]

# Sort order priority: the two meta-warnings first (results below may be
# incomplete — the reader needs that before anything else), then
# book_rule_violation (user-authored rules override everything), then
# author-level bans (Don'ts, vocabulary, Recurring Tics — also
# user-authored, scoped one level wider), then catalog-level advisory bans
# (global_shape_violation, ai_tell_violation — every author inherits these),
# then anonymization_leak (privacy-critical), then plot_hole (story-logic
# breaks reader trust), then clichés, then everything else by severity.
# Mirrors renderer.CATEGORY_ORDER's prefix up to "cliche" (see renderer.py).
_CATEGORY_RANK = {
    "book_rules_unreadable": 0,
    "callbacks_unreadable": 1,
    "book_rule_violation": 2,
    "author_rule_violation": 3,
    "author_vocab_violation": 4,
    "writing_discovery_violation": 5,
    "global_shape_violation": 6,
    "ai_tell_violation": 7,
    "anonymization_leak": 8,
    "plot_hole": 9,
    "cliche": 10,
}
_SEVERITY_RANK = {"high": 0, "medium": 1}


def _sort_findings(findings: list[Finding]) -> list[Finding]:
    """Sort findings into report order: category tier, then severity desc,
    count desc, phrase asc within a tier.

    Any category not in :data:`_CATEGORY_RANK` ranks after every explicitly
    ranked tier — i.e. in "the rest by severity" per the comment above, never
    tied with one of the explicit ranks above it.
    """
    return sorted(
        findings,
        key=lambda f: (
            _CATEGORY_RANK.get(f.category, len(_CATEGORY_RANK)),
            _SEVERITY_RANK[f.severity],
            -f.count,
            f.phrase,
        ),
    )


def scan_repetitions(
    book_path: Path,
    ngram_sizes: Iterable[int] = DEFAULT_NGRAM_SIZES,
    min_occurrences: int = DEFAULT_MIN_OCCURRENCES,
    max_findings_per_category: int | None = None,
    plugin_root: Path | None = None,
    book_category: str | None = None,
) -> dict[str, Any]:
    """Scan all chapter drafts of a book for repeated phrases.

    Returns a dict with ``findings`` (list[Finding-as-dict]), grouped
    counts, and basic metadata. The caller — typically the MCP tool —
    turns this into a Markdown report via :func:`render_report`.
    """
    drafts = _read_chapter_drafts(book_path)
    if not drafts:
        return {
            "book_path": str(book_path),
            "chapters_scanned": 0,
            "findings": [],
            "summary": {},
        }

    # Map: phrase -> list[Occurrence]
    index: dict[str, list[Occurrence]] = defaultdict(list)
    sizes = tuple(ngram_sizes)

    for chapter_slug, raw_text in drafts:
        cleaned = _strip_markdown(raw_text)
        for line_no, original_line in enumerate(cleaned.splitlines(), start=1):
            stripped = original_line.strip()
            if not stripped:
                continue
            tokens = _tokenise(stripped)
            if len(tokens) < min(sizes):
                continue
            for _size, _i, phrase in _ngrams_in_line(tokens, sizes):
                snippet = _make_snippet(stripped, phrase)
                index[phrase].append(Occurrence(chapter=chapter_slug, line=line_no, snippet=snippet))

    # Per-length thresholds. Shorter n-grams need MORE occurrences to be
    # considered noteworthy, otherwise the report drowns in 4-grams that are
    # just common English connective tissue.
    length_thresholds = {
        4: max(min_occurrences, 5),
        5: max(min_occurrences, 3),
        6: max(min_occurrences, 2),
        7: max(min_occurrences, 2),
    }

    # Build findings. Sub-phrases that a longer accepted phrase already
    # explains are dropped below via _collapse_overlapping_findings, which
    # compares actual occurrence locations rather than a fragile
    # string-containment + count-tolerance heuristic (Issue #613).
    findings: list[Finding] = []
    sorted_phrases = sorted(index.keys(), key=lambda p: (-len(p.split()), p))

    for phrase in sorted_phrases:
        occs = index[phrase]
        size = len(phrase.split())
        threshold = length_thresholds.get(size, min_occurrences)
        if len(occs) < threshold:
            continue
        category = _classify(phrase, occs)
        if category == "signature_phrase" and size < 5:
            # Issue #610: 4-word n-grams that fall through to the
            # signature_phrase catch-all were, on the reported real-book
            # scan, overwhelmingly generic English connective tissue ("he
            # looked at the", "for a long time") — even at raw counts up
            # to 20, which rules out a higher occurrence threshold as a
            # fix (code review M-3): the noise wasn't rare, it was just
            # short. This is a deliberate precision-over-recall trade, not
            # a claim that no genuine 4-word signature phrase can exist —
            # a real one is simply unreportable by this category at any
            # count. If that turns out to matter in practice, revisit with
            # a corpus-frequency or content-word-ratio filter instead of a
            # hard length cutoff.
            continue
        severity = "high" if len(occs) >= 4 else "medium"
        findings.append(
            Finding(
                phrase=phrase,
                category=category,
                severity=severity,
                count=len(occs),
                occurrences=sorted(occs, key=lambda o: (o.chapter, o.line)),
            )
        )

    findings = _collapse_overlapping_findings(findings)

    # Issue #511: the n-gram pass above only catches character_tell when a
    # body-language tic repeats with identical wording. Paraphrased
    # repetition of the same tic ("shoulders came down" / "shoulders had
    # dropped") is additive — a separate, lemma-level detector. Excluded at
    # (chapter, line, body_part) granularity — NOT just (chapter, line): a
    # manuscript line is a whole paragraph, so an n-gram hit sharing the
    # paragraph with a genuine paraphrase but naming a different body part
    # (or no body part at all, e.g. a bare blocking_tic) must not suppress
    # that paraphrase's own occurrence. Covers blocking_tic too — its
    # vocabulary overlaps BODY_STATE_VERBS (clenched/tightened/twitched), so
    # the same physical beat could otherwise be reported under both
    # categories.
    ngram_tell_sites = frozenset(
        (occ.chapter, occ.line, _canonical_body_part(tok))
        for f in findings
        if f.category in ("character_tell", "blocking_tic")
        for tok in f.phrase.split()
        if tok in BODY_PARTS
        for occ in f.occurrences
    )
    findings.extend(
        _scan_body_state_tells(
            book_path,
            # Never let the caller's min_occurrences lower this detector
            # below its calibrated default — only raise it.
            min_occurrences=max(min_occurrences, _BODY_TELLS_MIN_OCCURRENCES),
            exclude_sites=ngram_tell_sites,
        )
    )

    # Merge in per-book CLAUDE.md rule violations. These are high-severity
    # by definition and ignore the n-gram frequency thresholds above.
    findings.extend(_scan_book_rules(book_path))
    # Issue #151 follow-up: scan promoted Writing Discoveries from the author
    # profile. Same severity as book-rule violations — user-asserted bans.
    findings.extend(_scan_writing_discoveries(book_path))
    # Issue #210: scan ``### Don'ts`` from the author profile and
    # ``vocabulary.md`` so author-level bans don't need to be duplicated
    # into every book's CLAUDE.md to be visible to the manuscript-checker.
    findings.extend(_scan_author_rules(book_path))
    findings.extend(_scan_author_vocab(book_path))
    # Issue #213: scan catalog-level Section 11 shape regexes so every
    # author inherits the baseline AI-tell shape detection without having
    # to copy the regexes into their profile's Don'ts. Emitted at medium
    # severity (advisory), suppressed for chapter+line where an author-
    # level ban already matches the same hit.
    findings.extend(_scan_global_shape_bans(book_path, plugin_root=plugin_root))
    # Issue #216: scan catalog Section 1 AI-tell vocabulary on the
    # post-draft pass. The hook already surfaces these at write time;
    # adding the manuscript-checker layer ensures bypassed hooks or
    # warn-mode books still get a final-sweep resurfacing.
    findings.extend(_scan_global_ai_tells(book_path, plugin_root=plugin_root))
    # Merge the craft-level checks (filter words, adverb density, clichés,
    # question-as-statement punctuation, sentence-level repetitions).
    findings.extend(_scan_filter_words(book_path))
    findings.extend(_scan_adverb_density(book_path))
    book_genres = _read_book_genres(book_path)
    findings.extend(
        _scan_cliches(
            book_path,
            plugin_root=plugin_root,
            genres=book_genres or None,
        )
    )
    findings.extend(_scan_question_as_statement(book_path))
    findings.extend(_scan_sentence_repetitions(book_path))
    findings.extend(_scan_snapshots(book_path, plugin_root=plugin_root))
    findings.extend(_scan_callbacks(book_path))
    # Plot-logic findings (causality_inversion, chekhov_gun) — Issue #150.
    # Outranks clichés in the sort below; reader trust > prose tics.
    findings.extend(_scan_plot_holes(book_path))

    # Memoir-specific checks — run only when book_category is memoir.
    if book_category is None:
        book_category = _read_book_category(book_path)
    if book_category == "memoir":
        findings.extend(_scan_anonymization_leak(book_path))
        findings.extend(_scan_tidy_lesson_endings(book_path))
        findings.extend(_scan_reflective_platitudes(book_path))
        findings.extend(_scan_timeline_ambiguity(book_path))
        findings.extend(_scan_real_people_consistency(book_path))

    findings = _sort_findings(findings)

    if max_findings_per_category is not None:
        per_cat: dict[str, int] = defaultdict(int)
        capped: list[Finding] = []
        for f in findings:
            if per_cat[f.category] >= max_findings_per_category:
                continue
            per_cat[f.category] += 1
            capped.append(f)
        findings = capped

    # Summary
    summary: dict[str, dict[str, int]] = defaultdict(lambda: {"high": 0, "medium": 0})
    for f in findings:
        summary[f.category][f.severity] += 1

    return {
        "book_path": str(book_path),
        "chapters_scanned": len(drafts),
        "findings": [_finding_to_dict(f) for f in findings],
        "summary": {k: dict(v) for k, v in summary.items()},
    }


def _finding_to_dict(f: Finding) -> dict[str, Any]:
    return asdict(f)


__all__ = [
    # Constants surfaced for backward compat with the legacy module.
    "BLOCKING_VERBS",
    "BODY_PARTS",
    "DEFAULT_MIN_OCCURRENCES",
    "DEFAULT_NGRAM_SIZES",
    "SENSORY_TOKENS",
    "STOP_WORDS",
    "STRUCTURAL_HINTS",
    "_CATEGORY_RANK",
    # Public API
    "Finding",
    "Occurrence",
    # Private helpers re-exported for the legacy shim.
    "_classify",
    "_extract_patterns_from_author_dont",
    "_extract_patterns_from_rule",
    "_load_action_verbs",
    "_load_cliche_banlist",
    "_looks_structural",
    "_make_snippet",
    "_ngrams_in_line",
    "_read_allowed_repetitions",
    "_read_author_rules",
    "_read_book_category",
    "_read_book_genres",
    "_read_book_rules",
    "_read_chapter_drafts",
    "_read_people_profiles",
    "_read_snapshot_threshold",
    "_rule_label",
    "_scan_adverb_density",
    "_scan_anonymization_leak",
    "_scan_author_rules",
    "_scan_author_vocab",
    "_scan_body_state_tells",
    "_scan_book_rules",
    "_scan_callbacks",
    "_scan_cliches",
    "_scan_filter_words",
    "_scan_global_ai_tells",
    "_scan_global_shape_bans",
    "_scan_plot_holes",
    "_scan_question_as_statement",
    "_scan_real_people_consistency",
    "_scan_reflective_platitudes",
    "_scan_sentence_repetitions",
    "_scan_snapshots",
    "_scan_tidy_lesson_endings",
    "_scan_timeline_ambiguity",
    "_scan_writing_discoveries",
    "_sort_findings",
    "_strip_dialogue",
    "_strip_markdown",
    "_tokenise",
    "render_report",
    "scan_repetitions",
]

"""Banned-phrase aggregator for the chapter-writing brief (Issue #121).

Collects up to 50 deduplicated banned-phrase entries from four
sources, in priority order:

1. Book CLAUDE.md ``## Rules`` — ban-cued backticked phrases are block severity,
   watch/watch-for phrased rules are advisory (via ``classify_rule``).
2. Author vocabulary — flat literal-phrase ``donts`` rows in the
   ``author_discoveries`` SQLite table (block severity; Issue #604 —
   previously read from ``vocabulary.md`` directly).
3. Author Writing Discoveries — ``recurring_tics`` rows in the same table
   (block severity) — phrases promoted via ``/storyforge:harvest-author-rules``
   (Issue #151 follow-up).
4. Global anti-AI tells from ``reference/craft/anti-ai-patterns.md``
   (warn severity).

Each entry is ``{"phrase": str, "source": str, "severity": str}``.
"""

from __future__ import annotations

from pathlib import Path


def collect_banned_phrases(
    book_root: Path,
    plugin_root: Path,
    *,
    cap: int = 50,
) -> list[dict[str, str]]:
    """Return up to ``cap`` deduplicated banned-phrase entries.

    Imports are lazy so the loader stays usable even when the optional
    banlist-loader chain is unavailable (tests that monkey-patch
    sub-modules, partial installs).
    """
    # ``manuscript_checker`` exposes the same private helpers the hook
    # uses; stay consistent with the linter's view of the rules.
    from tools.analysis.manuscript_checker import (
        _extract_patterns_from_rule,
        _read_book_rules,
    )
    from tools.banlist_loader import (
        author_slug_from_book,
        book_language,
        load_author_vocab,
        load_author_writing_discoveries,
        load_global_ai_tells,
    )
    from tools.state.loaders.claudemd_sections import classify_rule as _classify_rule_text

    seen: set[str] = set()
    out: list[dict[str, str]] = []

    for rule in _read_book_rules(book_root):
        # Use classify_rule (same logic as rules_to_honor) instead of hardcoding
        # "block" — book rules with a watch/watch-for cue are advisory, not block
        # (Issue #453: banned_phrases and rules_to_honor were internally inconsistent).
        severity = _classify_rule_text(rule)
        for label, _pattern in _extract_patterns_from_rule(rule):
            key = label.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "phrase": label,
                    "source": "book_rules DB",
                    "severity": severity,
                }
            )

    try:
        from tools.banlist_loader import load_tone_banned_patterns

        tone_patterns, _unenforced = load_tone_banned_patterns(book_root)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-except
        tone_patterns = []
    for p in tone_patterns:
        key = p.label.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"phrase": p.label, "source": "plot/tone.md", "severity": p.severity})

    author_slug = author_slug_from_book(book_root)
    if author_slug:
        # ``load_author_vocab`` accepts a ``storyforge_home`` override
        # so tests can redirect away from ``~/.storyforge``; production
        # uses the default home directory.
        try:
            patterns = load_author_vocab(author_slug)
        except Exception:  # noqa: BLE001  # pylint: disable=broad-except
            patterns = []
        for p in patterns:
            key = p.label.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "phrase": p.label,
                    "source": "author vocabulary (donts, DB)",
                    "severity": p.severity,
                }
            )

        # Issue #151 follow-up: Writing-Discoveries-promoted tics. Loaded
        # AFTER vocabulary so vocabulary entries (canonical phrase store)
        # win on dedup.
        try:
            discovery_patterns = load_author_writing_discoveries(author_slug)
        except Exception:  # noqa: BLE001  # pylint: disable=broad-except
            discovery_patterns = []
        for p in discovery_patterns:
            key = p.label.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "phrase": p.label,
                    "source": p.source,
                    "severity": p.severity,
                }
            )

    try:
        # Issue #680: the global catalog is English-only — resolve the
        # book's declared language so a non-English book doesn't inherit
        # the English vocabulary into its writing brief's banned_phrases.
        global_tells = load_global_ai_tells(plugin_root, book_language(book_root))
    except Exception:  # noqa: BLE001  # pylint: disable=broad-except
        global_tells = []
    for p in global_tells:
        key = p.label.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "phrase": p.label,
                "source": "anti-ai-patterns.md",
                "severity": p.severity,
            }
        )
        if len(out) >= cap:
            break
    return out


__all__ = ["collect_banned_phrases"]

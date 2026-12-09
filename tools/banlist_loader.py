"""Unified loader for banned-phrase patterns.

The PostToolUse hook (#70) needs to enforce three independent banlists:

1. **Book-scoped** rules from the active book's ``CLAUDE.md`` (#70).
2. **Author-scoped** banned-vocabulary from the ``author_discoveries``
   SQLite table (``donts`` type — Issue #604; originally read from
   ``~/.storyforge/authors/{slug}/vocabulary.md`` directly, which went
   stale relative to the DB). Surfaces an explicit "this author never
   uses these words" list maintained per voice.
3. **Globally curated** AI-tells from
   ``reference/craft/anti-ai-patterns.md``. Default warn-severity so
   merging this on top of an existing book does not break drafts.

Each loader returns ``BannedPattern`` records with severity, source, and
human-readable reason so the hook can produce attributed block messages.

The module is dependency-free (stdlib only) so the hook can call it
inline without additional setup.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

SEVERITY_BLOCK = "block"
SEVERITY_WARN = "warn"


@dataclass(frozen=True)
class BannedPattern:
    """A single banned phrase or regex that the hook can scan against."""

    label: str  # human-readable display label
    pattern: re.Pattern[str]  # compiled regex
    severity: str  # SEVERITY_BLOCK | SEVERITY_WARN
    source: str  # provenance shown in block message
    reason: str = ""  # short explanation (truncated for display)
    chapter_limit: int = 0  # 0 = block on first hit; >0 = scaled limit


# ---------------------------------------------------------------------------
# Author-vocabulary loader
# ---------------------------------------------------------------------------

_BOOK_AUTHOR_LINE_RE = re.compile(
    r"^\s*-\s*\*\*Author:\*\*\s*(?P<name>[^\n(]+?)(?:\s*\(.*\))?\s*$",
    re.MULTILINE | re.IGNORECASE,
)

# Fallback source for author_slug_from_book(): standard-flow books never get
# a '- **Author:** ...' line written into CLAUDE.md — neither
# templates/book-claude-md.template nor init_book_claudemd() emit one — but
# create_book_structure() always writes `author: "<slug>"` into README.md
# frontmatter. Unlike the CLAUDE.md line (a display name that gets
# slugified), this field already holds the slug create_book_structure() was
# called with, so it's read as-is (Issue #630).
_README_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_README_AUTHOR_FIELD_RE = re.compile(r'^author:\s*"?(?P<slug>[^"\n]*)"?\s*$', re.MULTILINE)


def _slugify(text: str) -> str:
    """Local copy of ``tools.shared.paths.slugify`` to avoid a hard import
    dependency from the hook (which adds plugin_root to sys.path lazily)."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text.strip("-")


def author_slug_from_book(book_root: Path) -> str | None:
    """Extract the author slug from a book's ``CLAUDE.md`` Book Facts.

    Looks for a line shaped like ``- **Author:** Ethan Cole (...)`` and
    slugifies the display name. Falls back to the ``author:`` field in the
    book's README.md frontmatter (already a slug, not a display name) when
    no tool ever wrote that CLAUDE.md line — the standard-flow case
    (Issue #630). Returns ``None`` if neither source yields a value.
    """
    claudemd = book_root / "CLAUDE.md"
    if claudemd.is_file():
        try:
            text = claudemd.read_text(encoding="utf-8")
        except OSError:
            text = ""
        match = _BOOK_AUTHOR_LINE_RE.search(text)
        if match:
            name = match.group("name").strip()
            if name:
                return _slugify(name)

    return _author_slug_from_readme(book_root)


def _author_slug_from_readme(book_root: Path) -> str | None:
    """README.md frontmatter fallback for author_slug_from_book() (Issue #630)."""
    readme = book_root / "README.md"
    if not readme.is_file():
        return None
    try:
        text = readme.read_text(encoding="utf-8")
    except OSError:
        return None
    fm_match = _README_FRONTMATTER_RE.match(text)
    if not fm_match:
        return None
    field_match = _README_AUTHOR_FIELD_RE.search(fm_match.group(1))
    if not field_match:
        return None
    slug = field_match.group("slug").strip()
    return slug or None


# ---------------------------------------------------------------------------
# Book language — Issue #680
#
# The global AI-tell catalog (Section 1 vocabulary, Section 11 shapes) is
# English-only, but the loaders below used to be called with no language at
# all — so an English-only pattern list got applied to every book regardless
# of its declared ``language``, reading a non-English book as "clean" and
# false-positiving on word-start matches (``Rich`` -> ``richtig``). This
# reads the same ``language:`` README.md frontmatter field
# ``tools.state.parsers.parse_book_readme()`` exposes (default ``"en"``),
# without importing that module's PyYAML dependency — this module stays
# stdlib-only so the hook can call it inline.
# ---------------------------------------------------------------------------

_README_LANGUAGE_FIELD_RE = re.compile(
    r"""^language:\s*["']?(?P<lang>[A-Za-z_-]+)["']?\s*(?:#.*)?$""", re.MULTILINE
)


def book_language(book_root: Path) -> str:
    """Read a book's declared ``language`` from its README.md frontmatter.

    Defaults to ``"en"`` when the file, its frontmatter block, or the field
    itself is absent — matching :func:`tools.state.parsers.parse_book_readme`'s
    default so both readers agree on the same book.
    """
    readme = book_root / "README.md"
    if not readme.is_file():
        return "en"
    try:
        text = readme.read_text(encoding="utf-8")
    except OSError:
        return "en"
    fm_match = _README_FRONTMATTER_RE.match(text)
    if not fm_match:
        return "en"
    field_match = _README_LANGUAGE_FIELD_RE.search(fm_match.group(1))
    if not field_match:
        return "en"
    # Primary subtag only: "en-US" / "de_DE" -> "en" / "de".
    lang = re.split(r"[-_]", field_match.group("lang").strip().lower())[0]
    return lang or "en"


def _global_catalog_path(plugin_root: Path, language: str) -> Path:
    """Resolve the global anti-AI catalog file for ``language``.

    ``"en"`` keeps resolving the original, suffix-less
    ``anti-ai-patterns.md`` (Issue #680 adds the parameter without moving
    the English file). Any other language resolves to
    ``anti-ai-patterns.<language>.md`` — present once a language-specific
    catalog is added (Issue #681 ships German first); absent languages
    simply have no file, which the callers below treat as "no catalog".
    """
    lang = re.split(r"[-_]", (language or "en").strip().lower())[0] or "en"
    if not re.fullmatch(r"[a-z]{2,3}", lang):
        lang = "en" if not lang else "invalid"
    suffix = "" if lang == "en" else f".{lang}"
    return plugin_root / "reference" / "craft" / f"anti-ai-patterns{suffix}.md"


def has_global_catalog(plugin_root: Path, language: str) -> bool:
    """True if a global anti-AI catalog file exists for ``language``."""
    return _global_catalog_path(plugin_root, language).is_file()


def _strip_parenthetical(text: str) -> str:
    """Remove trailing parenthetical clarifications like '(metaphorical)'."""
    return re.sub(r"\s*\([^)]+\)\s*", " ", text).strip()


def load_author_vocab(
    author_slug: str,
    *,
    storyforge_home: Path | None = None,
) -> list[BannedPattern]:
    """Load forbidden-word patterns for an author from the discoveries DB.

    Issue #604: this used to parse an author's ``vocabulary.md`` file
    directly. That file stopped being the write target once
    ``write_author_banned_phrase``/``add_vocabulary_entry`` (Issue #281)
    and the ``scripts/migrate_vocabulary_to_db.py`` migration (Issue #293)
    landed — all of it, plus anything added/removed since, now lives in
    the ``author_discoveries`` SQLite table (``donts`` type). Reading the
    frozen file meant a deleted phrase stayed enforced forever and a newly
    added one was invisible; this now reads the same live table
    :func:`load_author_dont_rules` does.

    Only rows that look like a *flat* literal-phrase bullet — no backtick
    or bold ``**Title**`` marker — are parsed here. Those are exactly the
    historical ``vocabulary.md ## Banned Words`` entries (migrated
    verbatim) and any plain phrase added via ``add_vocabulary_entry``.
    Backtick-wrapped (``write_author_banned_phrase``) rows and bold-titled
    rows containing an italic example after a ban cue (harvest-author-rules'
    usual shape) are already extracted by :func:`load_author_dont_rules` —
    skipping every backtick row and every bold-titled row :func:`_extract_dont_patterns`
    already matches here keeps the two loaders' output from reporting the
    same DB row twice under different categories, and avoids mis-parsing
    e.g. `` `math` — too on the nose`` as a literal phrase containing
    backtick characters. A bold-titled row that does *not* match that
    extractor's shape (e.g. a bare ``**word** (parenthetical)`` bullet with
    no italic/backtick pattern) used to be a silent gap — enforced by
    neither loader, with no diagnostic telling the author (Issue #604's
    review discussion). Issue #638 closes it: such a row falls back to a
    literal derived from the bold title itself (reusing the same
    bold-title/quoted-phrase extraction :func:`_build_patterns_from_tic_db_texts`
    uses for recurring tics), so every ``donts`` row is enforced by exactly
    one of the two loaders.

    ``donts`` rows also include free-form text from
    ``add_vocabulary_entry(entry_type="banned", ...)``, which stores
    caller-supplied text verbatim with no format contract. A caller that
    passes a full sentence rather than a short phrase gets a literal
    (and effectively unenforceable) sentence-length ``BannedPattern``
    rather than an error — this loader does not attempt to guess intent
    out of free text.

    Splits aliases on `` / ``, strips parentheticals, and emits one
    ``BannedPattern`` per unique cleaned phrase. Severity is always
    ``block`` — author-scoped bans express the user's voice intent and are
    non-negotiable.
    """
    texts = _query_author_discoveries(author_slug, "donts", storyforge_home)
    if not texts:
        return []

    patterns: list[BannedPattern] = []
    seen: set[str] = set()

    for entry in texts:
        if "`" in entry:
            continue  # fully handled by load_author_dont_rules's backtick extraction
        if "**" in entry:
            if _extract_dont_patterns(entry):
                # Ban-cue + italic shape — load_author_dont_rules already
                # extracts this; don't emit it a second time.
                continue
            # Bold-titled row with no backtick/italic pattern in either
            # extractor's shape (Issue #638) — derive a literal from the
            # bold title instead of leaving it silently unenforced.
            title_match = _BOLD_TITLE_PREFIX_RE.match(entry.strip())
            if not title_match:
                continue
            for phrase in _extract_phrases_from_bold_title(title_match.group("title")):
                cleaned = _strip_parenthetical(phrase).strip()
                if len(cleaned) < 2:
                    continue
                key = cleaned.lower()
                if key in seen:
                    continue
                seen.add(key)
                pattern = _build_inflection_pattern(cleaned)
                patterns.append(
                    BannedPattern(
                        label=cleaned,
                        pattern=pattern,
                        severity=SEVERITY_BLOCK,
                        source="author-vocab (donts, DB, bold-title fallback)",
                        reason="banned for this author voice (derived from bold title; no backtick/italic pattern)",
                    )
                )
            continue
        for raw_alias in entry.split(" / "):
            cleaned = _strip_parenthetical(raw_alias).strip()
            if len(cleaned) < 2:
                continue
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            pattern = _build_inflection_pattern(cleaned)
            patterns.append(
                BannedPattern(
                    label=cleaned,
                    pattern=pattern,
                    severity=SEVERITY_BLOCK,
                    source="author-vocab (donts, DB)",
                    reason="banned for this author voice",
                )
            )
    return patterns


def _build_inflection_pattern(text: str) -> re.Pattern[str]:
    """Compile a regex that matches the phrase plus common inflections.

    Strategy:

    - Multi-word and hyphenated phrases get an exact ``\\b...\\b`` match.
      They are usually idiomatic; matching inflections has too many edge
      cases to be worth the complexity.
    - Single words ending in a silent ``e`` (``delve``, ``embrace``) drop
      the ``e`` from the stem so suffixes like ``-ed``, ``-ing``, ``-es``
      land on the verbal root and still match (``delved``, ``delving``,
      ``embraced``).
    - Other single words use ``\\b{word}\\w*`` to catch the bare form
      and any added suffix (``embark`` → ``embarked``, ``embarking``).

    A leading ``\\b`` keeps ``redelve`` from matching ``delve``.
    """
    is_single_word = " " not in text and "-" not in text
    if not is_single_word:
        return re.compile(rf"\b{re.escape(text)}\b", re.IGNORECASE)

    stem = text[:-1] if len(text) > 3 and text.endswith("e") else text
    return re.compile(rf"\b{re.escape(stem)}\w*", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Author Writing Discoveries — Issue #151 follow-up
# ---------------------------------------------------------------------------
#
# Discoveries promoted via /storyforge:harvest-author-rules are stored in the
# ``author_discoveries`` table (``recurring_tics`` type, since #281). The
# bullets are bold-titled (` - **Title** — rationale`); the scannable phrase
# is typically wrapped in double-quotes inside the bold title (e.g.
# `**Vague-noun "thing" als Fallback**`). Without this loader, those tics
# were invisible to the chapter-writing brief and the manuscript-checker
# (#151 follow-up).
#
# Severity and chapter_limit extensions:
#
# - Adding ``[warn]`` or ``[advisory]`` anywhere in the bullet text downgrades
#   the finding to SEVERITY_WARN — the hook reports it without blocking.
#   Use for tics that are context-dependent (sometimes acceptable).
# - Adding ``Max N per chapter`` / ``Max N–M per chapter`` / ``Max einmal pro
#   Kapitel`` in the bullet text sets a per-chapter cap. The hook allows up to
#   that many hits before emitting a finding. The same German phrasing already
#   used in existing tic bullets is accepted.

# ``[warn]`` / ``[advisory]`` anywhere in a bullet body → SEVERITY_WARN.
_DISCOVERY_WARN_RE = re.compile(r"\[(?:warn|advisory)\]", re.IGNORECASE)

# ``Max N per chapter``, ``Max N–M pro Kapitel``, ``Max einmal pro Kapitel``.
# Handles the German "Max. N–M pro Kapitel" phrasing (with trailing period on
# "Max") and "einmal"/"once" as a synonym for 1.
_DISCOVERY_LIMIT_RE = re.compile(
    r"\bmax(?:imum)?\.?\s+"
    r"(?:(?P<once>once|einmal)"
    r"|(?:(?P<low>\d+)\s*[-–—]\s*)?(?P<high>\d+))"
    r"\s+(?:per|pro)\s+(?:chapter|kapitel)\b",
    re.IGNORECASE,
)


def _extract_discovery_severity(text: str) -> str:
    """Return SEVERITY_WARN when ``[warn]`` / ``[advisory]`` is present."""
    return SEVERITY_WARN if _DISCOVERY_WARN_RE.search(text) else SEVERITY_BLOCK


def _extract_discovery_limit(text: str) -> int:
    """Parse per-chapter cap from a tic bullet body.

    Returns the integer limit (upper bound for ranges, 1 for once/einmal),
    or 0 when no cap is declared (block on first hit).
    """
    match = _DISCOVERY_LIMIT_RE.search(text)
    if not match:
        return 0
    if match.group("once"):
        return 1
    upper = match.group("high") or match.group("low")
    try:
        return int(upper)
    except ValueError:
        return 0


_DOUBLE_QUOTE_RE = re.compile(r'[“„”"]([^“„”"]{2,})[”"]')

# Recurring-Tic bullet with separately-captured title + body (#212). Body
# spans from the title's closing ``**`` to the next bullet, blank line, or
# end-of-section.
_RECURRING_TIC_BULLET_RE = re.compile(
    r"^-\s+(?P<title>\*\*[^*]+\*\*)\s*(?P<body>.*?)(?=^-\s+|^\s*$|\Z)",
    re.MULTILINE | re.DOTALL,
)

# Backtick-wrapped content inside a bullet body — same shape as the book-rule
# extractor uses. Regex hint characters trigger compile-as-regex; otherwise
# the inner text is escaped and matched literally.
_BACKTICK_CONTENT_RE = re.compile(r"`([^`\n]+)`")
_REGEX_HINT_CHARS = set("|()[]\\^$?+*{}")

# True nested-quantifier detection (Issue #635). The guard this replaces
# (``\)[+*{]`` in tools.analysis.chapter_validator) flagged ANY group
# followed by ANY quantifier character — including a bounded one like
# ``(?:being){2}``, which is safe: a bounded repeat count caps backtracking
# regardless of what's inside. An unboundedly-repeated group with a
# non-repeating body (``(foo)+``) is linear, not exponential, either.
# The actual ReDoS shape (``(a+)+``, ``(a*)*``) needs BOTH the group's own
# quantifier AND something inside the group's body to be unbounded (``+``,
# ``*``, or an open-ended ``{n,}``) — only that combination is flagged.
_UNBOUNDED_QUANTIFIER_IN_BODY_RE = re.compile(r"(?<!\\)(?:[+*]|\{\d*,\})")
_QUANTIFIER_AFTER_GROUP_RE = re.compile(r"(?:[+*]|\{\d*,\d*\})")


def _group_quantifier_is_unbounded(pattern: str, pos: int) -> bool:
    """True if the quantifier starting at ``pos`` is unbounded (``+``,
    ``*``, or ``{n,}`` with no upper bound). No quantifier, ``?``, and a
    bounded ``{n}``/``{n,m}`` all return ``False``."""
    m = _QUANTIFIER_AFTER_GROUP_RE.match(pattern, pos)
    if not m:
        return False
    text = m.group(0)
    if text in ("+", "*"):
        return True
    return text[1:-1].endswith(",")  # "{n,}" (open range) vs "{n,m}" (bounded)


def has_nested_unbounded_quantifier(pattern: str) -> bool:
    """Detect a quantified group whose body itself contains an unbounded
    quantifier AND which is itself unboundedly quantified — the actual
    ReDoS risk shape, not merely "a group followed by some quantifier"
    (Issue #635). Malformed/unbalanced parens return ``False`` and let the
    caller's own ``re.compile`` surface the real error.
    """
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "(":
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if pattern[j] == "\\":
                    j += 2
                    continue
                if pattern[j] == "(":
                    depth += 1
                elif pattern[j] == ")":
                    depth -= 1
                j += 1
            if depth != 0:
                return False
            body = pattern[i + 1 : j - 1]
            if _group_quantifier_is_unbounded(pattern, j) and _UNBOUNDED_QUANTIFIER_IN_BODY_RE.search(body):
                return True
            i = j
            continue
        i += 1
    return False


def compile_backtick_pattern(raw: str) -> re.Pattern[str] | None:
    """Compile a backtick-wrapped rule string as regex or escaped literal.

    Shared by every backtick extractor in this plugin — the hook
    (``_extract_dont_patterns``, ``_extract_patterns_from_tic_body``) and
    the manuscript checker (``tools.analysis.manuscript.rules``
    ``_extract_patterns_from_rule``/``_extract_patterns_from_author_dont``)
    — so a book rule or author don't is a regex in one place and a literal
    in another only when the author actually wrote a plain string, never
    because one extractor applied a different ReDoS guard than another
    (Issue #635).

    Regex-hint characters trigger compile-as-regex, UNLESS the content
    also has a genuine nested unbounded quantifier
    (:func:`has_nested_unbounded_quantifier`), in which case it's compiled
    as an escaped literal instead — inert for that pattern's regex intent,
    but safe. Returns ``None`` on a malformed regex; the caller skips it.
    """
    inner = raw.strip()
    try:
        if any(c in _REGEX_HINT_CHARS for c in inner) and not has_nested_unbounded_quantifier(inner):
            return re.compile(raw, re.IGNORECASE)
        return re.compile(re.escape(raw), re.IGNORECASE)
    except re.error:
        return None


def _title_inner_quotes(title: str) -> list[str]:
    """Return only the double-quoted phrases embedded in a bold title.

    Unlike :func:`_extract_phrases_from_bold_title`, this helper does NOT
    fall back to the title text when no quotes are present — it returns
    ``[]``. Callers use the empty result as the signal that body-level
    extraction should kick in (#212).
    """
    if not title:
        return []
    bold_match = re.match(r"\*\*(?P<inner>.+)\*\*\s*$", title.strip())
    if not bold_match:
        return []
    inner = bold_match.group("inner").strip()
    if not inner:
        return []
    quoted = [m.group(1).strip() for m in _DOUBLE_QUOTE_RE.finditer(inner)]
    quoted = [q for q in quoted if len(q) >= 2]
    seen: set[str] = set()
    out: list[str] = []
    for q in quoted:
        key = q.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
    return out


# Leading bold title of a DB donts row, e.g. "**tapestry**" out of
# "**tapestry** (metaphorical use)" — load_author_vocab()'s bold-title
# fallback (Issue #638) extracts just this prefix and hands it to
# _extract_phrases_from_bold_title(), which expects the bold markup alone,
# not trailing parenthetical/example text after it.
_BOLD_TITLE_PREFIX_RE = re.compile(r"^(?P<title>\*\*[^*]+\*\*)")


def _extract_phrases_from_bold_title(title: str) -> list[str]:
    """Extract scannable phrases from a Writing-Discoveries bullet's bold title.

    The bold title may carry one or more double-quoted phrases that are the
    actual scannable patterns; if no quotes are present, the whole title text
    (sans asterisks and whitespace) is the pattern.

    Both ASCII (``"x"``) and German typographic (``„x"``) double-quote pairs
    are recognized. Single-character quoted phrases are skipped (noise);
    in that case the function falls back to the bold-title text.

    Returns a deduplicated, order-preserving list. Empty/missing bold titles
    return ``[]``.
    """
    if not title:
        return []
    quoted = _title_inner_quotes(title)
    if quoted:
        return quoted
    cleaned = title.strip()
    bold_match = re.match(r"\*\*(?P<inner>.+)\*\*\s*$", cleaned)
    if not bold_match:
        return []
    inner = bold_match.group("inner").strip()
    return [inner] if len(inner) >= 2 else []


def _extract_patterns_from_tic_body(body: str) -> list[tuple[str, re.Pattern[str] | None]]:
    """Extract scannable patterns from a Recurring-Tic bullet body (#212).

    Walks the body prose AFTER the bold title and returns one entry per
    pattern. Two sources, in order:

    1. **Backtick patterns** — same heuristic as
       :func:`tools.analysis.manuscript.rules._extract_patterns_from_rule`.
       If the content carries regex metacharacters it compiles as a regex;
       otherwise literal substring.
    2. **Double-quoted phrases** of at least 3 characters. Both ASCII
       (``"x"``) and German typographic (``„x"``) quote pairs are accepted.

    Each tuple is ``(label, compiled_pattern_or_None)``:

    - When ``compiled_pattern`` is not ``None``, the caller should use it
      directly (backtick path — preserves regex intent).
    - When it is ``None``, the caller compiles via
      :func:`_build_discovery_pattern` (quoted-phrase path — gets the
      same inflection-aware compilation as title quotes).

    Returns a deduplicated, order-preserving list. Empty body returns ``[]``.
    """
    if not body:
        return []

    out: list[tuple[str, re.Pattern[str] | None]] = []
    seen: set[str] = set()

    for m in _BACKTICK_CONTENT_RE.finditer(body):
        raw = m.group(1)
        inner = raw.strip()
        if len(inner) < 2:
            continue
        key = inner.lower()
        if key in seen:
            continue
        seen.add(key)
        compiled = compile_backtick_pattern(raw)
        if compiled is None:
            continue
        out.append((inner, compiled))

    for m in _DOUBLE_QUOTE_RE.finditer(body):
        phrase = m.group(1).strip()
        if len(phrase) < 3:
            continue
        key = phrase.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append((phrase, None))

    return out


# ---------------------------------------------------------------------------
# Book tone.md "Banned Prose Patterns" section (Issue #682)
# ---------------------------------------------------------------------------

_TONE_BANNED_HEADING_RE = re.compile(
    r"^(?P<hashes>#{2,6})[ \t]+Banned Prose Patterns\b[^\n]*$",
    re.IGNORECASE | re.MULTILINE,
)
_MD_HEADING_LINE_RE = re.compile(r"^(?P<hashes>#{1,6})[ \t]+\S")
_BULLET_START_RE = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?P<body>.*)$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_PLACEHOLDER_BULLET_RE = re.compile(r"^[*_]*\s*e\.g\.", re.IGNORECASE)
_TONE_SOURCE = "plot/tone.md"


def parse_tone_banned_bullets(tone_text: str) -> list[str]:
    """Return the bullets of the ``Banned Prose Patterns`` section of tone.md.

    The heading is matched at any level from 2 to 6; the section runs to the
    next heading of the same or a shallower level. Wrapped bullets are joined
    into one string, HTML comments and ``e.g.`` template placeholders are
    skipped.
    """
    m = _TONE_BANNED_HEADING_RE.search(tone_text)
    if not m:
        return []
    level = len(m.group("hashes"))
    body_lines: list[str] = []
    for line in tone_text[m.end():].splitlines():
        h = _MD_HEADING_LINE_RE.match(line)
        if h and len(h.group("hashes")) <= level:
            break
        body_lines.append(line)
    body = _HTML_COMMENT_RE.sub("", "\n".join(body_lines))

    bullets: list[str] = []
    current: list[str] | None = None
    for line in body.splitlines():
        start = _BULLET_START_RE.match(line)
        if start:
            if current is not None:
                bullets.append(" ".join(current))
            current = [start.group("body").strip()]
        elif current is not None and line.strip() and line[:1] in (" ", "\t"):
            current.append(line.strip())
        else:
            if current is not None:
                bullets.append(" ".join(current))
            current = None
    if current is not None:
        bullets.append(" ".join(current))
    return [
        b for b in (re.sub(r"\s+", " ", x).strip() for x in bullets)
        if b and not _PLACEHOLDER_BULLET_RE.match(b)
    ]


def _bullet_patterns(bullet: str) -> list[tuple[str, re.Pattern[str]]]:
    out: list[tuple[str, re.Pattern[str]]] = []
    seen: set[str] = set()
    for m in _BACKTICK_CONTENT_RE.finditer(bullet):
        raw = m.group(1)
        inner = raw.strip()
        if len(inner) < 2:
            continue
        compiled = compile_backtick_pattern(raw)
        if compiled is None or compiled.pattern.lower() in seen:
            continue
        seen.add(compiled.pattern.lower())
        out.append((inner, compiled))
    return out


def tone_bullet_is_enforceable(bullet: str) -> bool:
    """True when the bullet carries at least one compilable backtick pattern."""
    return bool(_bullet_patterns(bullet))


def load_tone_banned_rule_texts(book_root: Path) -> tuple[list[str], list[str]]:
    """Return ``(enforceable_bullets, unenforced_bullets)`` from plot/tone.md.

    A bullet is enforceable when it carries at least one backtick-wrapped
    pattern that compiles. Every other bullet is returned verbatim as
    unenforced: patterns are never guessed from free prose. Missing file or
    section yields two empty lists.
    """
    tone_path = Path(book_root) / "plot" / "tone.md"
    try:
        text = tone_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [], []
    enforceable: list[str] = []
    unenforced: list[str] = []
    for bullet in parse_tone_banned_bullets(text):
        (enforceable if _bullet_patterns(bullet) else unenforced).append(bullet)
    return enforceable, unenforced


def load_tone_banned_patterns(book_root: Path) -> tuple[list[BannedPattern], list[str]]:
    """Load ``(patterns, unenforced)`` from the book's tone.md banned section.

    Patterns carry the severity (``[warn]`` / ``[advisory]`` tag, else block)
    and the ``Max. N pro Kapitel`` density limit of their bullet, exactly as
    book rules and author tics do.
    """
    enforceable, unenforced = load_tone_banned_rule_texts(book_root)
    patterns: list[BannedPattern] = []
    seen: set[str] = set()
    for bullet in enforceable:
        severity = _extract_discovery_severity(bullet)
        limit = _extract_discovery_limit(bullet)
        for label, compiled in _bullet_patterns(bullet):
            key = compiled.pattern.lower()
            if key in seen:
                continue
            seen.add(key)
            patterns.append(
                BannedPattern(
                    label=label,
                    pattern=compiled,
                    severity=severity,
                    source=_TONE_SOURCE,
                    reason="banned prose pattern from the book's tone.md",
                    chapter_limit=limit,
                )
            )
    return patterns, unenforced


# ---------------------------------------------------------------------------
# SQLite helpers — stdlib only (dependency-free for hook use)
# ---------------------------------------------------------------------------


def _author_db_path(storyforge_home: Path | None = None) -> Path:
    home = storyforge_home or (Path.home() / ".storyforge")
    return home / "db" / "authors.db"


def _query_author_discoveries(
    author_slug: str,
    discovery_type: str,
    storyforge_home: Path | None = None,
) -> list[str] | None:
    """Return ``text`` values from ``author_discoveries`` table, or ``None`` if
    the DB file is absent.

    Returns ``None`` (not an empty list) when the DB does not exist — callers
    treat ``None`` as "no data available" and return ``[]``.  An empty list
    means the DB exists but the author has no entries of this type.

    A query failure against an *existing* DB file (locked, corrupt, schema
    drift) also returns ``None`` — same as "no data" — but is distinct
    enough (author-scoped enforcement going silently blind rather than an
    author genuinely having no bans yet) to warrant a stderr note; this is
    now the sole read path for all three author-scoped loaders (Issue
    #604), so a swallowed failure here silently disables far more than it
    used to.
    """
    import sqlite3  # stdlib — keeps the module dependency-free for hook use
    import sys

    db_path = _author_db_path(storyforge_home)
    if not db_path.is_file():
        return None
    conn = None
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT text FROM author_discoveries"
            " WHERE author_slug=? AND discovery_type=? ORDER BY id",
            (author_slug, discovery_type),
        ).fetchall()
        return [r["text"] for r in rows]
    except Exception as exc:  # noqa: BLE001  # pragma: no cover
        print(
            f"[banlist_loader] could not read author_discoveries for "
            f"'{author_slug}' [{discovery_type}]: {exc}",
            file=sys.stderr,
        )
        return None
    finally:
        if conn is not None:
            conn.close()


def _build_patterns_from_tic_db_texts(texts: list[str]) -> list[BannedPattern]:
    """Convert ``author_discoveries`` DB rows (``recurring_tics``) to ``BannedPattern`` list.

    The ``text`` column stores the bullet body without the leading ``- ``
    prefix (e.g. ``**"thing"** — concretize on sight.``).  We reconstruct a
    minimal bullet so the existing parsing helpers can be reused verbatim.
    """
    source = "author writing discoveries (DB)"
    reason = "recurring tic promoted from a finished book"
    seen: set[str] = set()
    patterns: list[BannedPattern] = []

    def _emit(label: str, compiled: re.Pattern[str], severity: str, chapter_limit: int) -> None:
        cleaned = _strip_parenthetical(label).strip()
        if len(cleaned) < 2:
            return
        key = cleaned.lower()
        if key in seen:
            return
        seen.add(key)
        patterns.append(
            BannedPattern(
                label=cleaned,
                pattern=compiled,
                severity=severity,
                source=source,
                reason=reason,
                chapter_limit=chapter_limit,
            )
        )

    for text in texts:
        # Prepend "- " so _RECURRING_TIC_BULLET_RE can match; DB stores body only.
        bullet_match = _RECURRING_TIC_BULLET_RE.match("- " + text + "\n")
        if not bullet_match:
            continue
        bold_title = bullet_match.group("title")
        body_text = bullet_match.group("body") or ""
        full_bullet = bold_title + " " + body_text
        sev = _extract_discovery_severity(full_bullet)
        limit = _extract_discovery_limit(full_bullet)

        title_quotes = _title_inner_quotes(bold_title)
        if title_quotes:
            for phrase in title_quotes:
                _emit(
                    phrase,
                    _build_discovery_pattern(_strip_parenthetical(phrase).strip()),
                    sev,
                    limit,
                )
            continue

        body_patterns = _extract_patterns_from_tic_body(body_text)
        if body_patterns:
            for label, compiled in body_patterns:
                if compiled is None:
                    cleaned_lbl = _strip_parenthetical(label).strip()
                    if len(cleaned_lbl) < 2:
                        continue
                    _emit(label, _build_discovery_pattern(cleaned_lbl), sev, limit)
                else:
                    _emit(label, compiled, sev, limit)
            continue

        for phrase in _extract_phrases_from_bold_title(bold_title):
            _emit(
                phrase,
                _build_discovery_pattern(_strip_parenthetical(phrase).strip()),
                sev,
                limit,
            )

    return patterns


def load_author_writing_discoveries(
    author_slug: str,
    *,
    storyforge_home: Path | None = None,
) -> list[BannedPattern]:
    """Load scannable recurring-tic phrases for an author from the DB.

    Reads from the ``author_discoveries`` SQLite table (``recurring_tics``
    type). Returns ``[]`` when the DB is absent or the author has no entries.
    """
    db_texts = _query_author_discoveries(author_slug, "recurring_tics", storyforge_home)
    if db_texts is None:
        return []
    return _build_patterns_from_tic_db_texts(db_texts)



def _build_discovery_pattern(text: str) -> re.Pattern[str]:
    """Compile a tolerant pattern for Writing-Discoveries phrases.

    Single-word phrases reuse :func:`_build_inflection_pattern` (so that
    promoted single tics like ``thing`` still match ``things`` etc.).
    Multi-word or punctuation-containing phrases use ``(?<!\\w)PHRASE(?!\\w)``
    look-arounds — these match correctly even when the phrase ends with a
    period (``\\b...\\b`` fails there because ``.`` is non-word and EOL/space
    is also non-word, so no word-boundary fires).
    """
    is_simple_single_word = " " not in text and "-" not in text and not any(
        c in text for c in ".,!?;:'\""
    )
    if is_simple_single_word:
        return _build_inflection_pattern(text)
    escaped = re.escape(text)
    return re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Author Don'ts (block-severity) — Issue #210
# ---------------------------------------------------------------------------
#
# ``### Don'ts`` is the third subsection under ``## Writing Discoveries`` in
# the author profile. Where Recurring Tics encodes the scannable phrase
# inside the bold title's double-quotes, Don'ts encodes patterns either in
# backtick regexes (Section 11 style) or in italic example sentences.
# Without this loader, the elegant-abstraction register patterns shipped in
# PR #209 had to be duplicated into every book's CLAUDE.md to scan.

_DONTS_HEADER_RE = re.compile(
    r"^###\s+Don[’'’ʼ]?ts\s*$",
    re.MULTILINE | re.IGNORECASE,
)
_HOOK_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
_HOOK_ITALIC_RE = re.compile(r"(?<![\*\w])\*([^*\n]{3,})\*(?![\*\w])")
_HOOK_BAN_CUE_RE = re.compile(
    r"\b(banned|ban|avoid|never|don[’']?t\s+use|do\s+not\s+use|limit|no\s+\w+|"
    r"vermeide[nt]?|nie(?:mals)?(?:\s+(?:verwenden?|nutzen|benutzen|einsetzen))?|"
    r"kein(?:e[srnm]?)?\b|verboten|raus|"
    r"nicht\s+(?:\S+\s+)?(?:verwenden?|nutzen|benutzen|einsetzen|schreiben|tippen))\b",
    re.IGNORECASE,
)

# Recommendation-marker vocabulary (#217): text from the start of a Don't
# bullet up to the first marker is the "ban window" — italic/quoted phrases
# found there are banned examples; a marker (Render/Instead:/→/...) hands
# off to a positive/recommended example that must NOT be extracted as
# banned. Shared by this module's hook-side extractor and the manuscript
# checker's (tools.analysis.manuscript.rules._extract_patterns_from_author_dont)
# so a don't with both a banned and a recommended phrase can't have the hook
# block the recommended one while the checker correctly ignores it, or vice
# versa (Issue #637 — previously only the checker applied this window).
_RECOMMENDATION_MARKER_RE = re.compile(
    r"(?:"
    r"\bRender\b"
    r"|\bReplace\b"
    r"|\bUse\s+instead\b"
    r"|\bInstead\s*:"
    r"|\bAllowed\s*:"
    r"|\bBetter\s*:"
    r"|\bRewrite\s+as\b"
    r"|\bRather\s*:"
    r"|→"
    r")",
    re.IGNORECASE,
)


def extract_ban_window(rule: str) -> str:
    """Return the slice of ``rule`` before the first recommendation marker.

    A marker found inside an ``*italic*`` span is part of the example, not
    a boundary signal, so italic content is masked with spaces (keeping
    character positions stable) before searching for the marker. Returns
    the whole rule unchanged when no marker is present.
    """
    masked = _HOOK_ITALIC_RE.sub(lambda m: " " * len(m.group(0)), rule)
    marker = _RECOMMENDATION_MARKER_RE.search(masked)
    return rule[: marker.start()] if marker else rule


def _extract_dont_patterns(rule: str) -> list[tuple[str, re.Pattern[str]]]:
    """Hook-side extractor — block-tier patterns from a single Don't bullet.

    Pulls backticked strings (regex or literal) plus italic phrases when
    the bullet carries a ban cue. Quoted phrases are intentionally
    skipped: the hook keeps to the strict #70 convention of "backticks and
    italics only count as hard-block". Italic extraction is bounded by
    :func:`extract_ban_window` (#217/#637) — phrases after a recommendation
    marker are positive examples, not bans.
    """
    patterns: list[tuple[str, re.Pattern[str]]] = []
    seen: set[str] = set()

    def _add(label: str, compiled: re.Pattern[str]) -> None:
        key = compiled.pattern.lower()
        if key in seen:
            return
        seen.add(key)
        patterns.append((label, compiled))

    for m in _HOOK_BACKTICK_RE.finditer(rule):
        raw = m.group(1)
        inner = raw.strip()
        if len(inner) < 2:
            continue
        compiled = compile_backtick_pattern(raw)
        if compiled is None:
            continue
        _add(inner, compiled)

    if _HOOK_BAN_CUE_RE.search(rule):
        ban_window = extract_ban_window(rule)
        for m in _HOOK_ITALIC_RE.finditer(ban_window):
            raw = m.group(1).strip()
            cleaned = raw.rstrip(".,!?;:").strip()
            if len(cleaned) < 3:
                continue
            _add(raw, re.compile(re.escape(cleaned), re.IGNORECASE))

    return patterns


def _build_patterns_from_dont_db_texts(texts: list[str]) -> list[BannedPattern]:
    """Convert ``author_discoveries`` DB rows (``donts``) to ``BannedPattern`` list."""
    patterns: list[BannedPattern] = []
    seen: set[str] = set()
    for text in texts:
        for label, compiled in _extract_dont_patterns(text):
            key = compiled.pattern.lower()
            if key in seen:
                continue
            seen.add(key)
            patterns.append(
                BannedPattern(
                    label=label,
                    pattern=compiled,
                    severity=SEVERITY_BLOCK,
                    source="author dont rules (DB)",
                    reason="forbidden shape across all books by this author",
                )
            )
    return patterns


def load_author_dont_rules(
    author_slug: str,
    *,
    storyforge_home: Path | None = None,
) -> list[BannedPattern]:
    """Load scannable don't-rules for an author from the DB.

    Reads from the ``author_discoveries`` SQLite table (``donts`` type).
    Returns ``[]`` when the DB is absent or the author has no entries.
    """
    db_texts = _query_author_discoveries(author_slug, "donts", storyforge_home)
    if db_texts is None:
        return []
    return _build_patterns_from_dont_db_texts(db_texts)


# ---------------------------------------------------------------------------
# Global anti-AI shape bans — Issue #213
# ---------------------------------------------------------------------------
#
# Section 11 of ``reference/craft/anti-ai-patterns.md`` documents the
# elegant-abstraction-register shapes as ``**Banned shape:** `regex```
# lines. PR #209 shipped these as reference text; this loader reads them
# at warn-severity so every author profile inherits the catalog without
# having to manually copy the regex into ``### Don'ts``.

_SECTION_11_HEADER_RE = re.compile(
    r"^##\s+11\.\s+",
    re.MULTILINE,
)
_NEXT_TOP_SECTION_RE = re.compile(
    r"^##\s+\d+\.\s+",
    re.MULTILINE,
)
_BANNED_SHAPE_LINE_RE = re.compile(
    r"^\*\*Banned\s+shape:\*\*\s*`([^`\n]+)`",
    re.MULTILINE | re.IGNORECASE,
)


def load_global_shape_bans(plugin_root: Path, language: str = "en") -> list[BannedPattern]:
    """Parse banned-shape regexes from the Section 11 catalog for ``language``.

    Returns one :class:`BannedPattern` per ``**Banned shape:** `regex```
    line found between the Section 11 header and the next top-level
    ``## N. ...`` heading. Invalid regexes are silently skipped so a
    single malformed line cannot break the global advisory layer.

    ``language`` resolves which catalog file is read (Issue #680) — see
    :func:`_global_catalog_path`. A language with no catalog file (every
    language but ``"en"`` today) returns ``[]`` rather than silently
    falling back to the English shapes, which are regexes over English
    word order and would false-positive on unrelated text.

    Severity is always ``warn`` — these shapes are advisory baselines.
    Authors who want hard-block treatment override per-profile via
    ``### Don'ts``.
    """
    path = _global_catalog_path(plugin_root, language)
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []

    header = _SECTION_11_HEADER_RE.search(text)
    if not header:
        return []
    section_text = text[header.end():]
    next_section = _NEXT_TOP_SECTION_RE.search(section_text)
    if next_section:
        section_text = section_text[: next_section.start()]

    patterns: list[BannedPattern] = []
    seen: set[str] = set()

    for match in _BANNED_SHAPE_LINE_RE.finditer(section_text):
        regex_src = match.group(1).strip()
        if not regex_src:
            continue
        key = regex_src.lower()
        if key in seen:
            continue
        try:
            compiled = re.compile(regex_src, re.IGNORECASE)
        except re.error:
            continue
        seen.add(key)
        patterns.append(
            BannedPattern(
                label=regex_src,
                pattern=compiled,
                severity=SEVERITY_WARN,
                source="global anti-ai (Section 11 shapes)",
                reason="elegant-abstraction-register pattern",
            )
        )
    return patterns


# ---------------------------------------------------------------------------
# Global anti-AI tells (warn-severity)
# ---------------------------------------------------------------------------

_ANTI_AI_SECTION_RE = re.compile(
    r"^###\s+Heavily\s+Flagged\s+Words\s+and\s+Phrases.*$",
    re.MULTILINE | re.IGNORECASE,
)
_NUMBERED_ENTRY_RE = re.compile(r"^\d+\.\s+(?P<line>.+)$", re.MULTILINE)
_BOLD_TERM_RE = re.compile(r"\*\*([^*]+)\*\*")
_DASH_SPLIT_RE = re.compile(r"\s+[—-]\s+")


def load_global_ai_tells(plugin_root: Path, language: str = "en") -> list[BannedPattern]:
    """Parse the AI-tell vocabulary from the Section 1 catalog for ``language``.

    Reads the ``### Heavily Flagged Words and Phrases`` section, extracts
    each numbered entry's bolded terms (split on `` / ``), and emits one
    ``BannedPattern`` per unique phrase. Severity is ``warn`` — global
    advisory rather than user-asserted. Promotion to ``block`` is the
    job of the per-author or per-book banlist.

    ``language`` resolves which catalog file is read (Issue #680) — see
    :func:`_global_catalog_path`. A language with no catalog file (every
    language but ``"en"`` today) returns ``[]``: single-word entries here
    compile to ``\\b{stem}\\w*`` (see :func:`_build_inflection_pattern`), so
    applying the English vocabulary to another language doesn't just miss —
    it false-positives on any word that happens to start the same way
    (``Rich`` matches German ``richtig``/``Richtung``).
    """
    path = _global_catalog_path(plugin_root, language)
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []

    section_match = _ANTI_AI_SECTION_RE.search(text)
    if not section_match:
        return []
    section_text = text[section_match.end() :]
    next_section = re.search(r"^##+\s+\S", section_text, re.MULTILINE)
    if next_section:
        section_text = section_text[: next_section.start()]

    patterns: list[BannedPattern] = []
    seen: set[str] = set()

    for entry in _NUMBERED_ENTRY_RE.finditer(section_text):
        line = entry.group("line")
        parts = _DASH_SPLIT_RE.split(line, maxsplit=1)
        bold_zone = parts[0]
        explanation = parts[1].strip() if len(parts) > 1 else ""

        bold_terms = [m.group(1) for m in _BOLD_TERM_RE.finditer(bold_zone)]
        for raw in bold_terms:
            cleaned = _strip_parenthetical(raw).strip()
            if len(cleaned) < 2:
                continue
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            pattern = _build_inflection_pattern(cleaned)
            short_reason = explanation[:120] if explanation else "AI-tell vocabulary"
            patterns.append(
                BannedPattern(
                    label=cleaned,
                    pattern=pattern,
                    severity=SEVERITY_WARN,
                    source="global anti-ai",
                    reason=short_reason,
                )
            )
    return patterns

# StoryForge — Plugin Specification

Canonical definition of how StoryForge behaves: skill routing, workflows, project structure, status progressions and the rules every skill follows. Skills, tests and the `book_categories/` docs refer to this file.

## Overview

StoryForge is a Claude Code plugin for writing fiction **and memoir**: from brainstorming through concept, plot, characters, world-building, chapter-by-chapter writing, to export as EPUB/PDF/MOBI. Author profiles ensure authentic voice — not generic AI output.

Books carry a `book_category` field (`fiction` | `memoir`) that gates category-specific craft and skill behavior. See **Book Category** below.

## Configuration

- Config: `~/.storyforge/config.yaml`
- Cache: `~/.storyforge/cache/state.json`
- Authors: `~/.storyforge/authors/{slug}/`
- Venv: `~/.storyforge/venv/`
- Content: `~/projekte/book-projects/` (configurable)
- `{plugin_root}` = the plugin's root directory (the one containing `.claude-plugin/plugin.json`)

## MCP Server

Server name: `storyforge-mcp`

Use MCP tools for ALL state operations. Direct file parsing in skills bypasses caching and validation — go through MCP.

## Book Category

Every book carries a `book_category` field in its README frontmatter:

| Value | Meaning | Default |
|-------|---------|---------|
| `fiction` | Invented narrative, fiction-shaped craft | ✓ default for new books and for legacy books missing the field |
| `memoir` | Personal narrative shaped from lived experience | Set explicitly via `create_book_structure(book_category="memoir")` |

Category-specific knowledge lives at `{plugin_root}/book_categories/{category}/`:

- `book_categories/fiction/README.md` — pointer to canonical fiction docs (this file, `reference/craft/`)
- `book_categories/memoir/README.md` — memoir conventions, structure types, craft index
- `book_categories/memoir/craft/` — six memoir-specific craft references (structure types, scene vs. summary, emotional truth, real-people ethics, memoir anti-AI patterns, theme development)
- `book_categories/{fiction,memoir}/status-model.md` — per-category status interpretation

Resolve the path from a skill via MCP `get_book_category_dir(category)`.

`book_category` is **orthogonal** to `book_type` (length class: `short-story | novelette | novella | novel | epic`). A "memoir novella" is valid; the two fields don't constrain each other.

Skills branch on `book_category` (epic #97, complete): category-specific skills come as fiction/memoir pairs that refuse the other category and route to their twin, and shared skills switch to a memoir mode on the field. See Important Rule 20, "Memoir Workflows" and the load lists under "Craft Knowledge Base".

## Skill Routing

| User Intent | Skill |
|------------|-------|
| "New book" / "Neues Buch" | `/storyforge:new-book` IMMEDIATELY |
| "Buch-Idee" / "Story-Idee" / "Roman-Idee" / "Fiction-Idee" / "Brainstorm a story/book/novel" / "Was könnte ich schreiben?" / "neue Geschichte" | `/storyforge:brainstorm` (only when fiction context is clear; defer if ambiguous) |
| "Meine Buch-Ideen" / "Story-Ideen" / "Was habe ich an Buchideen gespeichert?" | `/storyforge:ideas` |
| Book title/name mentioned | `/storyforge:resume [name]` |
| "What's next?" / "Was steht an?" | `/storyforge:next-step` — workflow status question, NOT emotional block |
| "Dashboard" / "Status" / "Fortschritt" | `/storyforge:book-dashboard` |
| "Konzept" / "Develop concept" | `/storyforge:book-conceptualizer` |
| "Serie planen" / "Series" | `/storyforge:series-planner` |
| "Autor anlegen" / "Create author" | `/storyforge:create-author` |
| "Autor löschen" / "Delete author" / "Autorenprofil entfernen" | `/storyforge:delete-author` |
| "Buch studieren" / "Study this PDF" | `/storyforge:study-author` |
| "Plot" / "Handlung" / "Struktur" (fiction) | `/storyforge:plot-architect` |
| "Plot" / "Handlung" / "Struktur" / "Aufbau" / "narrative arc" (memoir) | `/storyforge:plot-architect-memoir` |
| "Charakter" / "Character" / "Figur" / "Person" (fiction) | `/storyforge:character-creator` |
| "Charakter" / "Character" / "Figur" / "Person" / "real people" (memoir) | `/storyforge:character-creator-memoir` |
| "Welt" / "World" / "Setting" / "Magic System" | `/storyforge:world-builder` |
| "Kapitel schreiben" / "Write chapter" (fiction) | `/storyforge:chapter-writer` |
| "Kapitel schreiben" / "Write chapter" (memoir) | `/storyforge:chapter-writer-memoir` |
| "Kapitel reviewen" / "Review chapter" (fiction) | `/storyforge:chapter-reviewer` |
| "Kapitel reviewen" / "Review chapter" (memoir) | `/storyforge:chapter-reviewer-memoir` |
| "Humanize chapter" / "AI-Tells entfernen" / "chapter humanizer" / "AI-Sätze raus" | `/storyforge:chapter-humanizer` |
| "Kapitel proofreaden" / "Proofread chapter" / "Korrekturlesen" / "Spelling check" / "Grammar check" | `/storyforge:chapter-proofreader` |
| "chapter fixer" / "Findings fixen" / "Review-Findings umsetzen" / "fix reviewer findings" | `/storyforge:chapter-fixer` |
| "Szene umschreiben" / "rewrite this scene" / "scene neu schreiben" (fiction, already-drafted chapter) | `/storyforge:chapter-scene-rewriter` |
| "Continuity prüfen" / "Check continuity" / "Zeitlinie prüfen" / "Timeline prüfen" | `/storyforge:continuity-checker` |
| "Voice check" / "Klingt das nach AI?" | `/storyforge:voice-checker` |
| "Voice harvest" / "Stimme ernten" / "Feedback in die Autorenstimme" / "chapter voice harvest" | `/storyforge:chapter-voice-harvest` |
| "Author check" / "Style check" / "Positive check" / "Banter fehlt" / "Sarcasm fehlt" / "Stil prüfen" / "Positive Marker" | `/storyforge:author-check` |
| "Manuscript check" / "Prose check" / "Repetition check" / "Wiederholungen prüfen" / "Prose tics" / "Buch prüfen" (fiction) | `/storyforge:manuscript-checker` |
| "Manuscript check (memoir)" / "Prose check" / "Repetition check" / "Wiederholungen prüfen" / "Prose tics" / "Buch prüfen" (memoir) | `/storyforge:manuscript-checker-memoir` |
| "Beta-Leser gewinnen" / "ARC-Team aufbauen" / "Beta Promo" / "Beta reader recruitment" / "StoryOrigin Kampagne" | `/storyforge:beta-promo-writer` |
| "Beta feedback" / "ARC feedback" / "Reader feedback" / "Beta-Feedback verarbeiten" | `/storyforge:beta-feedback` |
| "problem:" / "recurring issue:" / "report issue" / "regel melden" / "Regel eintragen" | `/storyforge:report-issue` |
| "promote rule" / "rule global machen" / "Regel hochstufen" / "promote to author" / "promote to global" | `/storyforge:promote-rule` |
| "harvest author rules" / "book to author" / "author rules" / "promote findings" / "Findings ins Autorenprofil" / "Buch-Erkenntnisse promoten" | `/storyforge:harvest-author-rules` |
| "harvest evolution" / "evolve characters" / "harvest character evolution" / "Charakter-Evolution ernten" / "Tracker abgleichen" | `/storyforge:harvest-character-evolution` |
| "bootstrap from series" / "bootstrap book" / "Charaktere aus Serie initialisieren" / "Charakter-Snapshots für B2/B3 initialisieren" | `/storyforge:bootstrap-book-from-series` |
| "rules audit" / "regeln prüfen" / "rules check" / "rules cleanup" / "audit my rules" | `/storyforge:rules-audit` |
| "backfill promises" / "promises nachfüllen" / `/storyforge:backfill-promises` | `/storyforge:backfill-promises` |
| "backfill style principles" / "style principles nachfüllen" / "style_principles backfill" / "positive markers backfill" / `/storyforge:backfill-style-principles` | `/storyforge:backfill-style-principles` |
| "Recherche" / "Research" | `/storyforge:researcher` |
| "Sensitivity" / "Problematisch?" | `/storyforge:sensitivity-reader` (memoir: Categories 3–5 only; Categories 1–2 route to `memoir-ethics-checker`) |
| "Ethics check" / "Consent check" / "Einwilligungen prüfen" / "Personen prüfen" | `/storyforge:memoir-ethics-checker` (memoir only) |
| "Emotional truth" / "Deepen scene" / "Memoir scene check" / "Felt sense" / "Emotionale Wahrheit" / "Szene vertiefen" / "Erinnerung prüfen" | `/storyforge:emotional-truth-prompt` (memoir only) |
| "Export" / "EPUB" / "PDF" / "MOBI" | `/storyforge:export-engineer` |
| "Create/generate an ARC" / "Advance Reader Copy" / "uncorrected proof" | `/storyforge:export-engineer --arc` (producing feedback on an ARC that came back → `/storyforge:beta-feedback` instead) |
| "Übersetzen" / "Translate" | `/storyforge:translator` |
| "Cover" / "Buchcover" | `/storyforge:cover-artist` |
| "Cover-Typografie" / "Cover typography" / "Typography mockup" / "Titel-Schriftzug" / "Titel aufs Cover" | `/storyforge:cover-typography-mockup` |
| "Promo" / "Social Media" / "Marketing" / "bewerben" | `/storyforge:promo-writer` |
| "Klappentext" / "Blurb" / "Back cover" / "Back-cover copy" | `/storyforge:promo-writer` (starts at blurb step) |
| "Neues Genre" / "Genre-Mix" | `/storyforge:genre-creator` |
| "I'm stuck" / "Ich komme nicht weiter" / "blockiert" / "kann nicht schreiben" / "keine Motivation" / "Schreibblockade" / "keine Lust" | `/storyforge:unblock` — emotional/creative block, NOT a workflow question |
| "Rolling planner" / "Next scene" / "Was kommt als nächstes?" / "Nächste Szene planen" / "Discovery writer" | `/storyforge:rolling-planner` |
| `Regel:` / `Workflow:` / `Callback:` prefix, "merke dir" | `/storyforge:register-callback` |
| "Session starten" / "Start session" / "StoryForge starten" / `/storyforge:start` | `/storyforge:start-session` |
| "Hilfe" / "Help" | `/storyforge:help` |
| "Setup" / "Einrichten" | `/storyforge:setup` |
| "Config" / "Konfiguration" | `/storyforge:configure` |

## Workflow Pipeline

```
1. Create Author Profile → Study PDFs (optional)
2. Brainstorm → New Book → Concept
3. Plot Architecture → Characters → World
4. Chapter Writing → Chapter Review → Chapter Voice Harvest → Chapter Humanizer → Chapter Proofread
5. Revision → Export → Translation (optional)
6. Voice Checker (optional, standalone score check)
```

### Standard Workflow (Outliner)
1. `/storyforge:create-author` — Define writing style (incl. `author_writing_mode`)
2. `/storyforge:study-author` — (Optional) Analyze PDFs for style extraction
3. `/storyforge:new-book` — Create project scaffold + resolve writing mode
4. `/storyforge:book-conceptualizer` — Develop concept in 5 phases
5. `/storyforge:plot-architect` — Structure plot with acts, beats, arcs + tonal document
6. `/storyforge:character-creator` — Build characters with depth
7. `/storyforge:world-builder` — Setting, rules, history

### Discovery Writer Workflow (Pantser)
1. `/storyforge:create-author` — Define writing style (`author_writing_mode: discovery`)
2. `/storyforge:new-book` — Create project scaffold (skips `plot-architect` suggestion)
3. `/storyforge:book-conceptualizer` — Concept only (premise + protagonist + core tension)
4. `/storyforge:character-creator` — Core characters (no arc planning required)
5. `/storyforge:rolling-planner` — Before each writing session: scene recipe (Goal / Conflict / Consequence)
6. (repeat 5 → chapter-writer for each chapter)

### Plantser Workflow (Hybrid)
1. `/storyforge:create-author` — Define writing style (`author_writing_mode: plantser`)
2. `/storyforge:new-book` — Create project scaffold
3. `/storyforge:book-conceptualizer` — Concept in 5 phases
4. `/storyforge:plot-architect` — Minimal Viable Outline only (6 key beats, no full chapter plan)
5. `/storyforge:character-creator` — Core characters
6. `/storyforge:rolling-planner` — Scene-by-scene planning buffer (3-5 scenes ahead)
8. `/storyforge:chapter-writer` — Write chapters in author's voice (loads timeline + travel matrix + tonal document + chapter timeline)
9. `/storyforge:continuity-checker` — (Optional, after several chapters) Validate timeline and location consistency
10. `/storyforge:chapter-reviewer` — Review each chapter for craft, voice, structure, and AI-tells.
    On FAIL/WARN, apply the findings via `/storyforge:chapter-fixer` (ad hoc, not a fixed pipeline
    step) as targeted `Edit`-tool patches — never re-run `chapter-writer` for this, it's
    append-only and would corrupt the existing draft rather than fix it. `chapter-fixer` also
    takes ad-hoc author observations directly, without a formal reviewer run. For findings dense
    enough to need a whole-scene reconstruction, **fiction** uses `/storyforge:chapter-scene-rewriter`
    instead — it replaces one scene's text in place via a single `Edit`, unlike `chapter-writer`'s
    append-only mode. **Memoir has no in-place scene rewriter yet** — keep dense findings in
    `chapter-fixer`'s smaller rounds, or edit the scene manually; `chapter-writer-memoir` is
    append-only and would corrupt the draft the same way `chapter-writer` does. Re-run
    chapter-reviewer / chapter-reviewer-memoir afterward to confirm either path. `manuscript-checker`'s
    chapter-anchored findings route the same way.
10a. `/storyforge:author-check` — (Optional, after chapter-writer or chapter-reviewer) Positive style compliance gate: checks presence of style_principles Writing Discoveries and quantitative prose targets; counterpart to the constraint-only tools
10a2. `/storyforge:chapter-voice-harvest` — (After the review loop, before the humanizer; runs on whatever feedback was logged, whether or not fixer/scene-rewriter were used) Classifies the chapter's logged review feedback (accepted, reworked, rejected), resolves conflicts and walks the author through recurring voice patterns before promoting them into the author profile with genre scope. When the author says they changed the text themselves it first compares the draft with the baseline Claude last wrote (fiction only, changes above three words, weight 1.5). Skips with one line when nothing is logged. Humanizer and proofreader decisions are logged after it and picked up by the next chapter
10b. `/storyforge:chapter-humanizer` — Targeted AI-construction scan; starts from a deterministic pre-scan (`scan_chapter_ai_tells`: catalog shapes, flagged vocabulary, author bans, per-scene density rules, narration dash density), identifies Section 11 elegant-abstraction shapes and flagged vocabulary, proposes human alternatives interactively (each verified with `check_replacement_text`), reports a before/after metric delta; runs AFTER chapter-reviewer craft fixes
10c. `/storyforge:chapter-proofreader` — Language correctness per chapter: spelling, grammar, punctuation — runs AFTER humanizer pass; explanations in author's native_language
10d. `/storyforge:manuscript-checker` — (At drafting → revision transition) Scan the whole manuscript for book-rule violations, clichés, dialogue punctuation, filter words, adverb density, and cross-chapter repetition
10e. `/storyforge:beta-promo-writer` — (Once status is Revision or later) Recruit beta readers/ARC reviewers: StoryOrigin campaign setup (screening + feedback-form questions) and platform recruitment posts. Precedes both the ARC file itself (step 13, `export-engineer --arc`) and the feedback that comes back
10f. `/storyforge:beta-feedback` — (After eBook/ARC stage — produce the ARC itself via `/storyforge:export-engineer --arc`, step 13 below) Process curated beta-reader feedback, triage, revision plan
11. `/storyforge:voice-checker` — (Optional) Holistic AI-authenticity score (0–100) across 7 dimensions; use when you want a scorecard rather than targeted fixes; not a required step in the standard workflow
12. `/storyforge:cover-artist` — Generate cover prompts
12a. `/storyforge:cover-typography-mockup` — (After the text-free cover is imported) HTML mockup Artifact for adding title/author typography, tool-specific guidance (Canva/GIMP/Photoshop)
13. `/storyforge:export-engineer` — EPUB/PDF/MOBI via Pandoc (`--arc` for an uncorrected-proof copy, e.g. for step 10e's beta-reader platforms — can run before chapters are Final)
14. `/storyforge:promo-writer` — Social media campaign (FB, Instagram, TikTok, X, Bluesky, Newsletter)
15. `/storyforge:translator` — Translate to other languages

### Memoir Workflows

All memoir skill phases are now wired (Phases 1–4). Memoir books flow through memoir-specific paths automatically via `book_category` branching.

**Phase 1–2 skills (foundation + core branching):**

- `/storyforge:new-book` — scaffolds memoir-shaped tree (`people/` instead of `characters/`, no `world/`, structure-types outline) when `book_category: memoir` is selected (Issue #63)
- `/storyforge:book-dashboard` — surfaces `Category` and `Length` separately, re-labels people table for memoir (Issue #63)
- `/storyforge:book-conceptualizer` (memoir mode) — 5-phase concept with Phase 3 *Scope*; memoir-blurb conventions in Phase 5 (Issue #60)
- `/storyforge:character-creator-memoir` — real-people handler; consent_status, anonymization, people-log (Issue #59, split out from character-creator in #177)
- `/storyforge:plot-architect-memoir` — narrative-arc shaping; four structure types (Issue #58, split out from plot-architect in #126)
- `/storyforge:chapter-writer` (memoir mode) — memoir craft loads; consent gates; people-log closes (Issue #57)

**Phase 3 skills (memoir-specific):**

- `/storyforge:manuscript-checker-memoir` — memoir-specific pattern passes (Issue #61, split out from manuscript-checker in #138)
- `/storyforge:voice-checker` (memoir mode) — Dimension 8 memoir AI-tells (Issue #62)
- `/storyforge:memoir-ethics-checker` — consent/defamation/anonymization scan; export-engineer Step 0 (Issue #65)
- `/storyforge:emotional-truth-prompt` — 7-dimension felt-sense analysis; memoir-only (Issue #66)

**Phase 4 supporting skills — now wired (Issue #64):**

- `/storyforge:brainstorm` (memoir mode) — excavation mode: three-question framework (why this story / why you / why now); refuses to invent memoir material
- `/storyforge:create-author` (memoir mode) — subject_position field (writing-self / writing-other / shared), relationship-to-material, off_limits; memoir-specific influence list; memoir AI-tell banlist pre-populated
- `/storyforge:researcher` (memoir mode) — self-research categories (memory verification, period detail, place recovery, timeline anchoring); verifies and reports gaps honestly
- `/storyforge:world-builder` (memoir mode) — Setting Notes mode: four-question sensory anchoring per location; memory vs. researched tagging; no Travel Matrix
- `/storyforge:rolling-planner` (memoir mode) — life-stakes questions instead of plot-stakes; skip tactical sanity check for memoir
- `/storyforge:continuity-checker` (memoir mode) — people-log instead of canon-log; real-world plausibility check instead of Travel Matrix; no matrix reconstruction
- `/storyforge:chapter-reviewer` (memoir mode) — memoir anti-AI patterns (6-point dimension); consent gate flags; people-log continuity; dialog reconstruction honesty check
- `/storyforge:cover-artist` (memoir mode) — photographic/typographic/portrait brief; period color palette; no AI-generated real-person likenesses
- `/storyforge:promo-writer` (memoir mode) — 4-element memoir blurb (hook / personal stake / universal theme / tone signal); memoir quote card guidance
- `/storyforge:beta-promo-writer` (memoir mode) — feedback-form questions swap character-surprise for resonance/anonymization-authenticity questions; anonymization aliases enforced in all public recruitment text
- `/storyforge:study-author` (memoir mode) — voice excavation from personal writing (journals, letters, diaries); privacy-safe analysis; no Phase 2.5 gate for memoir

## Project Structure

Books live at `{content_root}/projects/{slug}/`:
```
{book-slug}/
├── README.md           # Book metadata (YAML frontmatter)
├── synopsis.md         # Back-cover blurb + long synopsis
├── plot/               # outline.md, acts.md, timeline.md (story calendar), tone.md (tonal guard rails), canon-log.md (story bible), arcs.md
├── characters/         # INDEX.md + individual character files
├── world/              # setting.md (incl. Travel Matrix), rules.md, history.md, glossary.md
├── research/           # sources.md + notes/
├── chapters/
│   └── {NN-slug}/
│       ├── README.md   # Chapter metadata + outline
│       └── draft.md    # The actual prose
├── cover/              # brief.md, prompts.md, art/
├── promo/              # (created on demand) {platform}.md, quotes.md, hashtags.md, calendar.md, beta/{...}.md
├── export/             # front-matter.md, back-matter.md, back-matter-arc.md (opt-in, hand-created), blurb.md, output/
└── translations/       # {lang}/ with glossary.md + chapters/
```

For `book_category: memoir` projects, the layout differs at scaffold time (#63 / #59):

- `people/` replaces `characters/` — real-person profiles with `person_category`, `consent_status`, `anonymization`, `real_name` fields. Created via MCP `create_person()`.
- `world/` is omitted — real settings live in `research/sources.md` and the chapters' own setting prose.
- `plot/` ships `structure.md` instead of `acts.md` + `arcs.md`.

The indexer projects `book["people"]` for memoir books and `book["characters"]` for fiction; both keys exist on every book so consumers can ask without a category check (the irrelevant key is `{}`). Legacy memoir books that pre-date #59 fall back to `characters/` automatically — `resolve_people_dir` in `tools/shared/paths.py` handles the lookup.

## Status Progressions

### Book
```
Idea → Concept → Research → Plot Outlined → Characters Created →
World Built → Drafting → Revision → Editing → Proofread → Export Ready → Published
```

**Auto-derivation from chapter state** (Issue #21): the indexer derives an effective book status from chapter aggregates. It only ever escalates forward — never moves backward. Rules:

| Book tier | Trigger |
|-----------|---------|
| `Drafting` | any chapter past `Outline` |
| `Revision` | every chapter at Revision rank or higher (incl. alias `review`) |
| `Proofread` | every chapter `Final` |

`Editing`, `Export Ready`, and `Published` remain **explicit** — they require qualitative judgment beyond chapter-state aggregation.

**Auto-sync to disk** (Issue #25): `rebuild_state()` writes the derived status back to README frontmatter when it's a **forward move** from the on-disk value. Floor rule — a user-set higher tier (`Export Ready`, `Published`) is never silently downgraded by chapter aggregates. Sync events are returned in the `synced` field of the rebuild response. Books without any frontmatter block get a minimal one created. `book.status_disk` remains as a debug signal (after auto-sync it always matches `book.status`).

Chapter-status aliases for ranking (display string is preserved):

| Alias | Canonical rank |
|-------|----------------|
| `review`, `reviewed` | Revision |
| `drafting` | Draft |
| `polishing` | Polished |
| `done` | Final |

### Chapter
```
Outline → Draft → Revision → Polished → Final
```

### Character
```
Concept → Profile → Backstory → Arc Defined → Final
```

### Memoir status interpretation

The book status sequence is **identical** for `book_category: memoir`. Several stages carry shifted intent (e.g., `Plot Outlined` = narrative arc identified; `Characters Created` = people profiles drafted with consent decisions). Phase 3 quality gates (consent verification, emotional-truth pass) are documented in `book_categories/memoir/status-model.md`. `memoir-ethics-checker` (#65) enforces the consent gate; `emotional-truth-prompt` (#66) enforces the felt-sense pass — both now wired.

## Author Profiles

Authors live at `~/.storyforge/authors/{slug}/`:
- `profile.md` — Style, voice, techniques (YAML frontmatter)
- `vocabulary.md` — Preferred-word notes and signature phrases (read-only reference; banned words/Don'ts enforcement reads the `author_discoveries` DB, not this file — Issue #604)
- `studied-works/` — Analysis files from PDF imports
- `examples/` — Sample texts

Writing Discoveries carry `genres` and `universal`. The `style_principles` filters treat `memoir` as a genre of every memoir book; `chapter-voice-harvest` promotes memoir rules as `style_principles` tagged `memoir`, so they do not apply to fiction books. `donts` and `recurring_tics` are not genre-filtered (they feed the enforced banlist), so the harvest never writes voice rules there.

## Genre System

Genres at `{plugin_root}/genres/{name}/README.md`. Three types:
1. **Base genres** — Standalone: horror, fantasy, sci-fi, thriller, mystery, romance, drama, literary-fiction, historical, contemporary, supernatural
2. **Cross-cutting** — Always combined: lgbtq
3. **Mix genres** — Pre-defined combos: dark-fantasy, paranormal-romance

Books can combine 1-3 genres.

## Craft Knowledge Base

- `{plugin_root}/reference/craft/` — 33 universal/fiction-craft reference documents
- `{plugin_root}/reference/genre/` — genre-specific craft guides
- `{plugin_root}/book_categories/memoir/craft/` — 6 memoir-specific craft documents (structure types, scene vs. summary, emotional truth, real-people ethics, memoir anti-AI patterns, theme development)

Each doc in `reference/craft/` carries a `book_categories: [...]` frontmatter (Issue #56) that declares whether it applies to `[fiction]`, `[fiction, memoir]`, or other future categories. Most apply to both; the five fiction-only docs (`character-creation`, `character-arcs`, `plot-craft`, `world-building`, `theme-development`) are tagged `[fiction]` because memoir handles those concerns differently (see `book_categories/memoir/craft/real-people-ethics.md` and, for theme specifically, `book_categories/memoir/craft/memoir-theme-development.md` — Issue #371).

Skills MUST load relevant craft references before generating creative content. Each skill names its loads per category (list below); nothing filters by frontmatter automatically, so a skill must not load a doc whose `book_categories` frontmatter excludes the current book's category.

- `book-conceptualizer` → fiction loads: theme-development, story-structure, plot-craft, conflict-types. Memoir loads (via `book_categories/memoir/craft/`): memoir-theme-development, memoir-structure-types, emotional-truth, scene-vs-summary, real-people-ethics, memoir-anti-ai-patterns. Memoir replaces Phase 3 (Conflict) with Phase 3 (Scope).
- `chapter-writer` → both modes load: chapter-construction, dialog-craft, show-dont-tell, pacing-guide, anti-ai-patterns, prose-style, simile-discipline. Fiction adds: genre craft, `world/setting.md` (Travel Matrix), `canon_brief` from DB (Issue #297 — replaces direct `plot/canon-log.md` read). Memoir uses same DB-backed `canon_brief` (replaces direct `plot/people-log.md` read); adds: `book_categories/memoir/craft/scene-vs-summary.md`, `emotional-truth.md`, `memoir-anti-ai-patterns.md`, `real-people-ethics.md`, `plot/structure.md` (structure_type). Both modes enforce consent gate via `consent_status_warnings` — refused-tier warnings halt drafting (#57).
- `chapter-reviewer` → loads: dos-and-donts, anti-ai-patterns, chapter-construction, dialog-craft, show-dont-tell, simile-discipline (memoir mode adds: `book_categories/memoir/craft/memoir-anti-ai-patterns.md`)
- `chapter-fixer` → loads: `reference/craft/chapter-writing-shared.md` (`§ User Feedback Handling`, to verify a finding before patching it) and the author profile via `get_author()`. Consumes chapter-anchored findings from `chapter-reviewer`/`chapter-reviewer-memoir`/`manuscript-checker`, or an ad-hoc observation from the author directly — no independent craft-reference load beyond the shared feedback-verification procedure. (`rules-audit` edits rule definitions, not chapter prose, so it never hands off a chapter+line finding directly.)
- `chapter-scene-rewriter` (fiction-only for now) → loads the same prerequisite set as `chapter-writer`'s fiction mode (chapter writing brief, author profile, genre craft, world/timeline/canon files, book CLAUDE.md) plus `reference/craft/chapter-writing-shared.md` (`§ Pre-Logic Audit`, `§ EA-Scan Protocol`, `§ User Feedback Handling`, `§ Fact Recording Gate`). Replaces one scene's text in an already-drafted chapter via a single `Edit` call — reached from `chapter-fixer`'s Surgical Mode Rule 6, `chapter-reviewer`'s Suggested Next Step, or invoked directly. Memoir books are redirected at Step 0 (no consent-gate/anonymization support yet).
- `plot-architect` (fiction-only since #126) → loads: story-structure, plot-craft, tension-and-suspense, conflict-types. Refuses memoir books and routes to `plot-architect-memoir`.
- `plot-architect-memoir` (memoir-only, split out in #126) → 6-step narrative-arc workflow (#58) that loads `book_categories/memoir/craft/memoir-structure-types.md`, `scene-vs-summary.md`, `emotional-truth.md`, `memoir-anti-ai-patterns.md`; the user picks one of four structure types (chronological / thematic / braided / vignette), persisted via `set_memoir_structure_type` MCP tool to `plot/structure.md` frontmatter.
- `character-creator` (fiction-only since #177) → loads: character-creation, character-arcs, dialog-craft + genre. Refuses memoir books and routes to `character-creator-memoir`.
- `character-creator-memoir` (memoir-only, split out in #177) → 6-step real-people handler (#59) that loads `book_categories/memoir/craft/real-people-ethics.md`, `emotional-truth.md`, `memoir-anti-ai-patterns.md`; writes to `people/{slug}.md` via `create_person` MCP tool with the four-category ethics schema.
- `sensitivity-reader` (category-split) → Categories 1–2 (Representation, Harmful Tropes) are fiction-only and route memoir books to `memoir-ethics-checker`. Categories 3–5 (Cultural Accuracy, Trauma Handling, Power Dynamics) run for both categories — `memoir-ethics-checker` covers consent/defamation only, not these three.
- `world-builder` → loads: world-building (memoir typically skips this skill — real settings are documented in `world/setting.md` via research, not invention)
- `voice-checker` → loads: anti-ai-patterns, prose-style, dos-and-donts (memoir mode adds: `book_categories/memoir/craft/memoir-anti-ai-patterns.md`; runs Dimension 8 memoir-specific AI-tells: reflective platitude, "looking back" hinges, tidy lesson endings, hedging-as-humility, therapeutic reframe, explanation-after-image — Issue #62)
- `chapter-voice-harvest` → loads: `voice-dimensions` craft reference (closed vocabulary, precedence, classification procedure) and the author profile via `get_author()`. Reads the `review_feedback` log through the feedback MCP tools only; promotes through `write_author_discovery`. Never targets `recurring_tics` (that section feeds the banlist).
- `author-check` → loads: author profile (style_principles Writing Discoveries + quantitative targets) via `get_author()`; reads chapter draft directly; optionally reads existing `review.md` for constraint violation count (balance warning). No craft references needed — checks positive presence, not craft quality.
- `manuscript-checker` (fiction-only since #138) → base checks only (book-rule violations, plot holes, clichés, filter words, adverb density, cross-chapter repetition). Refuses memoir books and routes to `manuscript-checker-memoir`. Loads `reference/craft/book-rule-pattern-extraction.md`, `reference/craft/repetition-category-rules.md`, and `reference/craft/question-as-statement-handling.md` on demand during Step 5's interactive fix mode (Issue #574 split, shared with the memoir variant below).
- `manuscript-checker-memoir` (memoir-only, split out in #138) → base checks plus five memoir-specific passes: anonymization leaks, tidy-lesson endings, reflective platitudes, timeline ambiguity, real-people name-form consistency (Phase 3 #61). Same on-demand reference loads as `manuscript-checker` above.
- `promo-writer` → loads: genre README(s) for blurb tone guidance, `reference/promo/platforms.md` for platform characteristics
- `beta-promo-writer` → loads: genre README(s) for content-warning/community-fit guidance, `reference/promo/beta-platforms.md` for recruitment-framed platform characteristics and the screening-question/feedback-form banks (distinct from `platforms.md` — sales framing vs. recruitment framing)

## Important Rules

1. ALWAYS use MCP tools for state operations — direct file parsing bypasses caching and validation
2. ALWAYS load the author profile before writing ANY prose
3. ALWAYS load relevant craft references before creative skills
4. ALWAYS load genre README(s) before genre-specific work
5. ALWAYS generate prose in the author's voice — check anti-ai-patterns.md before writing. Generic vocabulary, smooth-but-flat rhythm, and AI-tells destroy authenticity.
6. ALL prose must be written in the author's voice (tone, vocabulary, rhythm)
7. Writing language is ENGLISH by default (configurable per book)
8. Code comments in English, user-facing output follows the user's global CLAUDE.md (language preference)
9. ALWAYS load `plot/timeline.md` before writing any chapter — temporal consistency is mandatory
10. ALWAYS load `world/setting.md` (Travel Matrix) before any scene involving travel or location
11. ALWAYS update `plot/timeline.md` after writing a chapter — one row per story-day
12. ALWAYS use `canon_brief` from `get_chapter_writing_brief()` before writing any chapter — it carries established facts from DB (Issue #297). Contradictions break canon and reader trust. If `extraction_method == "none"`, run `scripts/migrate_canon_log_to_db.py --execute` to import from `plot/canon-log.md`.
13. ALWAYS call `add_canon_fact(book_slug, chapter_num, subject, fact, domain=...)` after writing or revising a chapter — track new and changed facts in DB. `chapter_num` is the chapter's integer number, not the slug; pass `domain` by name (real order is `book_slug, chapter_num, subject, fact, book_num=1, domain=""`). For revisions use `is_revision=True` + `old_value` + `revision_impacts`.
14. ALWAYS verify user corrections before applying — quote the relevant text, check context, assess impact. If the correction seems wrong or the user may have misread the prose: present your analysis and explain why the original may be stronger, then explicitly ASK whether to apply the change or keep the original. The final decision is always the user's — pushback opens a discussion, it never decides the outcome unilaterally. The user's English comprehension may miss prose nuances, but the user still has final authority over every edit.
15. ALWAYS load `plot/tone.md` before writing any chapter (if it exists) — tonal consistency is mandatory
16. ALWAYS update the `## Chapter Timeline` section in the chapter's README.md after writing — intra-day time tracking prevents temporal inconsistencies
17. ALWAYS load the book's `CLAUDE.md` via MCP `get_book_claudemd()` before writing or reviewing a chapter — it contains persisted workflow rules and callbacks that survive session compaction
18. Prefix grammar for persistence: messages starting with `Regel:`, `Workflow:`, or `Callback:` are extracted by the PreCompact hook and written to the book's CLAUDE.md. Unprefixed messages are never persisted automatically.
19. **ALWAYS `Read` the full file when processing review comments** (GH#27). When the user signals that review comments (`{review_handle}:` blocks) are ready, call the `Read` tool on the full file first. The file-change `system-reminder` diff is truncated for long files — end-of-file comments get silently dropped. After reading, count the comments you see and report the count; re-read if the count mismatches expectation.
20. **ALWAYS check `book_category` before creative work on a book** (Path E #54/#67). Read it from `get_book_full(slug).book_category`. All skills now branch automatically on `book_category` (Phase 4 #64 complete — no more manual load bridge needed). For named living people in memoir scenes, surface `consent_status` decisions explicitly — use `/storyforge:memoir-ethics-checker` (#65). For felt-sense gaps in chapter drafts, use `/storyforge:emotional-truth-prompt` (#66).
21. **ALWAYS log verified author feedback** (Epic #663). After you applied, reworked or declined a user correction, review comment or finding, call MCP `log_review_feedback` per `§ Logging Voice Feedback` in `reference/craft/chapter-writing-shared.md`. Voice-relevant feedback only; a logging error never blocks the flow. Memoir books are classified at logging time (still pass the texts; the tool hashes and discards them) and never store raw text. When the user says they edited the text themselves, run the manual-edit capture (`get_self_edit_hunks` → log as `self_edit` → `refresh_draft_baseline`; fiction only).

## User-Callable MCP Tools

The following MCP tools are registered but have no skill wiring. They are available as direct utility or diagnostic commands (audit M-5, Issue #175). Do not rely on them in skill workflows — use the recommended alternatives.

| Tool | Purpose | Note |
|------|---------|------|
| `list_craft_references` | List all available craft and genre reference documents | Useful when exploring what references exist; skills name their loads explicitly |
| `validate_timeline_consistency` | Cross-validate chapter anchors against `plot/timeline.md`; flags temporal drift | Diagnostic — run after several chapters to spot drift; not part of the writing pipeline |
| `get_review_handle_config` | Return the configured inline-review comment handle | Informational; the handle is already bundled in `get_chapter_writing_brief` (`review_handle` field) |
| `rebuild_state` | Force-rebuild the in-memory state cache from filesystem and run book-status auto-sync (Issue #25) | Admin/recovery tool — use after manual file edits or when tools return stale data. No args. |
| `get_current_story_anchor` | Resolve the story-calendar anchor for a chapter: start/end story-times and relative-phrase map (`yesterday`, `this morning`, etc.) | Diagnostic — spot-check time-anchor drift without running `chapter-writer`. Args: `book_slug`, optional `chapter_slug` (defaults to session `last_chapter`) |
| `get_recent_chapter_timelines` | Return the last N eligible chapters' intra-day scene grids (status ≥ review) in chronological order | Diagnostic — inspect timeline grids across chapters; same data `chapter-writer` uses for Prerequisite 14. Args: `book_slug`, optional `n` (default 3) |
| `count_words` | Word count for a single chapter draft or the entire book. JSON keys: `total_words`, `target_words`, `progress_percent`, `per_chapter` | Quick progress check without opening `book-dashboard`. Args: `book_slug`, optional `chapter_slug` |
| `add_vocabulary_entry` | Add a single vocabulary entry to an author profile: `entry_type` `banned` → donts, `preferred`/`phrase` → style_principles. Idempotent. Returns `{written, already_present, discovery_type}`. | Shortcut for one-off additions without running the full `study-author` flow. Args: `author_slug`, `entry_type`, `text`, optional `source` (book slug) |
| `import_cover_image` | Copy an externally-generated cover image (from `/storyforge:cover-artist`'s prompts, generated outside StoryForge) into `cover/art/` and record it with a draft/final flag in the `cover_images` DB table | Bridges cover-artist's prompt output to a usable file. Args: `book_slug`, `source_path`, optional `is_final` (default `False`). If the DB write fails after the file copy already succeeded, the just-copied file is removed and `{"error": ...}` is returned — never an orphaned file (#567) |
| `get_cover_image` | Look up the cover image an export step should use: the file recorded final in `cover_images`, or (with a `warning`) a single untracked image sitting in `cover/art/` | Read-side counterpart to `import_cover_image`. `export-engineer` calls this before building the Pandoc command. Args: `book_slug` |
| `get_post_processing_config` | Return the configured cover-typography post-processing tool (`canva`/`gimp`/`photoshop`, default `canva`) | Mirrors `get_review_handle_config`. `cover-typography-mockup` calls this to branch its guidance. Falls back to `canva` with a `warning` if `post_processing.tool` is unrecognized. No args. |
| `list_raw_drafts` | List chapters of a book that have a raw-draft copy — seeded by `create_chapter` with the chapter heading, then grown only through plain appends; a write that changes existing text (chapter-reviewer/humanizer/proofreader/fixer, or the writer's own revision loop) contributes nothing, but a later append still resumes from what was already captured (Issue #686) | Diagnostic — see `read_raw_draft` for the text itself. Fiction only; a chapter scaffolded before this feature shipped never gets one. Args: `book_slug` |
| `read_raw_draft` | Return one chapter's raw-draft copy, or `{status: "no_raw_draft"}` | Research tool for measuring what the writer actually produced vs. what later passes changed. Args: `book_slug`, `chapter_slug` |

**Removed (Issue #236):** `get_chapter`, `get_character`, `get_series`, `update_book_claudemd_facts` — use `get_book_full()` for chapter/character data; series-planner reads series files directly; edit the book's CLAUDE.md directly to update Book Facts (pov, tense, genre, writing_mode). No stubs kept.

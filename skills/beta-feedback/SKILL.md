---
name: beta-feedback
description: |
  Process curated beta-reader feedback — triage, cross-reference, revision plan.
  This CONSUMES feedback that already came back from ARC readers — to produce the ARC file
  itself, use /storyforge:export-engineer --arc instead.
  Use when: (1) User says "beta feedback", "ARC feedback", "reader feedback", "Beta-Feedback verarbeiten",
  (2) Book is in eBook/revision stage with beta-reader responses collected.
model: claude-opus-5
user-invocable: true
argument-hint: "<book-slug> [--file path/to/feedback.md]"
---

# Beta Feedback Processor

## Purpose

Process curated beta-reader feedback through structured triage:
1. Parse the author's pre-filtered feedback file
2. Categorize each item by domain
3. Cross-reference against the book's canon, timeline, tone, and arcs
4. Deliver a verdict per item (with evidence when disagreeing)
5. Produce a prioritized revision plan
6. Optionally execute revisions via chapter-fixer (targeted) or chapter-scene-rewriter
   (whole-scene, fiction) — see Phase 6

Beta-reader feedback is qualitatively different from inline review comments:
- It covers the **entire manuscript**, not single scenes
- It addresses cross-chapter concerns: pacing, character consistency, plot holes, genre expectations
- It comes from readers who don't know the author's intent, foreshadowing strategy, or world rules
- It requires **stronger verification** before acting on it

## Prerequisites

1. Resolve book slug from argument or session via MCP `get_session()`
   **Why:** All subsequent MCP calls require the book slug; wrong slug silently loads the wrong book's data.
2. Load book data via MCP `get_book_full(slug)`. If it returns an `error` key, stop and tell the
   user the book wasn't found at the expected path.
   **Why:** Provides chapter list, character index, and metadata needed to validate `Affected:` chapter references in the feedback file.
3. Resolve book path via MCP `resolve_path(slug)`
   **Why:** The absolute project root is required to read feedback file, draft chapters, and cross-reference docs — relative paths break across content-root configurations. (Omitting the component argument returns the book root directly; `"book"` is not a valid component and resolves to a non-existent subdirectory.)
4. Load per-book CLAUDE.md via MCP `get_book_claudemd(slug)` — Rules, Callbacks, Workflow
   **Why:** Carries persisted Rules, Callbacks, and Workflow overrides that govern triage verdicts — without this, deliberate authorial choices are misread as errors.
   A book with no CLAUDE.md file yet returns whatever DB-rendered Rules/Callbacks/Workflows exist,
   or empty content, instead of an error (storyforge#573) — treat genuinely empty content
   (`content` is `""`, or has no Rules/Callbacks/Workflows entries) as "no persisted overrides
   exist yet" and proceed. An `error` key still happens for two distinct causes, and neither means
   "no overrides": the book project itself doesn't exist (already handled by Prerequisite 2, so
   this branch should not occur here in practice), or the book's `series:` frontmatter names a
   series it isn't registered in (`BookNotLinkedToSeriesError` — a real, reachable state for a book
   that DOES exist; see the `book_rules_unreadable` report category, storyforge#579/#584). On an
   `error` key here: stop and surface it to the user verbatim — "book rules could not be read,
   cannot verify persisted triage overrides" — rather than silently treating the check as passed.
   The user decides whether to fix the series link first or proceed anyway.
5. Read the feedback file:
   - Default: resolve via `resolve_path(book_slug, "research", "beta-feedback.md")` (MCP) — handles series books.
   - Custom: path from `--file` argument
   **Why:** The feedback file is the sole input — without it, no items can be parsed and the workflow cannot proceed.

> **Path resolution:** `{project}` throughout this skill is shorthand for the book's root directory. Call `resolve_path(book_slug, component, sub_path)` (MCP) before any file I/O — this handles both standalone (`projects/{slug}/`) and series-nested (`series/<series-slug>/{slug}/`) layouts.

6. Read cross-reference sources:
   - Canon facts via `get_canon_brief(book_slug, chapter_slug)` — DB-backed established facts and revision tracking (Issue #297)
     **Why:** Identifies whether a reader-reported error is already-fixed in a revision vs. a real problem (`revision_impacts` field prevents chasing ghost issues).
   - `resolve_path(book_slug, "plot", "timeline.md")` → canonical timeline
     **Why:** Required to assess whether timeline complaints reflect real errors or reader miscounting of story-days.
   - `resolve_path(book_slug, "plot", "tone.md")` → tonal rules, warning signs, litmus tests
     **Why:** Pacing complaints must be validated against the tonal arc for that chapter's position — without tone.md, valid deliberate pacing choices get wrongly flagged.
   - `resolve_path(book_slug, "plot", "arcs.md")` → character arcs and motivation setup
     **Why:** Character-motivation complaints require verifying what setup already exists — without arcs.md, existing foreshadowing is invisible.
7. Read chapter drafts as needed during cross-referencing: `resolve_path(book_slug, "chapters", "{slug}/draft.md")`

## Input Format

The author writes a curated Markdown file with one feedback item per section:

```markdown
# Beta Reader Feedback — {Book Title}

## FB-001: Pacing drags in Ch 18-19
Palace arrival feels slow. Two readers mentioned skimming.
Affected: Ch 18, Ch 19

## FB-002: Kael's motivation unclear after Ch 21
"Why does he suddenly forbid it? Felt out of character."
Affected: Ch 21, Ch 20 (setup)

## FB-003: Kevin scene was perfect
Multiple readers highlighted Ch 10 as a favorite. No action needed.
Affected: Ch 10
```

Format rules:
- `## FB-NNN: Title` — numbered for reference
- Free text body — the author's summary of the feedback point
- `Affected: Ch N [, Ch M, ...]` — which chapters are involved
- Items the author considers invalid should NOT be in the file (author pre-filters)

## Workflow

### Phase 1: Load and Parse

1. Load all prerequisites listed above
2. Parse the feedback file into structured items:
   - ID: `FB-NNN`
   - Title: text after the colon
   - Body: all text between the heading and the next heading or `Affected:` line
   - Affected chapters: parse `Affected: Ch N, Ch M` into chapter slugs
3. Validate: file must contain at least one `## FB-` section. If empty or malformed, report error and stop.
4. Report to user: "Loaded X feedback items affecting Y unique chapters."

**Wait for user acknowledgement before proceeding to Phase 2 (Categorize).** The user may want to add or remove items from the file first.

### Phase 2: Categorize

Tag each item with one or more categories based on its content:

| Category | Signals |
|----------|---------|
| `plot` | Story logic, cause/effect, missing setup/payoff, plot holes |
| `character` | Motivation, consistency, voice, arc progression |
| `pacing` | Too slow, too fast, scene length, chapter length, skimming |
| `prose` | Word choice, repetition, style, clarity |
| `continuity` | Timeline errors, spatial contradictions, canon violations |
| `genre-expectation` | Reader expected something the genre promises but didn't get |
| `positive` | Praise, highlight, no action needed |

Present categories to user before proceeding:

```
FB-001: Pacing drags in Ch 18-19 → pacing
FB-002: Kael's motivation unclear → character, plot
FB-003: Kevin scene was perfect → positive
```

**Wait for user confirmation of the category mapping before proceeding to Phase 3.** Miscategorization at this stage cascades into wrong cross-references in Phase 3.

### Phase 3: Cross-reference

For each **non-positive** item:

1. **Read the affected chapter draft(s)** — resolve via `resolve_path(book_slug, "chapters", "{slug}/draft.md")` (MCP), then read the returned path.
2. **Check against canon brief (DB)** — Is the reader pointing at something that's actually correct canon? Was there a revision (`canon_brief.changed_facts`) that the reader's copy didn't include?
3. **Check against timeline.md** — Is there a real timeline issue, or is the reader miscounting days?
4. **Check against tone.md** — Is the pacing concern valid per the tonal arc for that chapter's position, or is the reader expecting the wrong genre mode? Check the Tonal Arc table, Warning Signs, and Non-Negotiable Rules.
5. **Check against arcs.md** — Is the character motivation actually set up (just subtly)? Is the reader missing foreshadowing?

**Verify planning docs and canon facts against the manuscript, not just the reader against them.** Steps 2-5 above check the reader's claim against canon/timeline/tone/arcs — but those sources describe authorial *intent*, not necessarily what's actually dramatized on the page. If a source claims a fact or setup that step 1's real draft read doesn't corroborate (e.g. arcs.md claims a chapter has a foreshadowing line, but that chapter's actual text has no such line), the gap is real regardless of what the source says — treat the manuscript as ground truth for "what the reader experiences," and the source's claim as unverified until it's actually confirmed on the page. This applies to Phase 4's disagree-verdict evidence too (below): a canon-log/arcs/tone/callback citation only counts as evidence of intent if the draft itself bears it out — not on the source's word alone.

Document evidence for each check in ~2-3 bullet points per source. This evidence is critical for Phase 4 verdicts.

After documenting all cross-reference findings, present a summary table:

| FB-ID | Sources checked | Key finding per source |
|-------|----------------|----------------------|
| FB-001 | draft, timeline, tone | draft confirms slow pacing; timeline: no error; tone: position is mid-crisis, slow pace is deliberate |
| FB-002 | draft, arcs, canon | motivation gap confirmed in draft; arcs claim setup exists, draft confirms it's present but too subtle |

**Wait for user confirmation before proceeding to Phase 4 (Triage).** The author may want to correct a misread passage or provide additional context before verdicts are rendered.

### Phase 4: Triage

Present each item with a verdict and supporting evidence:

| Verdict | Meaning |
|---------|---------|
| **valid + actionable** | Real problem, needs revision. Propose specific fix direction. |
| **valid + cosmetic** | Real but minor. Note for polish pass, not a structural rewrite. |
| **disagree** | Reader misread intent, or the "problem" is deliberate. Explain why with evidence from canon/tone/arc docs. |
| **positive** | Log it. No action. |

**Critical rule:** Apply the same verify-first discipline as inline author comments (Important Rule 14, `reference/plugin-spec.md`). Beta readers are LESS reliable than the author — they don't know the rules, the foreshadowing strategy, or the tonal arc. **Push back with evidence** when the feedback would damage the book.

For **disagree** verdicts, always provide (max ~100 words of evidence total):
- The specific passage the reader is reacting to (quote from draft)
- The evidence that it's intentional (quote from canon-log, arcs, tone, or per-book CLAUDE.md callbacks — confirmed against the draft itself per Phase 3's verification rule, not the source alone)
- Why changing it would hurt the book

Present the full triage table to the user and wait for confirmation — the author may want to correct a verdict before it's persisted, and writing first would lock in a verdict that's about to change. Once confirmed, write the (corrected, if applicable) triage table to `resolve_path(book_slug, "research", "beta-feedback-triage.md")` using `templates/beta-feedback-triage.md` as scaffold — the chat presentation is ephemeral, but the triage record needs to persist so it survives the session and can be referenced from Phase 5 onward — then proceed to Phase 5.

### Phase 5: Revision Plan

For all items the user confirms as `valid + actionable` or `valid + cosmetic` — cosmetic verdicts still deserve a concrete task, just a lighter one; "note for polish pass" (Phase 4) means it belongs in the plan, not that it gets dropped:

1. **Group by affected chapter** — one section per chapter, ordered by chapter number
2. **Propose concrete revision tasks** — what to change, why, which scene(s)
3. **Flag cascades** — if changing Ch 18 pacing affects Ch 19-20 setup, note it
4. **Flag conflicts** — if two feedback items suggest contradictory changes, surface it
5. **Prioritize** — every `valid + cosmetic` item is automatically **[MINOR]**. For `valid + actionable` items, tag **[CRITICAL]** or **[MINOR]** by impact, not by feedback category: a plot hole, character-consistency break, or continuity error is critical even if the fix reads like a small edit; prose/pacing polish with no story-logic stakes is minor. Chapter-number ordering (step 1) is for navigation, not urgency — a critical fix in a late chapter can otherwise read as lower-priority than a minor one in an early chapter, so open the plan with a Priority Order line that ranks FB-IDs by tag regardless of chapter position.

Output format (keep each task to 1-3 lines; cascade notes are 1 line each):

```markdown
## Revision Plan

**Priority order:** FB-002 (critical) → FB-001 (minor)

### Chapter 18: Palace Arrival
- **[MINOR] FB-001 (pacing):** Cut the hallway description from 3 paragraphs to 1. Move world-building details to dialog with the steward instead. Estimated: tighten by ~400 words.
  - CASCADE: Ch 19 opening references "the endless corridors" — update if hallway description changes.

### Chapter 21: The Prohibition
- **[CRITICAL] FB-002 (character):** Kael's prohibition needs a visible trigger in the scene. Add 2-3 lines showing what he sees/realizes that makes him act. Setup in Ch 20 is sufficient but the payoff moment is too abrupt.
```

**Wait for the user to acknowledge the plan** — this is a review checkpoint, not the same as authorizing execution (that's Phase 6's separate gate; acknowledging a plan looks reasonable is not the same as saying "go ahead and rewrite the prose"). Once acknowledged, write it to `resolve_path(book_slug, "research", "beta-feedback-revision-plan.md")` using `templates/beta-feedback-revision-plan.md` as scaffold, then update the triage report's `## Next Step` section (written in Phase 4) to point to this file instead of leaving its placeholder unfilled.

### Phase 6: Execute (optional, user-triggered)

**Wait for explicit user approval before executing any revision.** This phase rewrites prose — auto-execution corrupts drafts.

For each approved revision task — `chapter-writer` is never the right tool here: it's
append-only and would corrupt an already-drafted `draft.md` rather than revise it:
- **Prose/pacing fixes confined to a sentence or two:** Use `/storyforge:chapter-fixer`,
  passing the beta-reader finding as its ad-hoc source (chapter-fixer Step 1 source D).
- **Prose/pacing fixes that require reconstructing a whole scene:** Fiction books use
  `/storyforge:chapter-scene-rewriter`. Memoir has no in-place scene rewriter yet — fall back
  to smaller `chapter-fixer` rounds or a manual edit.
- **Continuity fixes:** Call `add_canon_fact()` to update DB first (Issue #297), then apply via
  `chapter-fixer` or `chapter-scene-rewriter` per the scope above.
- **Character fixes:** Re-read the character file and `plot/arcs.md`, assess if the arc doc needs updating, then rewrite
- **After all revisions:** Update `resolve_path(book_slug, "research", "beta-feedback.md")` with resolution status per item

Resolution status format — append to each `## FB-NNN` section:

```markdown
**Resolution:** [Fixed in revision | Cosmetic — deferred to polish | Disagreed — intentional]
**Revised:** [date]
**Chapters touched:** [list]
```

## Output Artifacts

### Triage Report: `research/beta-feedback-triage.md`

Written at the end of Phase 4, after the user confirms the triage table (see Phase 4's closing step) — generated using `templates/beta-feedback-triage.md` as scaffold, reflecting the confirmed (possibly corrected) verdicts, not the initially-presented ones. Path resolved via `resolve_path(book_slug, "research", "beta-feedback-triage.md")`.

### Revision Plan: `research/beta-feedback-revision-plan.md`

Written at the end of Phase 5, after the user acknowledges the plan (see Phase 5's closing step) — generated using `templates/beta-feedback-revision-plan.md` as scaffold. The Triage Report's `## Next Step` section is updated to point to this file once it exists.

## Integration with Existing Skills

| Skill | Connection |
|-------|-----------|
| `chapter-fixer` | Targeted, line-level revisions triggered by actionable items (Phase 6) |
| `chapter-scene-rewriter` | Whole-scene revisions triggered by actionable items (Phase 6, fiction only) |
| `chapter-reviewer` | Post-rewrite quality gate |
| `manuscript-checker` | If prose feedback mentions repetitive patterns, clichés, or punctuation issues |
| `continuity-checker` | If feedback mentions timeline/spatial errors |
| `voice-checker` | If rewritten chapters need AI-tell verification |

## Rules
- Apply Important Rule 14 (`reference/plugin-spec.md`) rigorously: beta readers are LESS reliable than the author. Verify every claim before accepting.
- Always present the triage and wait for user approval before executing any revision. Auto-execution is forbidden.
- Quote specific passages from the draft when providing evidence for verdicts.
- Quote specific entries from canon-log, arcs, tone, or callbacks when disagreeing with feedback.
- Positive feedback is worth logging — it tells the author what's working. Treat it as protected from revision changes: if a later request would touch a positive-verdict chapter (even incidentally, e.g. "we're already in there"), say so explicitly and ask the user to confirm before including it — don't fold it into the plan as routine scope expansion.
- If multiple feedback items conflict with each other, surface the conflict explicitly and let the author decide.
- The author already pre-filtered the feedback. Respect that curation — only push back on the verdict (valid vs. disagree), not on inclusion.
- Track cascade effects rigorously. A change in one chapter that breaks another is worse than the original problem.

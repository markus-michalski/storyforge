"""Guards for the plugin specification moved out of the root CLAUDE.md.

The plugin's behaviour (skill routing, workflows, status progressions, the
Important Rules) is defined in reference/plugin-spec.md. The repo tracks no
root CLAUDE.md: an installed plugin never loads one, so shipped text must not
point readers at it, neither by rule number nor by section name. A book's own
CLAUDE.md (book rules, callbacks) and the user's global CLAUDE.md are not
affected.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_SPEC = PLUGIN_ROOT / "reference" / "plugin-spec.md"

SHIPPED_DIRS = (
    ".claude-plugin",
    "book_categories",
    "genres",
    "hooks",
    "reference",
    "servers",
    "skills",
    "templates",
    "tools",
)
SHIPPED_SUFFIXES = {".md", ".py", ".template", ".json", ".yaml", ".yml"}

SPEC_SECTIONS = (
    "Skill Routing",
    "Workflow Pipeline",
    "Memoir Workflows",
    "Project Structure",
    "Status Progressions",
    "Important Rules",
    "User-Callable MCP Tools",
)

# Rule citations in either order, with optional '#', "'s", "Important",
# a closing bracket or short filler such as "from", "in", "of", "(see".
_RULE_THEN_FILE = r"\brules?\s+#?\d[\d/]*[^.\n]{0,30}?\bCLAUDE\.md"
_FILE_THEN_RULE = r"\bCLAUDE\.md`?(?:'s)?\W{0,4}(?:important\s+)?rules?\s+#?\d"
# Section pointers: CLAUDE.md "Memoir Workflows", or "storyforge's own CLAUDE.md".
_FILE_THEN_SECTION = r'\bCLAUDE\.md`?\W{0,4}"(?:' + "|".join(SPEC_SECTIONS) + r')"'
_OWN_FILE = r"\b(?:storyforge|plugin)(?:'s)?\s+(?:own\s+|root\s+)?`?CLAUDE\.md"

ROOT_POINTER = re.compile(
    f"{_RULE_THEN_FILE}|{_FILE_THEN_RULE}|{_FILE_THEN_SECTION}|{_OWN_FILE}",
    re.IGNORECASE | re.DOTALL,
)
# A CLAUDE.md that belongs to a book or to the user is a different file.
_OTHER_OWNER = re.compile(r"(?:book|global|user)(?:'s)?\s+`?$", re.IGNORECASE)

# User-invocable skills for maintainers (test data, one-off migrations) that
# are deliberately not routed from user intent.
UNROUTED_SKILLS = {"create-testdata", "delete-testdata", "reset-testdata", "migrate-source-genres"}


def root_pointers(text: str) -> list[str]:
    """Return citations in ``text`` that point at the plugin's root CLAUDE.md."""
    hits = []
    for match in ROOT_POINTER.finditer(text):
        file_pos = match.group(0).lower().index("claude.md") + match.start()
        if _OTHER_OWNER.search(text[max(0, file_pos - 12) : file_pos]):
            continue
        hits.append(match.group(0))
    return hits


def is_routed(name: str, routing: str) -> bool:
    """True if ``routing`` invokes the skill ``name`` itself, not one it prefixes."""
    return re.search(rf"/storyforge:{re.escape(name)}(?![\w-])", routing) is not None


@pytest.mark.parametrize(
    ("name", "routing", "expected"),
    [
        ("chapter-writer", "| Write | `/storyforge:chapter-writer` |", True),
        ("chapter-writer", "`/storyforge:chapter-writer`, then review", True),
        ("chapter-write", "| Write | `/storyforge:chapter-writer` |", False),
        ("chapter-writer", "| Memoir | `/storyforge:chapter-writer-memoir` |", False),
    ],
)
def test_is_routed_matches_whole_skill_name(name: str, routing: str, expected: bool) -> None:
    assert is_routed(name, routing) is expected


@pytest.mark.parametrize(
    "sample",
    [
        "per CLAUDE.md Rule 14 before applying",
        "CLAUDE.md rules 9/10/11/16 require",
        "Important Rule 14 (CLAUDE.md), restate",
        "per CLAUDE.md rule 1) got",
        "(Rule #14 from CLAUDE.md)",
        "CLAUDE.md Rule #14",
        "Rule 14 in CLAUDE.md",
        "Rule 14 of CLAUDE.md",
        "CLAUDE.md's Rule 14",
        "CLAUDE.md Important Rule 14",
        "CLAUDE.md (Rule 14)",
        "Rules 9/10 (CLAUDE.md)",
        "Rule 14 (see CLAUDE.md)",
        "per CLAUDE.md\n   Rule 17 requires",
        'see storyforge\'s own CLAUDE.md "Memoir Workflows"',
        'documented in `CLAUDE.md` "Status Progressions"',
    ],
)
def test_guard_catches_root_pointer(sample: str) -> None:
    assert root_pointers(sample), f"guard missed: {sample!r}"


@pytest.mark.parametrize(
    "sample",
    [
        "the book CLAUDE.md rule 3",
        "load the book's `CLAUDE.md` via MCP",
        "see global CLAUDE.md. If you",
        "Important Rule 14 (`reference/plugin-spec.md`)",
        "edit the book's CLAUDE.md directly to update Book Facts",
        "Rule 14 applies. The book's CLAUDE.md stays as is.",
    ],
)
def test_guard_ignores_other_claude_md(sample: str) -> None:
    assert not root_pointers(sample), f"false positive: {sample!r}"


def test_repo_tracks_no_root_claude_md() -> None:
    git = shutil.which("git")
    if git is None or not (PLUGIN_ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    tracked = subprocess.run(
        [git, "ls-files", "--error-unmatch", "CLAUDE.md"],
        cwd=PLUGIN_ROOT,
        capture_output=True,
        check=False,
    )
    assert tracked.returncode != 0, "The repo carries no root CLAUDE.md; behaviour belongs in reference/plugin-spec.md"


def test_root_claude_md_is_gitignored() -> None:
    entries = (PLUGIN_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "/CLAUDE.md" in entries


def test_plugin_spec_exists_with_core_sections() -> None:
    text = PLUGIN_SPEC.read_text(encoding="utf-8")
    for section in SPEC_SECTIONS:
        assert re.search(rf"^#+ {re.escape(section)}$", text, re.MULTILINE), f"plugin-spec.md is missing {section!r}"


def test_no_shipped_text_points_at_root_claude_md() -> None:
    offenders = []
    for top in SHIPPED_DIRS:
        for path in (PLUGIN_ROOT / top).rglob("*"):
            if path.suffix not in SHIPPED_SUFFIXES or path == PLUGIN_SPEC or not path.is_file():
                continue
            for hit in root_pointers(path.read_text(encoding="utf-8")):
                offenders.append(f"{path.relative_to(PLUGIN_ROOT)}: {hit!r}")
    assert not offenders, "Point to reference/plugin-spec.md instead of the root CLAUDE.md: " + "; ".join(offenders)


def test_every_user_invocable_skill_is_routed() -> None:
    spec = PLUGIN_SPEC.read_text(encoding="utf-8")
    section = re.search(r"^## Skill Routing$(.*?)(?=^## )", spec, re.MULTILINE | re.DOTALL)
    assert section, "plugin-spec.md has no '## Skill Routing' section"
    routing = section.group(1)
    unrouted = []
    for skill in sorted((PLUGIN_ROOT / "skills").glob("*/SKILL.md")):
        parts = skill.read_text(encoding="utf-8").split("---", 2)
        frontmatter = parts[1] if len(parts) == 3 else ""
        if not re.search(r"^user-invocable:\s*true", frontmatter, re.MULTILINE):
            continue
        name = skill.parent.name
        if name in UNROUTED_SKILLS:
            continue
        if not is_routed(name, routing):
            unrouted.append(name)
    assert not unrouted, f"Add these skills to '## Skill Routing' in plugin-spec.md: {unrouted}"

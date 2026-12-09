"""Tests for StoryForge frontmatter parsers."""

from pathlib import Path

from tools.state.parsers import (
    _normalize_book_status,
    _normalize_chapter_status,
    _normalize_character_status,
    count_words_in_file,
    parse_author_profile,
    parse_book_readme,
    parse_chapter_readme,
    parse_character_file,
    parse_frontmatter,
)


class TestParseFrontmatter:
    def test_valid_frontmatter(self):
        text = "---\ntitle: Test\nstatus: Draft\n---\n\nBody text here."
        meta, body = parse_frontmatter(text)
        assert meta["title"] == "Test"
        assert meta["status"] == "Draft"
        assert body.strip() == "Body text here."

    def test_no_frontmatter(self):
        text = "Just some text without frontmatter."
        meta, body = parse_frontmatter(text)
        assert meta == {}
        assert body == text

    def test_empty_frontmatter(self):
        text = "---\n\n---\n\nBody."
        meta, body = parse_frontmatter(text)
        assert meta == {}
        assert body.strip() == "Body."

    def test_invalid_yaml(self):
        text = "---\n: invalid: yaml: [[\n---\n\nBody."
        meta, _body = parse_frontmatter(text)
        assert meta == {}

    def test_frontmatter_with_lists(self):
        text = "---\ngenres:\n  - horror\n  - fantasy\ntone:\n  - sarcastic\n---\n\nBody."
        meta, _body = parse_frontmatter(text)
        assert meta["genres"] == ["horror", "fantasy"]
        assert meta["tone"] == ["sarcastic"]


class TestStatusNormalization:
    def test_book_status_normalization(self):
        assert _normalize_book_status("idea") == "Idea"
        assert _normalize_book_status("CONCEPT") == "Concept"
        assert _normalize_book_status("plot outlined") == "Plot Outlined"
        assert _normalize_book_status("") == "Idea"
        assert _normalize_book_status("Custom Status") == "Custom Status"

    def test_chapter_status_normalization(self):
        assert _normalize_chapter_status("outline") == "Outline"
        assert _normalize_chapter_status("DRAFT") == "Draft"
        assert _normalize_chapter_status("final") == "Final"
        assert _normalize_chapter_status("") == "Outline"

    def test_character_status_normalization(self):
        assert _normalize_character_status("concept") == "Concept"
        assert _normalize_character_status("arc defined") == "Arc Defined"
        assert _normalize_character_status("") == "Concept"


class TestParseBookReadme:
    def test_parse_book(self, tmp_path):
        book_dir = tmp_path / "my-book"
        book_dir.mkdir()
        readme = book_dir / "README.md"
        readme.write_text(
            '---\ntitle: "My Book"\nauthor: "test-author"\n'
            'genres: ["horror", "fantasy"]\nbook_type: "novel"\n'
            'status: "Drafting"\nlanguage: "en"\n'
            "target_word_count: 80000\n---\n\n# My Book\n",
            encoding="utf-8",
        )

        result = parse_book_readme(readme)
        assert result["slug"] == "my-book"
        assert result["title"] == "My Book"
        assert result["author"] == "test-author"
        assert result["genres"] == ["horror", "fantasy"]
        assert result["status"] == "Drafting"
        assert result["target_word_count"] == 80000

    def test_series_string_value_passed_through(self, tmp_path):
        book_dir = tmp_path / "my-book"
        book_dir.mkdir()
        readme = book_dir / "README.md"
        readme.write_text(
            '---\ntitle: "My Book"\nseries: "blood-and-binary"\nseries_number: 2\n---\n\n# My Book\n',
            encoding="utf-8",
        )

        result = parse_book_readme(readme)
        assert result["series"] == "blood-and-binary"

    def test_null_series_returns_empty_string_not_literal_none(self, tmp_path):
        """Issue #588 (L7): `series:` with no value (YAML null) must not
        coerce to the literal string "None" — meta.get("series", "") only
        applies its default when the key is *absent*, not when it's
        present-but-null. This feeds get_book_full()/list_books()/the
        indexer, a separate code path from get_book_num()/
        get_book_series_slug() (fixed for the same bug in #584)."""
        book_dir = tmp_path / "my-book"
        book_dir.mkdir()
        readme = book_dir / "README.md"
        readme.write_text(
            '---\ntitle: "My Book"\nseries:\n---\n\n# My Book\n',
            encoding="utf-8",
        )

        result = parse_book_readme(readme)
        assert result["series"] == ""

    def test_absent_series_key_returns_empty_string(self, tmp_path):
        book_dir = tmp_path / "my-book"
        book_dir.mkdir()
        readme = book_dir / "README.md"
        readme.write_text('---\ntitle: "My Book"\n---\n\n# My Book\n', encoding="utf-8")

        result = parse_book_readme(readme)
        assert result["series"] == ""


class TestParseChapterReadme:
    def test_parse_chapter(self, tmp_path):
        ch_dir = tmp_path / "01-the-beginning"
        ch_dir.mkdir()
        readme = ch_dir / "README.md"
        readme.write_text(
            '---\ntitle: "The Beginning"\nnumber: 1\nstatus: "Draft"\npov_character: "Alex"\n---\n\n# Chapter 1\n',
            encoding="utf-8",
        )

        result = parse_chapter_readme(readme)
        assert result["slug"] == "01-the-beginning"
        assert result["title"] == "The Beginning"
        assert result["number"] == 1
        assert result["status"] == "Draft"
        assert result["pov_character"] == "Alex"

    def test_pass_tracking_fields_default_false(self, tmp_path):
        # Issue #479: chapters written before this feature existed have none
        # of these fields on disk — must default to False, not error.
        ch_dir = tmp_path / "01-the-beginning"
        ch_dir.mkdir()
        readme = ch_dir / "README.md"
        readme.write_text('---\ntitle: "The Beginning"\nnumber: 1\nstatus: "Draft"\n---\n\n# Chapter 1\n', encoding="utf-8")

        result = parse_chapter_readme(readme)

        assert result["reviewer_pass_done"] is False
        assert result["humanizer_pass_done"] is False
        assert result["proofreader_pass_done"] is False

    def test_pass_tracking_fields_read_from_update_field_string_form(self, tmp_path):
        # Issue #479: update_field() always writes values as YAML strings —
        # "true"/"false" round-trip as Python str, not native bool. The
        # parser must coerce that string form back to a real bool.
        ch_dir = tmp_path / "01-the-beginning"
        ch_dir.mkdir()
        chapter_yaml = ch_dir / "chapter.yaml"
        chapter_yaml.write_text(
            "title: 'The Beginning'\nnumber: 1\nstatus: 'Revision'\n"
            "reviewer_pass_done: 'true'\nhumanizer_pass_done: 'false'\n",
            encoding="utf-8",
        )
        readme = ch_dir / "README.md"
        readme.write_text("# Chapter 1\n", encoding="utf-8")

        result = parse_chapter_readme(readme)

        assert result["reviewer_pass_done"] is True
        assert result["humanizer_pass_done"] is False
        assert result["proofreader_pass_done"] is False

    def test_malformed_chapter_yaml_falls_back_to_readme_frontmatter(self, tmp_path):
        # Issue #479 follow-up: an invalid chapter.yaml (syntax error) must not
        # crash parse_chapter_readme — it should degrade to README frontmatter
        # (or defaults) exactly like the existing parse_frontmatter behavior.
        ch_dir = tmp_path / "01-the-beginning"
        ch_dir.mkdir()
        (ch_dir / "chapter.yaml").write_text(": invalid: yaml: [[\n", encoding="utf-8")
        readme = ch_dir / "README.md"
        readme.write_text('---\ntitle: "The Beginning"\nnumber: 1\nstatus: "Draft"\n---\n\n# Chapter 1\n', encoding="utf-8")

        result = parse_chapter_readme(readme)

        assert result["title"] == "The Beginning"
        assert result["status"] == "Draft"
        assert result["reviewer_pass_done"] is False

    def test_chapter_yaml_non_dict_top_level_falls_back_to_readme(self, tmp_path):
        # A syntactically valid YAML list (not a mapping) at the top level of
        # chapter.yaml must not be treated as metadata — parse_chapter_readme's
        # isinstance(loaded, dict) guard should ignore it.
        ch_dir = tmp_path / "01-the-beginning"
        ch_dir.mkdir()
        (ch_dir / "chapter.yaml").write_text("- not\n- a\n- mapping\n", encoding="utf-8")
        readme = ch_dir / "README.md"
        readme.write_text('---\ntitle: "The Beginning"\nnumber: 1\nstatus: "Draft"\n---\n\n# Chapter 1\n', encoding="utf-8")

        result = parse_chapter_readme(readme)

        assert result["title"] == "The Beginning"
        assert result["status"] == "Draft"

    def test_pass_tracking_fields_accept_native_bool(self, tmp_path):
        ch_dir = tmp_path / "01-the-beginning"
        ch_dir.mkdir()
        chapter_yaml = ch_dir / "chapter.yaml"
        chapter_yaml.write_text(
            "title: 'The Beginning'\nnumber: 1\nstatus: 'Revision'\nproofreader_pass_done: true\n",
            encoding="utf-8",
        )
        readme = ch_dir / "README.md"
        readme.write_text("# Chapter 1\n", encoding="utf-8")

        result = parse_chapter_readme(readme)

        assert result["proofreader_pass_done"] is True


class TestParseCharacterFile:
    def test_parse_character(self, tmp_path):
        char_file = tmp_path / "alex.md"
        char_file.write_text(
            '---\nname: "Alex"\nrole: "protagonist"\nstatus: "Arc Defined"\nage: "28"\n---\n\n# Alex\n',
            encoding="utf-8",
        )

        result = parse_character_file(char_file)
        assert result["slug"] == "alex"
        assert result["name"] == "Alex"
        assert result["role"] == "protagonist"
        assert result["status"] == "Arc Defined"


class TestParseAuthorProfile:
    """Issue #281 / #294 — parse_author_profile returns frontmatter metadata + style_notes.
    Writing Discoveries are read from SQLite via get_author() in the router, not from
    the Markdown body. style_notes contains the body above ## Writing Discoveries."""

    def _write_profile(self, tmp_path: Path, body: str, frontmatter_extras: str = "") -> Path:
        author_dir = tmp_path / "ethan-cole"
        author_dir.mkdir()
        profile = author_dir / "profile.md"
        fm = (
            '---\nname: "Ethan Cole"\nslug: "ethan-cole"\n'
            'primary_genres: ["dark-fantasy"]\nnarrative_voice: "third-limited"\n'
            'tense: "past"\ntone: ["brooding"]\n'
            f"{frontmatter_extras}---\n\n"
        )
        profile.write_text(fm + body, encoding="utf-8")
        return profile

    def test_returns_frontmatter_metadata(self, tmp_path):
        """parse_author_profile returns frontmatter fields (Issue #281)."""
        profile = self._write_profile(tmp_path, "# Ethan Cole\n\n## Writing Style\n\nDark and lean.\n")

        result = parse_author_profile(profile)

        assert result["slug"] == "ethan-cole"
        assert result["name"] == "Ethan Cole"
        assert result["narrative_voice"] == "third-limited"
        assert result["tense"] == "past"
        assert "writing_discoveries" not in result

    def test_style_notes_contains_body_above_writing_discoveries(self, tmp_path):
        """style_notes includes Voice/Tone/Signature content; excludes ## Writing Discoveries (Issue #294)."""
        body = (
            "## Voice\n\nDark and lean.\n\n"
            "## Tone Profile\n\nBrooding.\n\n"
            "## Writing Discoveries\n\n### Recurring Tics\n\n- **thing** — avoid.\n"
        )
        profile = self._write_profile(tmp_path, body)

        result = parse_author_profile(profile)

        assert "style_notes" in result
        assert "## Voice" in result["style_notes"]
        assert "## Tone Profile" in result["style_notes"]
        assert "## Writing Discoveries" not in result["style_notes"]
        assert "Recurring Tics" not in result["style_notes"]

    def test_style_notes_empty_body(self, tmp_path):
        """style_notes is empty string when profile has no body."""
        profile = self._write_profile(tmp_path, "")

        result = parse_author_profile(profile)

        assert result["style_notes"] == ""

    def test_style_notes_no_writing_discoveries_section(self, tmp_path):
        """style_notes returns full body when ## Writing Discoveries is absent."""
        body = "## Voice\n\nLean and direct.\n\n## Signature Moves\n\nShort sentences.\n"
        profile = self._write_profile(tmp_path, body)

        result = parse_author_profile(profile)

        assert "## Voice" in result["style_notes"]
        assert "## Signature Moves" in result["style_notes"]

    def test_language_and_memoir_fields_are_projected(self, tmp_path):
        """Found via create-author's live-MCP eval tier: these 5 fields are real,
        writable via update_author() (_ALLOWED_AUTHOR_FIELDS), but were silently
        dropped by parse_author_profile()'s whitelist — meaning get_author() (the
        mandated read path) never surfaced them even though profile.md had them."""
        extras = (
            'native_language: "en"\npreferred_writing_language: "en"\n'
            'subject_position: "writing-self"\nrelationship_to_material: "Distant (20+ years)"\n'
            'off_limits: ["a sibling'"'"'s overdose"]\n'
        )
        profile = self._write_profile(tmp_path, "# Ethan Cole\n", frontmatter_extras=extras)

        result = parse_author_profile(profile)

        assert result["native_language"] == "en"
        assert result["preferred_writing_language"] == "en"
        assert result["subject_position"] == "writing-self"
        assert result["relationship_to_material"] == "Distant (20+ years)"
        assert result["off_limits"] == ["a sibling's overdose"]

    def test_language_and_memoir_fields_default_when_absent(self, tmp_path):
        """A fiction author's profile.md has none of these keys — defaults must not error."""
        profile = self._write_profile(tmp_path, "# Ethan Cole\n")

        result = parse_author_profile(profile)

        assert result["native_language"] == ""
        assert result["preferred_writing_language"] == ""
        assert result["subject_position"] == ""
        assert result["relationship_to_material"] == ""
        assert result["off_limits"] == []


class TestCountWords:
    def test_count_words(self, tmp_path):
        f = tmp_path / "test.md"
        f.write_text(
            "---\ntitle: Test\n---\n\nThis is a test with exactly eight words here.",
            encoding="utf-8",
        )
        assert count_words_in_file(f) == 9  # "This is a test with exactly eight words here."

    def test_count_words_no_file(self, tmp_path):
        f = tmp_path / "nonexistent.md"
        assert count_words_in_file(f) == 0
